"""可串联工作流：截图插入、模板应用、骨架生成。

每个工作流类暴露 ``run()`` 方法，返回 :class:`WorkflowResult`（含 success、
error、affected_paragraphs、doc_id 等字段）。工作流内部捕获所有异常，不会向
调用方抛出，便于 RPC 层直接序列化返回。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .com_client import ParagraphHandle, WpsComClient
from .exceptions import WpsOperationError

logger = logging.getLogger(__name__)


@dataclass
class WorkflowResult:
    """工作流执行结果。"""

    success: bool = False
    error: Optional[str] = None
    affected_paragraphs: List[str] = field(default_factory=list)
    doc_id: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)


def _rule_get(rule: Dict[str, Any], *keys: str) -> Any:
    """从规则字典中按多个候选键取值（兼容 size/size_pt 等别名）。"""
    for k in keys:
        if k in rule and rule[k] is not None:
            return rule[k]
    return None


class InsertImageWorkflow:
    """打开文档 -> 定位段落 -> 插入图片 -> 应用题注样式 -> 保存。

    接收 (doc_path, heading_text, image_path, caption, template_caption_style)。
    """

    def __init__(self, client: Optional[WpsComClient] = None) -> None:
        self.client = client or WpsComClient()

    def run(
        self,
        doc_path: str,
        heading_text: str,
        image_path: str,
        caption: Optional[str] = None,
        template_caption_style: Optional[Dict[str, Any]] = None,
    ) -> WorkflowResult:
        result = WorkflowResult()
        try:
            if not doc_path or not image_path:
                raise WpsOperationError("doc_path 与 image_path 不能为空")
            doc = self.client.open_document(doc_path)
            result.doc_id = doc.doc_id
            para = self.client.find_paragraph_by_heading(
                heading_text, doc_id=doc.doc_id
            )
            result.affected_paragraphs.append(para.paragraph_id)
            self.client.insert_image_after(para, image_path)
            if caption:
                self.client.insert_caption(para, caption)
                # template_caption_style 预留：未来可覆盖默认题注样式
                if template_caption_style:
                    font = _rule_get(template_caption_style, "font", "font_name")
                    size = _rule_get(template_caption_style, "size", "size_pt")
                    if font is not None or size is not None:
                        # 题注段落是文档最后一个段落
                        try:
                            new_para = self.client.append_paragraph(
                                doc_id=doc.doc_id, text=""
                            )
                            self.client.apply_font(
                                new_para,
                                font_name=font,
                                size_pt=size,
                            )
                        except Exception:
                            logger.warning("应用 template_caption_style 失败")
            self.client.save_document(doc_id=doc.doc_id)
            result.success = True
        except Exception as exc:
            logger.exception("InsertImageWorkflow 失败")
            result.error = str(exc)
        return result


class ApplyTemplateWorkflow:
    """按规则逐段应用字体/段落格式。

    接收 (doc_path, paragraph_handles, format_rules)。
    ``format_rules`` 为 ``{paragraph_id|'default': {font, size, ...}}``。
    若 paragraph_handles 已属于某个打开的文档，则复用；否则打开 doc_path。
    """

    def __init__(self, client: Optional[WpsComClient] = None) -> None:
        self.client = client or WpsComClient()

    def run(
        self,
        doc_path: str,
        paragraph_handles: List[ParagraphHandle],
        format_rules: Dict[str, Dict[str, Any]],
    ) -> WorkflowResult:
        result = WorkflowResult()
        try:
            # 复用已打开的文档，否则打开 doc_path
            doc = None
            if paragraph_handles:
                doc = self.client.get_document(paragraph_handles[0].doc_id)
            if doc is None:
                if not doc_path:
                    raise WpsOperationError("doc_path 不能为空")
                doc = self.client.open_document(doc_path)
            result.doc_id = doc.doc_id

            for ph in paragraph_handles:
                rule = (
                    format_rules.get(ph.paragraph_id)
                    or format_rules.get("default")
                    or {}
                )
                font = _rule_get(rule, "font", "font_name")
                size = _rule_get(rule, "size", "size_pt")
                bold = rule.get("bold")
                italic = rule.get("italic")
                line_spacing = rule.get("line_spacing")
                first_line_indent = rule.get("first_line_indent")
                alignment = rule.get("alignment")

                if any(v is not None for v in (font, size, bold, italic)):
                    self.client.apply_font(
                        ph, font_name=font, size_pt=size, bold=bold, italic=italic
                    )
                if any(
                    v is not None
                    for v in (line_spacing, first_line_indent, alignment)
                ):
                    self.client.apply_paragraph_format(
                        ph,
                        line_spacing=line_spacing,
                        first_line_indent=first_line_indent,
                        alignment=alignment,
                    )
                result.affected_paragraphs.append(ph.paragraph_id)

            self.client.save_document(doc_id=doc.doc_id)
            result.success = True
        except Exception as exc:
            logger.exception("ApplyTemplateWorkflow 失败")
            result.error = str(exc)
        return result


class GenerateSkeletonWorkflow:
    """按标题层级生成空骨架文档。

    接收 (output_path, structure, format_rules)。
    - ``structure``: ``[{"level": 1|2|3|...|'body', "text": "..."}]``
    - ``format_rules``: ``{"1": {...}, "2": {...}, "body": {...}}``
    """

    # level -> WPS 内置样式名
    _LEVEL_STYLE = {
        "1": "Heading 1",
        "2": "Heading 2",
        "3": "Heading 3",
        "4": "Heading 4",
        "5": "Heading 5",
        "0": "Normal",
        "body": "Normal",
    }

    def __init__(self, client: Optional[WpsComClient] = None) -> None:
        self.client = client or WpsComClient()

    def run(
        self,
        output_path: str,
        structure: List[Dict[str, Any]],
        format_rules: Dict[str, Dict[str, Any]],
    ) -> WorkflowResult:
        result = WorkflowResult()
        try:
            if not output_path:
                raise WpsOperationError("output_path 不能为空")
            self.client.start_application()
            doc = self.client.add_document()
            result.doc_id = doc.doc_id

            for item in structure:
                level = str(item.get("level", "body"))
                text = item.get("text", "")
                style_name = self._LEVEL_STYLE.get(level)
                ph = self.client.append_paragraph(
                    doc_id=doc.doc_id, text=text, style_name=style_name
                )
                rule = format_rules.get(level) or format_rules.get("body") or {}
                font = _rule_get(rule, "font", "font_name")
                size = _rule_get(rule, "size", "size_pt")
                bold = rule.get("bold")
                italic = rule.get("italic")
                line_spacing = rule.get("line_spacing")
                first_line_indent = rule.get("first_line_indent")
                alignment = rule.get("alignment")
                if any(v is not None for v in (font, size, bold, italic)):
                    self.client.apply_font(
                        ph, font_name=font, size_pt=size, bold=bold, italic=italic
                    )
                if any(
                    v is not None
                    for v in (line_spacing, first_line_indent, alignment)
                ):
                    self.client.apply_paragraph_format(
                        ph,
                        line_spacing=line_spacing,
                        first_line_indent=first_line_indent,
                        alignment=alignment,
                    )
                result.affected_paragraphs.append(ph.paragraph_id)

            self.client.save_document(doc_id=doc.doc_id, path=output_path)
            result.success = True
        except Exception as exc:
            logger.exception("GenerateSkeletonWorkflow 失败")
            result.error = str(exc)
        return result
