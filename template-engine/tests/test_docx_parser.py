"""验证 docx_parser.py 的 OOXML 解析与单位换算。

构造一个最小的 .docx（zip 包含 word/styles.xml + word/document.xml），
不依赖真实 Word/WPS，纯函数验证。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import zipfile

# src-layout：把 ../src 加入 sys.path，便于未安装时直接运行测试
_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from template_engine.docx_parser import (
    DocxFormatParser,
    _half_points_to_pt,
    _line_spacing,
    _twips_to_pt,
    parse_document_paragraphs,
    parse_styles_xml,
)
from template_engine.schema import UnsupportedFormatError


# 最小 styles.xml：Heading1 + Normal + Caption
_STYLES_XML = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr>
      <w:spacing w:before="480" w:after="360" w:line="360" w:lineRule="auto"/>
      <w:jc w:val="center"/>
    </w:pPr>
    <w:rPr>
      <w:rFonts w:eastAsia="\xe9\xbb\x91\xe4\xbd\x93" w:ascii="SimHei"/>
      <w:sz w:val="32"/>
      <w:b/>
      <w:color w:val="000000"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:pPr>
      <w:spacing w:line="360" w:lineRule="auto"/>
      <w:ind w:firstLineChars="200" w:firstLine="480"/>
      <w:jc w:val="both"/>
    </w:pPr>
    <w:rPr>
      <w:rFonts w:eastAsia="\xe5\xae\x8b\xe4\xbd\x93" w:ascii="SimSun"/>
      <w:sz w:val="24"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Caption">
    <w:name w:val="caption"/>
    <w:pPr>
      <w:jc w:val="center"/>
    </w:pPr>
    <w:rPr>
      <w:rFonts w:eastAsia="\xe5\xae\x8b\xe4\xbd\x93"/>
      <w:sz w:val="21"/>
    </w:rPr>
  </w:style>
</w:styles>
"""

# 最小 document.xml：1 个 Heading1 段落 + 1 个正文段落 + 1 个 Caption 段落
_DOCUMENT_XML = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>
      <w:pPr>
        <w:pStyle w:val="Heading1"/>
        <w:spacing w:before="600"/>
      </w:pPr>
      <w:r>
        <w:rPr>
          <w:sz w:val="36"/>
        </w:rPr>
        <w:t>\xe7\xac\xac1\xe7\xab\xa0 \xe7\xbb\xaa\xe8\xae\xba</w:t>
      </w:r>
    </w:p>
    <w:p>
      <w:pPr>
        <w:pStyle w:val="Normal"/>
      </w:pPr>
      <w:r>
        <w:t>\xe6\x9c\xac\xe7\xa0\x94\xe7\xa9\xb6\xe4\xb8\xbb\xe8\xa6\x81\xe5\x85\xb3\xe6\xb3\xa8...</w:t>
      </w:r>
    </w:p>
    <w:p>
      <w:pPr>
        <w:pStyle w:val="Caption"/>
      </w:pPr>
      <w:r>
        <w:t>\xe5\x9b\xbe 1-1 \xe7\xa4\xba\xe4\xbe\x8b\xe5\x9b\xbe</w:t>
      </w:r>
    </w:p>
  </w:body>
