"""样例文档格式解析：.docx（OOXML）→ 结构化格式规则。

不依赖 python-docx 包（CI 无网），仅用标准库 ``zipfile`` +
``xml.etree.ElementTree`` 直接解析 OOXML：
  - ``word/styles.xml``: 样式表（Heading1~6、Normal/正文、Caption/题注）
  - ``word/document.xml``: 文档段落，含直接格式（覆盖 style 默认值）

单位换算：
  - OOXML 字号 ``w:sz`` / ``w:szCs`` 单位为 half-points → pt = val / 2
  - OOXML 间距 ``w:spacing w:before`` / ``w:after`` 单位为 twips（1/20 pt）
  - ``w:spacing w:line`` 取决于 ``w:rule``：
      * ``"auto"``: line = line / 240 = 倍数（240 = 单倍）
      * ``"exact"`` / ``"atLeast"``: line / 20 = 磅值
  - 首行缩进 ``w:ind w:firstLine`` / ``w:firstLineChars``:
      * ``firstLine``: twips → pt = val / 20
      * ``firstLineChars``: 字符数（百分比/100），val=200 表示 2 字符

.wps 文件：WPS 自有格式，离线难以解析；先实现 .docx，.wps 路径抛
:class:`UnsupportedFormatError`，由调用方负责转换为 .docx 后再喂入。
"""
from __future__ import annotations

import logging
import os
import zipfile
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

from .schema import (
    BodyRule,
    CaptionRule,
    FontRule,
    FormatTemplate,
    HeadingRule,
    PageRule,
    ParagraphRule,
    UnsupportedFormatError,
    _new_id,
)

logger = logging.getLogger(__name__)

# OOXML 命名空间
NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
}
W = NS["w"]

# twips → pt 换算系数
_TWIPS_PER_PT = 20.0
_HALF_POINT_PER_PT = 2.0
# multiple 行距下，240 = 单倍行距
_MULTIPLE_BASE = 240.0


# 已知样式 styleId → (level, kind) 映射；kind ∈ {"heading", "body", "caption"}
_HEADING_STYLE_IDS = {
    "Heading1": 1,
    "Heading2": 2,
    "Heading3": 3,
    "Heading4": 4,
    "Heading5": 5,
    "Heading6": 6,
    # 中文样式名常见的等价 ID
    "1": 1,
    "2": 2,
    "3": 3,
}
_BODY_STYLE_IDS = {"Normal", "DefaultParagraphFont", "BodyText"}
_CAPTION_STYLE_IDS = {"Caption", "caption", "FigureCaption", "TableCaption"}


# ---------------------------------------------------------------------------
# 工具：ET 局部命名空间查找
# ---------------------------------------------------------------------------
def _qn(tag: str) -> str:
    """``"w:sz"`` → 完整命名空间 URI 形式。"""
    prefix, _, local = tag.partition(":")
    if prefix in NS:
        return f"{{{NS[prefix]}}}{local}"
    return tag


def _find(elem: Optional[ET.Element], tag: str) -> Optional[ET.Element]:
    if elem is None:
        return None
    return elem.find(_qn(tag))


def _findall(elem: Optional[ET.Element], tag: str) -> List[ET.Element]:
    if elem is None:
        return []
    return list(elem.findall(_qn(tag)))


def _get_attr(elem: Optional[ET.Element], attr: str) -> Optional[str]:
    if elem is None:
        return None
    return elem.get(_qn(attr))


def _to_float(v: Optional[str]) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# 单位换算
# ---------------------------------------------------------------------------
def _half_points_to_pt(v: Optional[str]) -> Optional[float]:
    n = _to_float(v)
    if n is None:
        return None
    return n / _HALF_POINT_PER_PT


def _twips_to_pt(v: Optional[str]) -> Optional[float]:
    n = _to_float(v)
    if n is None:
        return None
    return n / _TWIPS_PER_PT


