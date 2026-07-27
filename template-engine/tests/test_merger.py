"""验证 merger.py 的合并优先级与字段覆盖。

冲突消解优先级（spec）：
  - docx > image: 量化字段 font/paragraph/page
  - image > docx: 语义字段 text_pattern / metadata / caption.label_pattern
"""
from __future__ import annotations

import os
import sys
import unittest

# src-layout：把 ../src 加入 sys.path，便于未安装时直接运行测试
_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from template_engine.merger import TemplateMerger
from template_engine.schema import (
    BodyRule,
    CaptionRule,
    FontRule,
    FormatTemplate,
    HeadingRule,
    PageRule,
    ParagraphRule,
)


def _image_template() -> FormatTemplate:
    """图片识别模板：擅长 text_pattern + metadata，font 估测不可靠。"""
    return FormatTemplate(
        id="tpl_img",
        name="图片模板",
        source_type="image",
        headings=[
            HeadingRule(
                level=1,
                text_pattern=r"第\d+章",
                font=FontRule(font_name="宋体", size_pt=14.0),  # 估测错
                paragraph=ParagraphRule(alignment=1, line_spacing=1.5),
                style_name=None,
            ),
            HeadingRule(
                level=2,
                text_pattern=r"\d+\.\d+",
                font=FontRule(font_name="宋体", size_pt=12.0),
                paragraph=ParagraphRule(alignment=0),
                style_name=None,
            ),
        ],
        body=BodyRule(
            font=FontRule(font_name="宋体", size_pt=12.0),
            paragraph=ParagraphRule(line_spacing=1.5, alignment=3),
        ),
        caption=CaptionRule(
            font=FontRule(font_name="宋体", size_pt=10.5),
            paragraph=ParagraphRule(alignment=1),
            label_pattern="图 {chapter}-{seq}",
        ),
        page=PageRule(
            margin_top_cm=2.5,  # 估测
            margin_left_cm=3.0,
            page_size="A4",
        ),
        metadata={"school": "辽宁大学", "degree": "本科"},
    )


def _docx_template() -> FormatTemplate:
    """docx 解析模板：font/paragraph 可靠，无 text_pattern / metadata。"""
    return FormatTemplate(
        id="tpl_docx",
        name="docx模板",
        source_type="docx",
        headings=[
            HeadingRule(
                level=1,
                text_pattern=None,  # docx 通常无此信息
                font=FontRule(font_name="黑体", size_pt=16.0, bold=True),
                paragraph=ParagraphRule(alignment=1, space_before_pt=24.0),
                style_name="Heading1",
            ),
            HeadingRule(
                level=2,
                text_pattern=None,
                font=FontRule(font_name="黑体", size_pt=14.0, bold=True),
                paragraph=ParagraphRule(alignment=0, space_before_pt=12.0),
                style_name="Heading2",
            ),
        ],
        body=BodyRule(
            font=FontRule(font_name="宋体", size_pt=12.0),
            paragraph=ParagraphRule(
                line_spacing=1.5,
                line_spacing_rule="multiple",
                first_line_indent_chars=2.0,
                alignment=3,
            ),
            style_name="Normal",
        ),
        caption=CaptionRule(
            font=FontRule(font_name="宋体", size_pt=10.5),
            paragraph=ParagraphRule(alignment=1),
            label_pattern="图 {n}-{seq}",  # 与 image 不同，验证 image 覆盖
        ),
        page=PageRule(
            margin_top_cm=2.54,  # 真实样式表
            margin_left_cm=3.17,
            page_size="A4",
        ),
        metadata={"source_docx": "/tmp/x.docx"},
    )


class MergePriorityTest(unittest.TestCase):
    def setUp(self):
        self.merger = TemplateMerger()
        self.merged = self.merger.merge(_image_template(), _docx_template())

    def test_source_type_is_merged(self):
        self.assertEqual(self.merged.source_type, "merged")

    def test_id_is_new(self):
        self.assertNotEqual(self.merged.id, "tpl_img")
        self.assertNotEqual(self.merged.id, "tpl_docx")

    def test_docx_font_overrides_image_font(self):
        """docx 量化字段覆盖 image：H1 字体由 黑体 16pt 覆盖 宋体 14pt。"""
        h1 = self.merged.heading_for_level(1)
        self.assertEqual(h1.font.font_name, "黑体")
        self.assertEqual(h1.font.size_pt, 16.0)
        self.assertTrue(h1.font.bold)

    def test_image_text_pattern_wins(self):
        """image 语义字段覆盖 docx：text_pattern 来自 image。"""
        h1 = self.merged.heading_for_level(1)
        self.assertEqual(h1.text_pattern, r"第\d+章")
        h2 = self.merged.heading_for_level(2)
        self.assertEqual(h2.text_pattern, r"\d+\.\d+")

    def test_docx_style_name_wins(self):
        h1 = self.merged.heading_for_level(1)
        self.assertEqual(h1.style_name, "Heading1")

    def test_docx_paragraph_overrides_image(self):
        """docx 段落字段覆盖 image：space_before_pt 来自 docx（24.0）。"""
        h1 = self.merged.heading_for_level(1)
        self.assertEqual(h1.paragraph.space_before_pt, 24.0)
        # image 有 line_spacing=1.5，docx 没有 → 保留 image
        self.assertEqual(h1.paragraph.line_spacing, 1.5)
        # alignment 一致（都为 1），不变
        self.assertEqual(h1.paragraph.alignment, 1)

    def test_caption_label_pattern_image_wins(self):
        """image 的 label_pattern 覆盖 docx。"""
        self.assertEqual(
            self.merged.caption.label_pattern, "图 {chapter}-{seq}"
        )

    def test_caption_font_docx_wins(self):
        """caption 的 font 由 docx 提供（量化字段）。"""
        # docx 与 image 一致：宋体 10.5
        self.assertEqual(self.merged.caption.font.font_name, "宋体")
        self.assertEqual(self.merged.caption.font.size_pt, 10.5)

    def test_page_docx_wins(self):
        """page 量化字段以 docx 为准。"""
        self.assertEqual(self.merged.page.margin_top_cm, 2.54)
        self.assertEqual(self.merged.page.margin_left_cm, 3.17)

    def test_metadata_image_overrides_docx(self):
        """image.metadata 覆盖 docx.metadata；docx 独有的 key 保留。"""
        self.assertEqual(self.merged.metadata.get("school"), "辽宁大学")
        self.assertEqual(self.merged.metadata.get("degree"), "本科")
        # docx 独有
        self.assertEqual(self.merged.metadata.get("source_docx"), "/tmp/x.docx")

    def test_merge_log_populated(self):
        log = self.merged.metadata.get("_merge_log")
        self.assertIsInstance(log, list)
        self.assertTrue(log, "_merge_log should not be empty")
        # 至少有一条 docx_overrides_image 记录
        actions = [entry.get("action") for entry in log]
        self.assertIn("docx_overrides_image", actions)
        # 至少有一条 image_overrides_docx（text_pattern / metadata / label_pattern）
        self.assertIn("image_overrides_docx", actions)

    def test_source_ids_recorded(self):
        self.assertEqual(self.merged.metadata["_source_image_id"], "tpl_img")
        self.assertEqual(self.merged.metadata["_source_docx_id"], "tpl_docx")

    def test_at_least_3_levels(self):
        """合并后至少有 Heading1~3。"""
        levels = [h.level for h in self.merged.headings]
        self.assertIn(1, levels)
        self.assertIn(2, levels)
        self.assertIn(3, levels)