</w:document>
"""


class UnitConversionTest(unittest.TestCase):
    def test_half_points_to_pt(self):
        # w:sz=24 → 12pt（小四）
        self.assertEqual(_half_points_to_pt("24"), 12.0)
        # w:sz=32 → 16pt（三号）
        self.assertEqual(_half_points_to_pt("32"), 16.0)
        self.assertIsNone(_half_points_to_pt(None))
        self.assertIsNone(_half_points_to_pt("abc"))

    def test_twips_to_pt(self):
        # 480 twips = 24pt
        self.assertEqual(_twips_to_pt("480"), 24.0)
        # 360 twips = 18pt
        self.assertAlmostEqual(_twips_to_pt("360"), 18.0)

    def test_line_spacing_multiple(self):
        # line=360, rule=auto → 1.5 倍
        ls, rule = _line_spacing("360", "auto")
        self.assertAlmostEqual(ls, 1.5)
        self.assertEqual(rule, "multiple")

    def test_line_spacing_exact(self):
        # line=400, rule=exact → 20pt
        ls, rule = _line_spacing("400", "exact")
        self.assertAlmostEqual(ls, 20.0)
        self.assertEqual(rule, "exact")

    def test_line_spacing_atleast(self):
        ls, rule = _line_spacing("400", "atLeast")
        self.assertAlmostEqual(ls, 20.0)
        self.assertEqual(rule, "atLeast")

    def test_line_spacing_none(self):
        self.assertEqual(_line_spacing(None, None), (None, None))


class ParseStylesXmlTest(unittest.TestCase):
    def test_parses_known_styles(self):
        styles = parse_styles_xml(_STYLES_XML)
        self.assertIn("Heading1", styles)
        self.assertIn("Normal", styles)
        self.assertIn("Caption", styles)

        h1 = styles["Heading1"]
        self.assertEqual(h1["kind"], "heading")
        self.assertEqual(h1["level"], 1)
        self.assertEqual(h1["based_on"], "Normal")

        # 字体：eastAsia 优先（黑体的 utf-8）
        self.assertEqual(h1["font"]["font_name"], "黑体")
        # w:sz=32 → 16pt
        self.assertEqual(h1["font"]["size_pt"], 16.0)
        self.assertTrue(h1["font"]["bold"])
        self.assertEqual(h1["font"]["color"], "000000")

        # 段落：before=480 twips → 24pt；after=360 → 18pt
        self.assertEqual(h1["paragraph"]["space_before_pt"], 24.0)
        self.assertAlmostEqual(h1["paragraph"]["space_after_pt"], 18.0)
        # line=360, auto → 1.5 倍
        self.assertAlmostEqual(h1["paragraph"]["line_spacing"], 1.5)
        self.assertEqual(h1["paragraph"]["line_spacing_rule"], "multiple")
        # jc=center → 1
        self.assertEqual(h1["paragraph"]["alignment"], 1)

    def test_normal_style_first_line_indent_chars(self):
        styles = parse_styles_xml(_STYLES_XML)
        normal = styles["Normal"]
        self.assertEqual(normal["kind"], "body")
        # firstLineChars=200 → 2 字符
        self.assertEqual(normal["paragraph"]["first_line_indent_chars"], 2.0)
        # firstLine=480 twips → 24pt
        self.assertEqual(normal["paragraph"]["first_line_indent_pt"], 24.0)
        # jc=both → 3
        self.assertEqual(normal["paragraph"]["alignment"], 3)
        self.assertEqual(normal["font"]["font_name"], "宋体")
        self.assertEqual(normal["font"]["size_pt"], 12.0)

    def test_caption_style(self):
        styles = parse_styles_xml(_STYLES_XML)
        cap = styles["Caption"]
        self.assertEqual(cap["kind"], "caption")
        self.assertEqual(cap["font"]["size_pt"], 10.5)  # 21 / 2
        self.assertEqual(cap["paragraph"]["alignment"], 1)


class ParseDocumentParagraphsTest(unittest.TestCase):
    def test_parses_paragraphs(self):
        paragraphs = parse_document_paragraphs(_DOCUMENT_XML)
        self.assertEqual(len(paragraphs), 3)

        p0 = paragraphs[0]
        self.assertEqual(p0["index"], 0)
        self.assertEqual(p0["style_id"], "Heading1")
        # 段落直接 rPr：w:sz=36 → 18pt
        self.assertEqual(p0["font"]["size_pt"], 18.0)
        # 段落直接 pPr：before=600 twips → 30pt
        self.assertEqual(p0["paragraph"]["space_before_pt"], 30.0)
        # text 含中文
        self.assertIn("第1章", p0["text"])

        p1 = paragraphs[1]
        self.assertEqual(p1["style_id"], "Normal")
        self.assertIn("本研究主要关注", p1["text"])

        p2 = paragraphs[2]
        self.assertEqual(p2["style_id"], "Caption")
        self.assertIn("图 1-1", p2["text"])


def _write_minimal_docx(path: str) -> None:
    """把 _STYLES_XML + _DOCUMENT_XML 写入一个最小 .docx zip。"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/styles.xml", _STYLES_XML)
        zf.writestr("word/document.xml", _DOCUMENT_XML)
        # OOXML 要求 [Content_Types].xml 存在；本解析器不读它，但仍写入以保持合法
        zf.writestr(
            "[Content_Types].xml",
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            b'<Default Extension="xml" ContentType="application/xml"/>'
            b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            b"</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>',
        )


class DocxFormatParserTest(unittest.TestCase):
    def test_parse_minimal_docx(self):
        with tempfile.TemporaryDirectory() as tmp:
            docx_path = os.path.join(tmp, "sample.docx")
            _write_minimal_docx(docx_path)

            tpl = DocxFormatParser().parse(docx_path, name="sample")
            self.assertEqual(tpl.source_type, "docx")
            self.assertEqual(tpl.name, "sample")
            # 至少有 Heading1~3
            levels = [h.level for h in tpl.headings]
            self.assertIn(1, levels)
            self.assertIn(2, levels)
            self.assertIn(3, levels)

            h1 = tpl.heading_for_level(1)
            # 段落直接 rPr 覆盖 style：w:sz=36 → 18pt
            self.assertEqual(h1.font.size_pt, 18.0)
            # style 提供的字体名（黑体）
            self.assertEqual(h1.font.font_name, "黑体")
            # 段落直接 pPr 覆盖 style：before=600 twips → 30pt
            self.assertEqual(h1.paragraph.space_before_pt, 30.0)
            # style 提供的对齐：center
            self.assertEqual(h1.paragraph.alignment, 1)
            # style_name
            self.assertEqual(h1.style_name, "Heading1")
            # text_pattern 由 level 推断
            self.assertEqual(h1.text_pattern, r"第\d+章")

            # body 来自 Normal 样式
            self.assertEqual(tpl.body.style_name, "Normal")
            self.assertEqual(tpl.body.font.font_name, "宋体")
            self.assertEqual(tpl.body.font.size_pt, 12.0)
            self.assertEqual(tpl.body.paragraph.first_line_indent_chars, 2.0)
            self.assertEqual(tpl.body.paragraph.alignment, 3)

            # caption
            self.assertEqual(tpl.caption.font.size_pt, 10.5)

            # metadata
            self.assertEqual(tpl.metadata["source_docx"], docx_path)

    def test_wps_unsupported(self):
        with tempfile.TemporaryDirectory() as tmp:
            wps_path = os.path.join(tmp, "sample.wps")
            with open(wps_path, "wb") as f:
                f.write(b"fake wps content")
            with self.assertRaises(UnsupportedFormatError):
                DocxFormatParser().parse(wps_path)

    def test_missing_file_raises(self):
        with self.assertRaises(ValueError):
            DocxFormatParser().parse("/nonexistent/path/to/docx.docx")

    def test_invalid_zip_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = os.path.join(tmp, "bad.docx")
            with open(bad_path, "wb") as f:
                f.write(b"not a zip file")
            with self.assertRaises(ValueError):
                DocxFormatParser().parse(bad_path)


if __name__ == "__main__":
    unittest.main()