def _line_spacing(
    line_attr: Optional[str], rule_attr: Optional[str]
) -> tuple[Optional[float], Optional[str]]:
    """根据 w:spacing 的 line / rule 推断 (line_spacing, line_spacing_rule)。

    返回的 ``line_spacing_rule`` 取值：
      - ``"multiple"``: 倍数
      - ``"exact"``: 固定磅值
      - ``"atLeast"``: 最小磅值
    """
    n = _to_float(line_attr)
    if n is None:
        return None, None
    rule = (rule_attr or "").lower()
    if rule in ("exact", "atleast"):
        return n / _TWIPS_PER_PT, "exact" if rule == "exact" else "atLeast"
    # "auto" 或缺省 → 视为倍数
    return n / _MULTIPLE_BASE, "multiple"


# ---------------------------------------------------------------------------
# rPr / pPr 解析
# ---------------------------------------------------------------------------
def parse_rpr(rpr: Optional[ET.Element]) -> Dict[str, Any]:
    """解析 ``<w:rPr>`` 为 FontRule 兼容 dict。"""
    out: Dict[str, Any] = {
        "font_name": None,
        "size_pt": None,
        "bold": None,
        "italic": None,
        "color": None,
    }
    if rpr is None:
        return out

    rfonts = _find(rpr, "w:rFonts")
    if rfonts is not None:
        # 优先 eastAsia（中文字体），其次 ascii
        for attr in ("eastAsia", "ascii", "hAnsi"):
            v = rfonts.get(_qn(f"w:{attr}"))
            if v:
                out["font_name"] = v
                break

    sz = _find(rpr, "w:sz")
    if sz is not None:
        out["size_pt"] = _half_points_to_pt(sz.get(_qn("w:val")))

    b = _find(rpr, "w:b")
    if b is not None:
        val = b.get(_qn("w:val"))
        out["bold"] = False if val and val.lower() == "false" else True

    i = _find(rpr, "w:i")
    if i is not None:
        val = i.get(_qn("w:val"))
        out["italic"] = False if val and val.lower() == "false" else True

    color = _find(rpr, "w:color")
    if color is not None:
        c = color.get(_qn("w:val"))
        if c and c.lower() not in ("auto",):
            out["color"] = c

    return out


def parse_ppr(ppr: Optional[ET.Element]) -> Dict[str, Any]:
    """解析 ``<w:pPr>`` 为 ParagraphRule 兼容 dict。"""
    out: Dict[str, Any] = {
        "line_spacing": None,
        "line_spacing_rule": None,
        "first_line_indent_chars": None,
        "first_line_indent_pt": None,
        "alignment": None,
        "space_before_pt": None,
        "space_after_pt": None,
    }
    if ppr is None:
        return out

    spacing = _find(ppr, "w:spacing")
    if spacing is not None:
        line_attr = spacing.get(_qn("w:line"))
        rule_attr = spacing.get(_qn("w:lineRule"))
        ls, lsr = _line_spacing(line_attr, rule_attr)
        out["line_spacing"] = ls
        out["line_spacing_rule"] = lsr
        out["space_before_pt"] = _twips_to_pt(spacing.get(_qn("w:before")))
        out["space_after_pt"] = _twips_to_pt(spacing.get(_qn("w:after")))

    ind = _find(ppr, "w:ind")
    if ind is not None:
        # firstLineChars：单位为字符 * 100（200 = 2 字符）
        flc = _to_float(ind.get(_qn("w:firstLineChars")))
        if flc is not None:
            out["first_line_indent_chars"] = flc / 100.0
        fl = _twips_to_pt(ind.get(_qn("w:firstLine")))
        out["first_line_indent_pt"] = fl

    jc = _find(ppr, "w:jc")
    if jc is not None:
        v = (jc.get(_qn("w:val")) or "").lower()
        align_map = {
            "left": 0,
            "center": 1,
            "right": 2,
            "both": 3,
            "distribute": 3,
            "justify": 3,
        }
        if v in align_map:
            out["alignment"] = align_map[v]

    return out


