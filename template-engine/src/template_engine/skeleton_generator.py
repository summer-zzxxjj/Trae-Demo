"""按模板生成新论文骨架文档。

接受 :class:`WpsComClient` 实例，调用 ``add_document`` 创建新文档，
遍历 ``structure`` 列表逐段追加：
  - ``level >= 1``: 套用 Heading N 样式 + 对应 FontRule / ParagraphRule
  - ``level == 0``: 正文占位段，套用 body 样式

最后 ``save_document`` 到 ``output_path``，返回 ``doc_id / paragraphs_created /
output_path``。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from .schema import FontRule, FormatTemplate, ParagraphRule

logger = logging.getLogger(__name__)


class SkeletonGenerator:
    """按 :class:`FormatTemplate` 生成新论文骨架文档。"""

    def __init__(self, wps_client: Any) -> None:
        if wps_client is None:
            raise ValueError("wps_client 不能为空")
        self.wps_client = wps_client

    def generate(
        self,
        output_path: str,
        structure: List[Dict[str, Any]],
        template: FormatTemplate,
    ) -> Dict[str, Any]:
        """生成骨架文档。

        ``structure`` 形如::

            [
                {"level": 1, "text": "第1章 绪论"},
                {"level": 2, "text": "1.1 研究背景"},
                {"level": 0, "text": "正文占位"},
                ...
            ]

        返回::

            {"doc_id": ..., "paragraphs_created": N, "output_path": ...}
        """
        if not output_path:
            raise ValueError("output_path 不能为空")

        handle = self.wps_client.add_document()
        doc_id = handle.doc_id

        paragraphs_created = 0
        for item in structure or []:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "") or "")
            try:
                level = int(item.get("level", 0) or 0)
            except (TypeError, ValueError):
                level = 0

            style_name = self._pick_style_name(template, level)
            try:
                ph = self.wps_client.append_paragraph(
                    doc_id, text=text, style_name=style_name
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("append_paragraph 失败: %s", e)
                continue

            # 应用具体 FontRule / ParagraphRule（覆盖样式默认值）
            font_rule, para_rule = self._pick_rules(template, level)
            if font_rule is not None:
                try:
                    self._apply_font(ph, font_rule)
                except Exception as e:  # noqa: BLE001
                    logger.warning("apply_font 失败: %s", e)
            if para_rule is not None:
                try:
                    self._apply_paragraph(ph, para_rule)
                except Exception as e:  # noqa: BLE001
                    logger.warning("apply_paragraph_format 失败: %s", e)

            paragraphs_created += 1

        # 保存到 output_path
        try:
            self.wps_client.save_document(doc_id=doc_id, path=output_path)
        except Exception as e:  # noqa: BLE001
            logger.exception("save_document 失败")
            raise

        return {
            "doc_id": doc_id,
            "paragraphs_created": paragraphs_created,
            "output_path": output_path,
        }

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _pick_style_name(
        template: FormatTemplate, level: int
    ) -> Optional[str]:
        """根据 level 取模板里的 style_name。

        优先用 template 中显式声明的 style_name；为空时按 level 给出
        WPS / Word 默认 Heading N 名称（``"Heading 1"`` 等）。
        """
        if level >= 1:
            h = template.heading_for_level(level)
            if h and h.style_name:
                return h.style_name
            return f"Heading {level}"
        # body
        if template.body.style_name:
            return template.body.style_name
        return None

    @staticmethod
    def _pick_rules(
        template: FormatTemplate, level: int
    ) -> tuple[Optional[FontRule], Optional[ParagraphRule]]:
        if level >= 1:
            h = template.heading_for_level(level)
            if h is None:
                return None, None
            return h.font, h.paragraph
        return template.body.font, template.body.paragraph

    def _apply_font(self, paragraph_handle: Any, font_rule: FontRule) -> None:
        self.wps_client.apply_font(
            paragraph_handle,
            font_name=font_rule.font_name,
            size_pt=font_rule.size_pt,
            bold=font_rule.bold,
            italic=font_rule.italic,
        )

    def _apply_paragraph(
        self, paragraph_handle: Any, para_rule: ParagraphRule
    ) -> None:
        self.wps_client.apply_paragraph_format(
            paragraph_handle,
            line_spacing=para_rule.line_spacing,
            first_line_indent=para_rule.first_line_indent_pt,
            alignment=para_rule.alignment,
        )
