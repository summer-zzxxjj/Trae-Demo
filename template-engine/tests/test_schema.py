"""验证 schema.py 各 dataclass 的 to_dict / from_dict 往返一致性。"""
from __future__ import annotations

import os
import sys
import unittest

# src-layout：把 ../src 加入 sys.path，便于未安装时直接运行测试
_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from template_engine.schema import (
    BodyRule,
    CaptionRule,
    FontRule,
    FormatTemplate,
    HeadingRule,
    PageRule,
    ParagraphRule,
    RecognizerError,
    TemplateEngineError,
    TemplateNotFoundError,
    UnsupportedFormatError,
    _to_bool,
    _to_float,
    _to_int,
)


class FontRuleTest(unittest.TestCase):
    def test_round_trip_full(self):
        r = FontRule(
            font_name="宋体",
            size_pt=12.0,
            bold=True,
            italic=False,
            color="FF0000",
        )
        d = r.to_dict()
        r2 = FontRule.from_dict(d)
        self.assertEqual(r, r2)

    def test_round_trip_empty(self):
        r = FontRule()
        self.assertEqual(r, FontRule.from_dict(r.to_dict()))
        self.assertIsNone(r.font_name)
        self.assertIsNone(r.size_pt)

    def test_merge_other_overrides_self(self):
        a = FontRule(font_name="宋体", size_pt=12.0, bold=True)
        b = FontRule(font_name="黑体", italic=True)
        merged = a.merge(b)
        # b 非 None 字段覆盖 a
        self.assertEqual(merged.font_name, "黑体")
        self.assertEqual(merged.size_pt, 12.0)  # b 没指定，保留 a
        self.assertTrue(merged.bold)
        self.assertTrue(merged.italic)

    def test_from_dict_coerce_str_to_float(self):
        r = FontRule.from_dict({"size_pt": "12.5", "bold": "true", "italic": 0})
        self.assertEqual(r.size_pt, 12.5)
        self.assertTrue(r.bold)
        self.assertFalse(r.italic)


class ParagraphRuleTest(unittest.TestCase):
    def test_round_trip_full(self):
        r = ParagraphRule(
            line_spacing=1.5,
            line_spacing_rule="multiple",
            first_line_indent_chars=2.0,
            first_line_indent_pt=None,
            alignment=3,
            space_before_pt=0.0,
            space_after_pt=6.0,
        )
        self.assertEqual(r, ParagraphRule.from_dict(r.to_dict()))

    def test_merge(self):
        a = ParagraphRule(line_spacing=1.5, alignment=0)
        b = ParagraphRule(alignment=3, space_after_pt=6.0)
        m = a.merge(b)
        self.assertEqual(m.line_spacing, 1.5)
        self.assertEqual(m.alignment, 3)
        self.assertEqual(m.space_after_pt, 6.0)


class HeadingRuleTest(unittest.TestCase):
    def test_round_trip(self):
        h = HeadingRule(
            level=2,
            text_pattern=r"\d+\.\d+",
            font=FontRule(font_name="黑体", size_pt=14.0, bold=True),
            paragraph=ParagraphRule(alignment=1, space_before_pt=12.0),
            style_name="Heading2",
        )
        h2 = HeadingRule.from_dict(h.to_dict())
        self.assertEqual(h, h2)
        self.assertEqual(h2.font.size_pt, 14.0)
        self.assertEqual(h2.paragraph.alignment, 1)


class BodyCaptionPageTest(unittest.TestCase):
    def test_body_round_trip(self):
        b = BodyRule(
            font=FontRule(font_name="宋体", size_pt=12.0),
            paragraph=ParagraphRule(line_spacing=1.5, alignment=3),
            style_name="Normal",
        )
        self.assertEqual(b, BodyRule.from_dict(b.to_dict()))

    def test_caption_default_label(self):
        c = CaptionRule()
        self.assertEqual(c.label_pattern, "图 {chapter}-{seq}")
        c2 = CaptionRule.from_dict({"label_pattern": "图 {chapter}-{seq}"})
        self.assertEqual(c2.label_pattern, "图 {chapter}-{seq}")

    def test_caption_round_trip(self):
        c = CaptionRule(
            font=FontRule(font_name="宋体", size_pt=10.5),
            paragraph=ParagraphRule(alignment=1),
            label_pattern="图 {n}-{seq}",
        )
        self.assertEqual(c, CaptionRule.from_dict(c.to_dict()))

    def test_page_round_trip(self):
        p = PageRule(
            margin_top_cm=2.54,
            margin_bottom_cm=2.54,
            margin_left_cm=3.17,
            margin_right_cm=3.17,
            page_size="A4",
        )
        self.assertEqual(p, PageRule.from_dict(p.to_dict()))

    def test_page_merge(self):
        a = PageRule(margin_top_cm=2.0, page_size="A4")
        b = PageRule(margin_top_cm=2.54, margin_left_cm=3.17)
        m = a.merge(b)
        self.assertEqual(m.margin_top_cm, 2.54)
        self.assertEqual(m.margin_left_cm, 3.17)
        self.assertEqual(m.page_size, "A4")