# ---------------------------------------------------------------------------
# styles.xml / document.xml 解析（纯函数，便于测试）
# ---------------------------------------------------------------------------
def _classify_style(style_id: str, name: Optional[str]) -> Optional[tuple[str, Any]]:
    """根据 styleId / name 判断样式类别。

    返回 ``(kind, payload)``:
      - ``("heading", level)``: 标题层级
      - ``("body", None)``: 正文
      - ``("caption", None)``: 题注
      - ``None``: 其他不感兴趣
    """
    sid = (style_id or "").strip()
    sname = (name or "").strip()

    # Heading by id
    if sid in _HEADING_STYLE_IDS:
        return ("heading", _HEADING_STYLE_IDS[sid])
    # Heading by name（如"标题 1" / "heading 1"）
    lower = sname.lower()
    for k, v in _HEADING_STYLE_IDS.items():
        if lower == f"heading {v}" or sname == f"标题 {v}" or sname == f"标题{v}":
            return ("heading", v)

    if sid in _BODY_STYLE_IDS or sname in ("正文", "Normal"):
        return ("body", None)

    if sid in _CAPTION_STYLE_IDS or "题注" in sname or "caption" in lower:
        return ("caption", None)

    return None


def parse_styles_xml(xml_bytes: bytes) -> Dict[str, Dict[str, Any]]:
    """解析 ``word/styles.xml``，返回 ``{styleId: dict}``。

    每个 dict 形如::

        {
            "style_id": "Heading1",
            "name": "heading 1",
            "type": "paragraph",
            "based_on": "Normal",         # 可选
            "kind": "heading",            # heading / body / caption / None
            "level": 1,                   # 仅 heading 有
            "font": {...},                # FontRule 兼容 dict
            "paragraph": {...},           # ParagraphRule 兼容 dict
        }
    """
    root = ET.fromstring(xml_bytes)
    out: Dict[str, Dict[str, Any]] = {}
    for style_el in _findall(root, "w:style"):
        stype = _get_attr(style_el, "w:type") or ""
        if stype != "paragraph":
            continue
        sid = _get_attr(style_el, "w:styleId") or ""
        if not sid:
            continue
        name_el = _find(style_el, "w:name")
        name_val = _get_attr(name_el, "w:val") if name_el is not None else None
        based_on_el = _find(style_el, "w:basedOn")
        based_on = (
            _get_attr(based_on_el, "w:val") if based_on_el is not None else None
        )

        kind_payload = _classify_style(sid, name_val)
        kind = kind_payload[0] if kind_payload else None
        level = kind_payload[1] if kind_payload and kind_payload[0] == "heading" else None

        rpr = _find(style_el, "w:rPr")
        ppr = _find(style_el, "w:pPr")
        out[sid] = {
            "style_id": sid,
            "name": name_val,
            "type": stype,
            "based_on": based_on,
            "kind": kind,
            "level": level,
            "font": parse_rpr(rpr),
            "paragraph": parse_ppr(ppr),
        }
    return out


def parse_document_paragraphs(xml_bytes: bytes) -> List[Dict[str, Any]]:
    """解析 ``word/document.xml``，返回前若干段落的直接格式。

    每个 dict 形如::

        {
            "index": 0,
            "text": "第1章 绪论",
            "style_id": "Heading1",       # 可选
            "font": {...},                # 段落直接 rPr（覆盖 style）
            "paragraph": {...},           # 段落直接 pPr
        }
    """
    root = ET.fromstring(xml_bytes)
    body = _find(root, "w:body")
    if body is None:
        return []
    out: List[Dict[str, Any]] = []
    idx = 0
    for p in _findall(body, "w:p"):
        text_parts: List[str] = []
        for t in _findall(p, "w:r"):
            for tt in _findall(t, "w:t"):
                if tt.text:
                    text_parts.append(tt.text)
        text = "".join(text_parts)

        ppr = _find(p, "w:pPr")
        style_id: Optional[str] = None
        direct_ppr: Dict[str, Any] = {}
        if ppr is not None:
            pstyle = _find(ppr, "w:pStyle")
            if pstyle is not None:
                style_id = _get_attr(pstyle, "w:val")
            direct_ppr = parse_ppr(ppr)

        # 段落直接 rPr：取第一个 run 的 rPr 作为代表
        direct_rpr: Dict[str, Any] = {}
        first_run = _find(p, "w:r")
        if first_run is not None:
            direct_rpr = parse_rpr(_find(first_run, "w:rPr"))

        out.append(
            {
                "index": idx,
                "text": text,
                "style_id": style_id,
                "font": direct_rpr,
                "paragraph": direct_ppr,
            }
        )
        idx += 1
    return out