class MergeOneSideMissingTest(unittest.TestCase):
    def test_image_only_level_kept(self):
        """image 有 level 4 但 docx 没有 → 保留 image 的 level 4。"""
        img = _image_template()
        img.headings.append(
            HeadingRule(
                level=4,
                text_pattern=r"\d+\.\d+\.\d+\.\d+",
                font=FontRule(font_name="黑体", size_pt=12.0),
                paragraph=ParagraphRule(),
            )
        )
        merged = TemplateMerger().merge(img, _docx_template())
        h4 = merged.heading_for_level(4)
        self.assertIsNotNone(h4)
        self.assertEqual(h4.text_pattern, r"\d+\.\d+\.\d+\.\d+")

    def test_docx_only_level_kept(self):
        """docx 有 level 5 但 image 没有 → 保留 docx 的 level 5。"""
        docx = _docx_template()
        docx.headings.append(
            HeadingRule(
                level=5,
                font=FontRule(font_name="黑体", size_pt=11.0),
                paragraph=ParagraphRule(),
                style_name="Heading5",
            )
        )
        merged = TemplateMerger().merge(_image_template(), docx)
        h5 = merged.heading_for_level(5)
        self.assertIsNotNone(h5)
        self.assertEqual(h5.style_name, "Heading5")


class MergePartialTest(unittest.TestCase):
    def test_patch_overrides_base_font(self):
        base = _docx_template()
        merger = TemplateMerger()
        patched = merger.merge_partial(
            base,
            {
                "body": {
                    "font": {"size_pt": 14.0},  # 覆盖 12.0
                }
            },
        )
        self.assertEqual(patched.body.font.size_pt, 14.0)
        # 未覆盖的字段保留
        self.assertEqual(patched.body.font.font_name, "宋体")
        # base 不被污染
        self.assertEqual(base.body.font.size_pt, 12.0)

    def test_patch_overrides_text_pattern(self):
        base = _docx_template()
        merger = TemplateMerger()
        patched = merger.merge_partial(
            base,
            {
                "headings": [
                    {"level": 1, "text_pattern": r"Chapter \d+"},
                ]
            },
        )
        h1 = patched.heading_for_level(1)
        self.assertEqual(h1.text_pattern, r"Chapter \d+")
        # 其他字段保留
        self.assertEqual(h1.font.font_name, "黑体")

    def test_patch_adds_new_heading_level(self):
        base = _docx_template()
        merger = TemplateMerger()
        patched = merger.merge_partial(
            base,
            {
                "headings": [
                    {"level": 4, "text_pattern": r"\d+\.\d+\.\d+\.\d+"},
                ]
            },
        )
        h4 = patched.heading_for_level(4)
        self.assertIsNotNone(h4)
        self.assertEqual(h4.text_pattern, r"\d+\.\d+\.\d+\.\d+")

    def test_patch_metadata_merged(self):
        base = _docx_template()
        merger = TemplateMerger()
        patched = merger.merge_partial(
            base,
            {"metadata": {"school": "辽宁大学", "major": "计算机"}},
        )
        self.assertEqual(patched.metadata.get("school"), "辽宁大学")
        self.assertEqual(patched.metadata.get("major"), "计算机")
        # 原 metadata 保留
        self.assertEqual(patched.metadata.get("source_docx"), "/tmp/x.docx")

    def test_patch_caption_label(self):
        base = _docx_template()
        merger = TemplateMerger()
        patched = merger.merge_partial(
            base, {"caption": {"label_pattern": "Fig {chapter}.{seq}"}}
        )
        self.assertEqual(patched.caption.label_pattern, "Fig {chapter}.{seq}")


if __name__ == "__main__":
    unittest.main()
