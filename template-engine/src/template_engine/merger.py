"""规则合并与冲突消解策略。

将图片识别模板（``source_type="image"``）与 .docx 解析模板
（``source_type="docx"``）合并为 ``source_type="merged"`` 模板。

冲突消解优先级（与 spec 一致）：
  - **docx > image**：docx 来自真实样式表，更可靠，font / paragraph /
    page 等量化字段以 docx 为准
  - **image > docx**：docx 通常无学校名 / 标题文本模式等语义信息，
    text_pattern / metadata 由 image 提供，覆盖 docx

合并日志：合并器在返回的 ``FormatTemplate.metadata["_merge_log"]`` 中写入
"哪些字段被覆盖、来源"列表，便于调试与可观测。
"""
from __future__ import annotations

import copy
import logging
from typing import Any, Dict, List, Optional

from .schema import (
    BodyRule,
    CaptionRule,
    FontRule,
    FormatTemplate,
    HeadingRule,
    PageRule,
    ParagraphRule,
    _new_id,
)

logger = logging.getLogger(__name__)


class TemplateMerger:
    """图片模板 + docx 模板合并器。"""

    def merge(
        self,
        image_template: FormatTemplate,
        docx_template: FormatTemplate,
        name: Optional[str] = None,
    ) -> FormatTemplate:
        """合并两份模板，返回 ``source_type="merged"`` 的 :class:`FormatTemplate`。

        - 量化字段（font / paragraph / page）以 docx 为准，docx 字段为 None 时
          退化到 image
        - text_pattern / style_name / metadata 以 image 为准（image 提供语义信息）
        - headings 按 level 匹配：两边都有的 level 合并；只有一边有的 level 保留
        - metadata 合并：image.metadata 覆盖 docx.metadata 的同名键，
          并写入 ``_merge_log``
        """
        merge_log: List[Dict[str, Any]] = []

        # ---- headings：按 level 合并 --------------------------------------
        image_by_level: Dict[int, HeadingRule] = {
            h.level: h for h in image_template.headings
        }
        docx_by_level: Dict[int, HeadingRule] = {
            h.level: h for h in docx_template.headings
        }
        all_levels = sorted(set(image_by_level) | set(docx_by_level))
        merged_headings: List[HeadingRule] = []
        for lvl in all_levels:
            img_h = image_by_level.get(lvl)
            docx_h = docx_by_level.get(lvl)
            merged_h = self._merge_heading(img_h, docx_h, merge_log)
            merged_headings.append(merged_h)
        # 至少补到 level 1~3
        for lvl in range(1, 4):
            if not any(h.level == lvl for h in merged_headings):
                # 缺失层级：用 body 兜底
                merged_headings.append(
                    HeadingRule(
                        level=lvl,
                        text_pattern=img_h.text_pattern if img_h else None,
                        font=copy.deepcopy(docx_template.body.font),
                        paragraph=copy.deepcopy(docx_template.body.paragraph),
                    )
                )
                merge_log.append(
                    {
                        "field": f"headings[{lvl}]",
                        "action": "fallback_to_body",
                        "reason": "level missing in both image and docx",
                    }
                )
        merged_headings.sort(key=lambda h: h.level)

        # ---- body：docx 量化 + image 无语义可补 ---------------------------
        merged_body = self._merge_body(
            image_template.body, docx_template.body, merge_log
        )

        # ---- caption：docx 量化 + image 的 label_pattern ------------------
        merged_caption = self._merge_caption(
            image_template.caption, docx_template.caption, merge_log
        )

        # ---- page：docx 量化优先 ------------------------------------------
        merged_page = self._merge_page(
            image_template.page, docx_template.page, merge_log
        )

        # ---- metadata：image 覆盖 docx ------------------------------------
        merged_metadata: Dict[str, Any] = {}
        merged_metadata.update(docx_template.metadata or {})
        for k, v in (image_template.metadata or {}).items():
            if k in merged_metadata and merged_metadata[k] != v:
                merge_log.append(
                    {
                        "field": f"metadata.{k}",
                        "action": "image_overrides_docx",
                        "docx_value": merged_metadata[k],
                        "image_value": v,
                    }
                )
            merged_metadata[k] = v
        merged_metadata["_merge_log"] = merge_log
        merged_metadata["_source_image_id"] = image_template.id
        merged_metadata["_source_docx_id"] = docx_template.id

        tpl_name = name or f"{image_template.name}+{docx_template.name}"
        return FormatTemplate(
            id=_new_id("tpl"),
            name=tpl_name,
            source_type="merged",
            headings=merged_headings,
            body=merged_body,
            caption=merged_caption,
            page=merged_page,
            metadata=merged_metadata,
        )

    # ------------------------------------------------------------------ 局部合并
    def _merge_heading(
        self,
        img_h: Optional[HeadingRule],
        docx_h: Optional[HeadingRule],
        log: List[Dict[str, Any]],
    ) -> HeadingRule:
        """合并单级 heading。

        - level：以存在的最高优先级为准（二者应一致；不一致取 docx）
        - text_pattern：image 优先（docx 通常无此信息）
        - font / paragraph：docx 优先（量化字段更可靠）
        - style_name：docx 优先（docx 有真实 styleId）
        """
        if img_h is None and docx_h is not None:
            log.append(
                {
                    "field": f"headings[{docx_h.level}]",
                    "action": "docx_only",
                }
            )
            return copy.deepcopy(docx_h)
        if docx_h is None and img_h is not None:
            log.append(
                {
                    "field": f"headings[{img_h.level}]",
                    "action": "image_only",
                }
            )
            return copy.deepcopy(img_h)
        if img_h is None and docx_h is None:  # pragma: no cover - 调用方保证
            raise ValueError("both headings are None")

        assert img_h is not None and docx_h is not None
        level = docx_h.level if docx_h.level else img_h.level
        # text_pattern：image 优先；image 为空时退化 docx
        text_pattern = img_h.text_pattern or docx_h.text_pattern
        if (
            img_h.text_pattern
            and docx_h.text_pattern
            and img_h.text_pattern != docx_h.text_pattern
        ):
            log.append(
                {
                    "field": f"headings[{level}].text_pattern",
                    "action": "image_overrides_docx",
                    "docx_value": docx_h.text_pattern,
                    "image_value": img_h.text_pattern,
                }
            )
        elif not img_h.text_pattern and docx_h.text_pattern:
            log.append(
                {
                    "field": f"headings[{level}].text_pattern",
                    "action": "docx_only",
                }
            )

        # font：docx 优先（字段级合并，docx 非 None 字段覆盖 image）
        merged_font = img_h.font.merge(docx_h.font)
        self._log_font_overrides(
            f"headings[{level}].font", img_h.font, docx_h.font, merged_font, log
        )

        # paragraph：docx 优先
        merged_para = img_h.paragraph.merge(docx_h.paragraph)
        self._log_paragraph_overrides(
            f"headings[{level}].paragraph",
            img_h.paragraph,
            docx_h.paragraph,
            merged_para,
            log,
        )

        # style_name：docx 优先
        style_name = docx_h.style_name or img_h.style_name

        return HeadingRule(
            level=level,
            text_pattern=text_pattern,
            font=merged_font,
            paragraph=merged_para,
            style_name=style_name,
        )

    def _merge_body(
        self,
        img_body: BodyRule,
        docx_body: BodyRule,
        log: List[Dict[str, Any]],
    ) -> BodyRule:
        merged_font = img_body.font.merge(docx_body.font)
        self._log_font_overrides(
            "body.font", img_body.font, docx_body.font, merged_font, log
        )
        merged_para = img_body.paragraph.merge(docx_body.paragraph)
        self._log_paragraph_overrides(
            "body.paragraph",
            img_body.paragraph,
            docx_body.paragraph,
            merged_para,
            log,
        )
        style_name = docx_body.style_name or img_body.style_name
        return BodyRule(font=merged_font, paragraph=merged_para, style_name=style_name)

    def _merge_caption(
        self,
        img_cap: CaptionRule,
        docx_cap: CaptionRule,
        log: List[Dict[str, Any]],
    ) -> CaptionRule:
        merged_font = img_cap.font.merge(docx_cap.font)
        self._log_font_overrides(
            "caption.font", img_cap.font, docx_cap.font, merged_font, log
        )
        merged_para = img_cap.paragraph.merge(docx_cap.paragraph)
        self._log_paragraph_overrides(
            "caption.paragraph",
            img_cap.paragraph,
            docx_cap.paragraph,
            merged_para,
            log,
        )
        # label_pattern：image 优先（docx 通常无此信息）
        label_pattern = img_cap.label_pattern or docx_cap.label_pattern
        if (
            img_cap.label_pattern
            and docx_cap.label_pattern
            and img_cap.label_pattern != docx_cap.label_pattern
        ):
            log.append(
                {
                    "field": "caption.label_pattern",
                    "action": "image_overrides_docx",
                    "docx_value": docx_cap.label_pattern,
                    "image_value": img_cap.label_pattern,
                }
            )
        return CaptionRule(
            font=merged_font,
            paragraph=merged_para,
            label_pattern=label_pattern,
        )

    def _merge_page(
        self,
        img_page: PageRule,
        docx_page: PageRule,
        log: List[Dict[str, Any]],
    ) -> PageRule:
        """page：docx 量化优先（image 视觉估测不可靠）。"""
        for field in (
            "margin_top_cm",
            "margin_bottom_cm",
            "margin_left_cm",
            "margin_right_cm",
        ):
            docx_v = getattr(docx_page, field)
            img_v = getattr(img_page, field)
            if docx_v is not None and img_v is not None and docx_v != img_v:
                log.append(
                    {
                        "field": f"page.{field}",
                        "action": "docx_overrides_image",
                        "image_value": img_v,
                        "docx_value": docx_v,
                    }
                )
        merged = img_page.merge(docx_page)
        # 注意：PageRule.merge 语义是 other 非 None 覆盖 self，
        # 这里 img_page.merge(docx_page) 等价于 docx 优先，符合预期
        return merged

    # ------------------------------------------------------------------ 日志辅助
    @staticmethod
    def _log_font_overrides(
        field_prefix: str,
        img: FontRule,
        docx: FontRule,
        merged: FontRule,
        log: List[Dict[str, Any]],
    ) -> None:
        for f in ("font_name", "size_pt", "bold", "italic", "color"):
            img_v = getattr(img, f)
            docx_v = getattr(docx, f)
            if docx_v is not None and img_v is not None and docx_v != img_v:
                log.append(
                    {
                        "field": f"{field_prefix}.{f}",
                        "action": "docx_overrides_image",
                        "image_value": img_v,
                        "docx_value": docx_v,
                    }
                )

    @staticmethod
    def _log_paragraph_overrides(
        field_prefix: str,
        img: ParagraphRule,
        docx: ParagraphRule,
        merged: ParagraphRule,
        log: List[Dict[str, Any]],
    ) -> None:
        for f in (
            "line_spacing",
            "line_spacing_rule",
            "first_line_indent_chars",
            "first_line_indent_pt",
            "alignment",
            "space_before_pt",
            "space_after_pt",
        ):
            img_v = getattr(img, f)
            docx_v = getattr(docx, f)
            if docx_v is not None and img_v is not None and docx_v != img_v:
                log.append(
                    {
                        "field": f"{field_prefix}.{f}",
                        "action": "docx_overrides_image",
                        "image_value": img_v,
                        "docx_value": docx_v,
                    }
                )

    # ------------------------------------------------------------------ 补丁合并
    def merge_partial(
        self, base: FormatTemplate, patch: Dict[str, Any]
    ) -> FormatTemplate:
        """手动补丁合并：用 ``patch`` 中的字段覆盖 ``base``。

        ``patch`` 形如::

            {
                "name": "新名称",
                "body": {"font": {"size_pt": 12.0}},
                "headings": [{"level": 1, "text_pattern": "第\\d+章"}],
                "metadata": {"school": "辽宁大学"}
            }

        只覆盖 patch 中显式出现的字段，未出现的字段保持 base 不变。
        """
        # 用 to_dict/from_dict 做深拷贝，避免污染 base
        merged = FormatTemplate.from_dict(base.to_dict())

        if "name" in patch and patch["name"]:
            merged.name = str(patch["name"])
        if "source_type" in patch and patch["source_type"]:
            merged.source_type = str(patch["source_type"])

        if "body" in patch and isinstance(patch["body"], dict):
            b = patch["body"]
            if "font" in b:
                merged.body = BodyRule(
                    font=merged.body.font.merge(FontRule.from_dict(b["font"])),
                    paragraph=merged.body.paragraph,
                    style_name=merged.body.style_name,
                )
            if "paragraph" in b:
                merged.body = BodyRule(
                    font=merged.body.font,
                    paragraph=merged.body.paragraph.merge(
                        ParagraphRule.from_dict(b["paragraph"])
                    ),
                    style_name=merged.body.style_name,
                )
            if "style_name" in b:
                merged.body.style_name = b["style_name"]

        if "caption" in patch and isinstance(patch["caption"], dict):
            c = patch["caption"]
            new_font = merged.caption.font
            new_para = merged.caption.paragraph
            new_label = merged.caption.label_pattern
            if "font" in c:
                new_font = new_font.merge(FontRule.from_dict(c["font"]))
            if "paragraph" in c:
                new_para = new_para.merge(ParagraphRule.from_dict(c["paragraph"]))
            if "label_pattern" in c and c["label_pattern"]:
                new_label = str(c["label_pattern"])
            merged.caption = CaptionRule(
                font=new_font, paragraph=new_para, label_pattern=new_label
            )

        if "page" in patch and isinstance(patch["page"], dict):
            merged.page = merged.page.merge(PageRule.from_dict(patch["page"]))

        if "headings" in patch and isinstance(patch["headings"], list):
            existing = {h.level: h for h in merged.headings}
            for h in patch["headings"]:
                if not isinstance(h, dict) or "level" not in h:
                    continue
                lvl = int(h["level"])
                patch_h = HeadingRule.from_dict(h)
                if lvl in existing:
                    base = existing[lvl]
                    # patch 字段优先覆盖 base（merge_partial 语义）
                    existing[lvl] = HeadingRule(
                        level=lvl,
                        text_pattern=patch_h.text_pattern or base.text_pattern,
                        font=base.font.merge(patch_h.font),
                        paragraph=base.paragraph.merge(patch_h.paragraph),
                        style_name=patch_h.style_name or base.style_name,
                    )
                else:
                    existing[lvl] = patch_h
            merged.headings = sorted(existing.values(), key=lambda x: x.level)

        if "metadata" in patch and isinstance(patch["metadata"], dict):
            new_meta = dict(merged.metadata)
            new_meta.update(patch["metadata"])
            merged.metadata = new_meta

        return merged