# ---------------------------------------------------------------------------
# 合并 style 默认值 + 段落直接格式
# ---------------------------------------------------------------------------
def _merge_font(style_font: Dict[str, Any], direct_font: Dict[str, Any]) -> FontRule:
    """段落直接格式覆盖 style 默认值（仅覆盖非 None）。"""
    merged = dict(style_font)
    for k, v in direct_font.items():
        if v is not None:
            merged[k] = v
    return FontRule.from_dict(merged)


def _merge_paragraph(
    style_para: Dict[str, Any], direct_para: Dict[str, Any]
) -> ParagraphRule:
    merged = dict(style_para)
    for k, v in direct_para.items():
        if v is not None:
            merged[k] = v
    return ParagraphRule.from_dict(merged)


def _resolve_style_chain(
    style_id: Optional[str], styles: Dict[str, Dict[str, Any]]
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """解析 style 的 basedOn 链，返回累积 (font, paragraph) dict。"""
    font: Dict[str, Any] = {}
    para: Dict[str, Any] = {}
    seen = set()
    sid = style_id
    while sid and sid in styles and sid not in seen:
        seen.add(sid)
        s = styles[sid]
        for k, v in s.get("font", {}).items():
            if v is not None and font.get(k) is None:
                font[k] = v
        for k, v in s.get("paragraph", {}).items():
            if v is not None and para.get(k) is None:
                para[k] = v
        sid = s.get("based_on")
    return font, para


# ---------------------------------------------------------------------------
# DocxFormatParser
# ---------------------------------------------------------------------------
class DocxFormatParser:
    """解析 .docx 样例文档，提取格式规则为 :class:`FormatTemplate`。"""

    def parse(self, docx_path: str, name: Optional[str] = None) -> FormatTemplate:
        """解析 .docx，返回 :class:`FormatTemplate`（``source_type="docx"``）。

        - .wps 文件抛 :class:`UnsupportedFormatError`
        - 文件不存在 / 不是合法 zip 抛 :class:`ValueError`
        """
        if not docx_path or not os.path.exists(docx_path):
            raise ValueError(f"docx not found: {docx_path}")
        lower = docx_path.lower()
        if lower.endswith(".wps"):
            raise UnsupportedFormatError(
                ".wps 是 WPS 自有格式，离线难以解析；请先用 WPS 另存为 .docx 后再喂入"
            )
        if not lower.endswith(".docx"):
            # 容忍：尝试按 zip 解析，但记录警告
            logger.warning("文件扩展名非 .docx，仍尝试按 OOXML 解析: %s", docx_path)

        try:
            with zipfile.ZipFile(docx_path, "r") as zf:
                styles_xml = self._read(zf, "word/styles.xml")
                document_xml = self._read(zf, "word/document.xml")
        except zipfile.BadZipFile as e:
            raise ValueError(f"not a valid docx (zip): {e}") from e

        styles = parse_styles_xml(styles_xml) if styles_xml else {}
        paragraphs = parse_document_paragraphs(document_xml) if document_xml else []

        return self._build_template(
            styles=styles,
            paragraphs=paragraphs,
            docx_path=docx_path,
            name=name,
        )

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _read(zf: zipfile.ZipFile, name: str) -> bytes:
        try:
            return zf.read(name)
        except KeyError:
            return b""

    def _build_template(
        self,
        styles: Dict[str, Dict[str, Any]],
        paragraphs: List[Dict[str, Any]],
        docx_path: str,
        name: Optional[str],
    ) -> FormatTemplate:
        # 收集 styles 分类
        heading_styles: Dict[int, Dict[str, Any]] = {}
        body_style: Optional[Dict[str, Any]] = None
        caption_style: Optional[Dict[str, Any]] = None
        for sid, s in styles.items():
            kind = s.get("kind")
            if kind == "heading":
                lvl = s.get("level")
                if lvl and lvl not in heading_styles:
                    heading_styles[lvl] = s
            elif kind == "body" and body_style is None:
                body_style = s
            elif kind == "caption" and caption_style is None:
                caption_style = s

        # 用 document.xml 前若干段落的直接格式覆盖 style 默认值
        # 同时补全 styles 中未识别的 heading（按 style_id 反查）
        para_overrides: Dict[Optional[str], List[Dict[str, Any]]] = {}
        for p in paragraphs:
            sid = p.get("style_id")
            para_overrides.setdefault(sid, []).append(p)

        def build_font_para(
            style: Optional[Dict[str, Any]],
            overrides: List[Dict[str, Any]],
        ) -> tuple[FontRule, ParagraphRule, Optional[str]]:
            style_id = style.get("style_id") if style else None
            base_font, base_para = _resolve_style_chain(style_id, styles)
            if not overrides:
                return (
                    FontRule.from_dict(base_font),
                    ParagraphRule.from_dict(base_para),
                    style_id,
                )
            # 取第一个有非空直接格式的 override 作为代表
            direct = overrides[0]
            return (
                _merge_font(base_font, direct.get("font", {})),
                _merge_paragraph(base_para, direct.get("paragraph", {})),
                style_id,
            )

        # headings：至少补到 1~3；缺失层级用 body 兜底（不让模板缺腿）
        headings: List[HeadingRule] = []
        max_level = max(list(heading_styles.keys()) + [0])
        for lvl in range(1, max(3, max_level) + 1):
            style = heading_styles.get(lvl)
            overrides = para_overrides.get(style.get("style_id") if style else None, [])
            font_rule, para_rule, sid = build_font_para(style, overrides)
            # 文本模式：根据 level 给出常见中文论文正则
            text_pattern = _default_text_pattern(lvl)
            headings.append(
                HeadingRule(
                    level=lvl,
                    text_pattern=text_pattern,
                    font=font_rule,
                    paragraph=para_rule,
                    style_name=sid,
                )
            )

        # body
        body_overrides = []
        if body_style:
            body_overrides = para_overrides.get(body_style.get("style_id"), [])
        else:
            # 取没有 style_id 的前若干段落作为正文样本
            body_overrides = para_overrides.get(None, [])
        body_font, body_para, body_sid = build_font_para(body_style, body_overrides)
        body = BodyRule(font=body_font, paragraph=body_para, style_name=body_sid)

        # caption
        cap_overrides = []
        if caption_style:
            cap_overrides = para_overrides.get(caption_style.get("style_id"), [])
        cap_font, cap_para, cap_sid = build_font_para(caption_style, cap_overrides)
        caption = CaptionRule(
            font=cap_font,
            paragraph=cap_para,
            label_pattern="图 {chapter}-{seq}",
        )

        # page：OOXML 页面设置在 sectPr 中，本实现先给默认 A4，可后续扩展
        page = PageRule(page_size="A4")

        tpl_name = name or os.path.splitext(os.path.basename(docx_path))[0]
        metadata: Dict[str, Any] = {"source_docx": docx_path}
        return FormatTemplate(
            id=_new_id("tpl"),
            name=tpl_name,
            source_type="docx",
            headings=headings,
            body=body,
            caption=caption,
            page=page,
            metadata=metadata,
        )


def _default_text_pattern(level: int) -> str:
    """根据标题层级给出常见中文论文文本正则。"""
    if level == 1:
        return r"第\d+章"
    if level == 2:
        return r"\d+\.\d+"
    if level == 3:
        return r"\d+\.\d+\.\d+"
    return r"\d+(?:\.\d+){" + str(level - 1) + r"}"
