"""结构化格式规则 schema。

把"图片"或"样例文档"中的格式规则抽象为 dataclass，并提供 JSON 序列化
（:meth:`FormatTemplate.to_dict` / :meth:`FormatTemplate.from_dict`）。
该 schema 是 template-engine 与 wps-bridge / desktop-shell 之间的共享契约，
同时由 ``config/schemas/template.schema.json`` 提供 JSON Schema 用于配置中心校验。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# 基础规则
# ---------------------------------------------------------------------------
@dataclass
class FontRule:
    """字体规则。

    所有字段均为 ``Optional``：``None`` 表示"未指定 / 不修改"，
    便于合并器按字段级覆盖，也便于应用器跳过未指定项。
    """

    font_name: Optional[str] = None
    size_pt: Optional[float] = None
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    color: Optional[str] = None  # hex，如 "FF0000"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "FontRule":
        if not d:
            return cls()
        return cls(
            font_name=d.get("font_name"),
            size_pt=_to_float(d.get("size_pt")),
            bold=_to_bool(d.get("bold")),
            italic=_to_bool(d.get("italic")),
            color=d.get("color"),
        )

    def merge(self, other: "FontRule") -> "FontRule":
        """字段级合并：``other`` 非 None 字段覆盖本对象。"""
        return FontRule(
            font_name=other.font_name if other.font_name is not None else self.font_name,
            size_pt=other.size_pt if other.size_pt is not None else self.size_pt,
            bold=other.bold if other.bold is not None else self.bold,
            italic=other.italic if other.italic is not None else self.italic,
            color=other.color if other.color is not None else self.color,
        )


@dataclass
class ParagraphRule:
    """段落规则。

    - ``line_spacing``：行距。``rule="multiple"`` 时为倍数（如 1.5），
      ``rule="exact"`` / ``"atLeast"`` 时为磅值。
    - ``first_line_indent_chars``：首行缩进字符数（中文论文常用）。
    - ``first_line_indent_pt``：首行缩进磅值（与字符数二选一即可，应用器优先磅值）。
    - ``alignment``：0=左 / 1=居中 / 2=右 / 3=两端对齐（与 WdParagraphAlignment 一致）。
    """

    line_spacing: Optional[float] = None
    line_spacing_rule: Optional[str] = None  # "multiple" / "exact" / "atLeast"
    first_line_indent_chars: Optional[float] = None
    first_line_indent_pt: Optional[float] = None
    alignment: Optional[int] = None
    space_before_pt: Optional[float] = None
    space_after_pt: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "ParagraphRule":
        if not d:
            return cls()
        return cls(
            line_spacing=_to_float(d.get("line_spacing")),
            line_spacing_rule=d.get("line_spacing_rule"),
            first_line_indent_chars=_to_float(d.get("first_line_indent_chars")),
            first_line_indent_pt=_to_float(d.get("first_line_indent_pt")),
            alignment=_to_int(d.get("alignment")),
            space_before_pt=_to_float(d.get("space_before_pt")),
            space_after_pt=_to_float(d.get("space_after_pt")),
        )

    def merge(self, other: "ParagraphRule") -> "ParagraphRule":
        return ParagraphRule(
            line_spacing=other.line_spacing if other.line_spacing is not None else self.line_spacing,
            line_spacing_rule=(
                other.line_spacing_rule
                if other.line_spacing_rule is not None
                else self.line_spacing_rule
            ),
            first_line_indent_chars=(
                other.first_line_indent_chars
                if other.first_line_indent_chars is not None
                else self.first_line_indent_chars
            ),
            first_line_indent_pt=(
                other.first_line_indent_pt
                if other.first_line_indent_pt is not None
                else self.first_line_indent_pt
            ),
            alignment=other.alignment if other.alignment is not None else self.alignment,
            space_before_pt=(
                other.space_before_pt
                if other.space_before_pt is not None
                else self.space_before_pt
            ),
            space_after_pt=(
                other.space_after_pt
                if other.space_after_pt is not None
                else self.space_after_pt
            ),
        )


@dataclass
class HeadingRule:
    """标题层级规则。"""

    level: int
    text_pattern: Optional[str] = None  # 如 "第\\d+章" / "\\d+\\.\\d+"
    font: FontRule = field(default_factory=FontRule)
    paragraph: ParagraphRule = field(default_factory=ParagraphRule)
    style_name: Optional[str] = None  # 对应 OOXML styleId，如 "Heading1"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "level": self.level,
            "text_pattern": self.text_pattern,
            "font": self.font.to_dict(),
            "paragraph": self.paragraph.to_dict(),
            "style_name": self.style_name,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "HeadingRule":
        return cls(
            level=int(d.get("level", 1)),
            text_pattern=d.get("text_pattern"),
            font=FontRule.from_dict(d.get("font")),
            paragraph=ParagraphRule.from_dict(d.get("paragraph")),
            style_name=d.get("style_name"),
        )


@dataclass
class BodyRule:
    """正文规则。"""

    font: FontRule = field(default_factory=FontRule)
    paragraph: ParagraphRule = field(default_factory=ParagraphRule)
    style_name: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "font": self.font.to_dict(),
            "paragraph": self.paragraph.to_dict(),
            "style_name": self.style_name,
        }

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "BodyRule":
        if not d:
            return cls()
        return cls(
            font=FontRule.from_dict(d.get("font")),
            paragraph=ParagraphRule.from_dict(d.get("paragraph")),
            style_name=d.get("style_name"),
        )


@dataclass
class CaptionRule:
    """图/表题注规则。"""

    font: FontRule = field(default_factory=FontRule)
    paragraph: ParagraphRule = field(default_factory=ParagraphRule)
    label_pattern: str = "图 {chapter}-{seq}"  # 如 "图 3-1"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "font": self.font.to_dict(),
            "paragraph": self.paragraph.to_dict(),
            "label_pattern": self.label_pattern,
        }

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "CaptionRule":
        if not d:
            return cls()
        return cls(
            font=FontRule.from_dict(d.get("font")),
            paragraph=ParagraphRule.from_dict(d.get("paragraph")),
            label_pattern=d.get("label_pattern", "图 {chapter}-{seq}"),
        )


@dataclass
class PageRule:
    """页面规则：页边距与纸张大小。"""

    margin_top_cm: Optional[float] = None
    margin_bottom_cm: Optional[float] = None
    margin_left_cm: Optional[float] = None
    margin_right_cm: Optional[float] = None
    page_size: str = "A4"  # "A4" / "Letter"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "PageRule":
        if not d:
            return cls()
        return cls(
            margin_top_cm=_to_float(d.get("margin_top_cm")),
            margin_bottom_cm=_to_float(d.get("margin_bottom_cm")),
            margin_left_cm=_to_float(d.get("margin_left_cm")),
            margin_right_cm=_to_float(d.get("margin_right_cm")),
            page_size=d.get("page_size", "A4"),
        )

    def merge(self, other: "PageRule") -> "PageRule":
        return PageRule(
            margin_top_cm=_pick(other.margin_top_cm, self.margin_top_cm),
            margin_bottom_cm=_pick(other.margin_bottom_cm, self.margin_bottom_cm),
            margin_left_cm=_pick(other.margin_left_cm, self.margin_left_cm),
            margin_right_cm=_pick(other.margin_right_cm, self.margin_right_cm),
            page_size=other.page_size or self.page_size or "A4",
        )


# ---------------------------------------------------------------------------
# 顶层模板
# ---------------------------------------------------------------------------
@dataclass
class FormatTemplate:
    """一份完整的格式模板。

    - ``source_type``: ``"image"`` / ``"docx"`` / ``"merged"``
    - ``headings`` 按 level 升序排列，至少包含 Heading1~3
    - ``metadata`` 自由 dict，常放学校名、专业名等；合并器会写入 ``_merge_log``
    """

    id: str
    name: str
    source_type: str = "merged"
    headings: List[HeadingRule] = field(default_factory=list)
    body: BodyRule = field(default_factory=BodyRule)
    caption: CaptionRule = field(default_factory=CaptionRule)
    page: PageRule = field(default_factory=PageRule)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()

    # ------------------------------------------------------------------ 序列化
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "source_type": self.source_type,
            "headings": [h.to_dict() for h in self.headings],
            "body": self.body.to_dict(),
            "caption": self.caption.to_dict(),
            "page": self.page.to_dict(),
            "metadata": dict(self.metadata),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FormatTemplate":
        return cls(
            id=str(d.get("id") or _new_id()),
            name=str(d.get("name", "unnamed")),
            source_type=str(d.get("source_type", "merged")),
            headings=[HeadingRule.from_dict(h) for h in d.get("headings", [])],
            body=BodyRule.from_dict(d.get("body")),
            caption=CaptionRule.from_dict(d.get("caption")),
            page=PageRule.from_dict(d.get("page")),
            metadata=dict(d.get("metadata", {}) or {}),
            created_at=str(d.get("created_at", "")),
        )

    # ------------------------------------------------------------------ 辅助
    def heading_for_level(self, level: int) -> Optional[HeadingRule]:
        """按 level 取 HeadingRule；未找到返回 None。"""
        for h in self.headings:
            if h.level == level:
                return h
        return None


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class TemplateEngineError(Exception):
    """template-engine 通用错误基类。"""


class RecognizerError(TemplateEngineError):
    """图片识别失败（模型返回不可解析 / 校验失败）。

    ``raw_response`` 保留模型原始返回以便调试。
    """

    def __init__(self, message: str, raw_response: Optional[str] = None) -> None:
        super().__init__(message)
        self.raw_response = raw_response


class UnsupportedFormatError(TemplateEngineError):
    """不支持的样例文档格式（如 .wps）。"""


class TemplateNotFoundError(TemplateEngineError):
    """按 id 找不到模板。"""


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def _new_id(prefix: str = "tpl") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _to_float(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f


def _to_int(v: Any) -> Optional[int]:
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _to_bool(v: Any) -> Optional[bool]:
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "1", "yes", "y"):
            return True
        if s in ("false", "0", "no", "n"):
            return False
    return None


def _pick(a: Any, b: Any) -> Any:
    """优先取 a，a 为 None 时取 b。"""
    return a if a is not None else b