class FormatTemplateTest(unittest.TestCase):
    def _sample_template(self) -> FormatTemplate:
        return FormatTemplate(
            id="tpl_test1",
            name="测试模板",
            source_type="merged",
            headings=[
                HeadingRule(
                    level=1,
                    text_pattern=r"第\d+章",
                    font=FontRule(font_name="黑体", size_pt=16.0, bold=True),
                    paragraph=ParagraphRule(alignment=1, space_before_pt=24.0),
                    style_name="Heading1",
                ),
                HeadingRule(
                    level=2,
                    text_pattern=r"\d+\.\d+",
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
                label_pattern="图 {chapter}-{seq}",
            ),
            page=PageRule(
                margin_top_cm=2.54,
                margin_bottom_cm=2.54,
                margin_left_cm=3.17,
                margin_right_cm=3.17,
                page_size="A4",
            ),
            metadata={"school": "辽宁大学", "degree": "本科"},
        )

    def test_round_trip(self):
        t = self._sample_template()
        d = t.to_dict()
        t2 = FormatTemplate.from_dict(d)
        self.assertEqual(t, t2)

    def test_to_dict_has_required_keys(self):
        d = self._sample_template().to_dict()
        for key in (
            "id",
            "name",
            "source_type",
            "headings",
            "body",
            "caption",
            "page",
            "metadata",
            "created_at",
        ):
            self.assertIn(key, d)
        self.assertEqual(len(d["headings"]), 2)
        self.assertEqual(d["headings"][0]["level"], 1)

    def test_heading_for_level(self):
        t = self._sample_template()
        h = t.heading_for_level(1)
        self.assertIsNotNone(h)
        self.assertEqual(h.text_pattern, r"第\d+章")
        self.assertIsNone(t.heading_for_level(99))

    def test_created_at_auto_filled(self):
        t = FormatTemplate(id="x", name="y")
        self.assertTrue(t.created_at)

    def test_from_dict_missing_id_generates_one(self):
        d = {"name": "no_id", "source_type": "image"}
        t = FormatTemplate.from_dict(d)
        self.assertTrue(t.id.startswith("tpl_"))
        self.assertEqual(t.source_type, "image")


class ExceptionsTest(unittest.TestCase):
    def test_recognizer_error_carries_raw(self):
        err = RecognizerError("bad json", raw_response="raw text")
        self.assertEqual(err.raw_response, "raw text")
        self.assertIn("bad json", str(err))

    def test_inheritance(self):
        self.assertTrue(issubclass(RecognizerError, TemplateEngineError))
        self.assertTrue(issubclass(UnsupportedFormatError, TemplateEngineError))
        self.assertTrue(issubclass(TemplateNotFoundError, TemplateEngineError))


class CoerceHelpersTest(unittest.TestCase):
    def test_to_float(self):
        self.assertIsNone(_to_float(None))
        self.assertEqual(_to_float("1.5"), 1.5)
        self.assertIsNone(_to_float("abc"))

    def test_to_int(self):
        self.assertIsNone(_to_int(None))
        self.assertEqual(_to_int("3"), 3)
        self.assertIsNone(_to_int("x"))

    def test_to_bool(self):
        self.assertIsNone(_to_bool(None))
        self.assertTrue(_to_bool(True))
        self.assertTrue(_to_bool("true"))
        self.assertTrue(_to_bool(1))
        self.assertFalse(_to_bool("no"))
        self.assertFalse(_to_bool(0))
        self.assertIsNone(_to_bool("maybe"))


if __name__ == "__main__":
    unittest.main()
