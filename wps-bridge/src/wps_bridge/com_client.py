"""WPS COM 客户端：封装 KWPS.Application 文档操作 API。

Windows 平台 WPS 通过 COM 暴露 ``KWPS.Application``（与 MS Word 的
``Word.Application`` 类似）。本模块在非 Windows 平台上保持可导入，
但运行时调用会抛 :class:`PlatformNotSupportedError`。

所有 COM 调用均经 try/except 包装，捕获后记录日志并抛
:class:`WpsOperationError`，避免 COM 内部异常泄露到上层。
"""

from __future__ import annotations

import logging
import sys
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from .exceptions import PlatformNotSupportedError, WpsOperationError

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Windows-only 依赖：非 Windows 平台占位为 None，避免导入失败
# ---------------------------------------------------------------------------
if sys.platform == "win32":  # pragma: no cover - 仅 Windows 环境
    try:
        import win32com.client as _win32com_client  # type: ignore
    except ImportError:  # pragma: no cover - 未安装 pywin32
        _win32com_client = None  # type: ignore
        logger.warning("pywin32 未安装，COM 调用将不可用")
else:
    _win32com_client = None  # type: ignore


# WPS ProgID
WPS_PROG_ID = "KWPS.Application"

# WdParagraphAlignment 枚举值
WD_ALIGN_LEFT = 0
WD_ALIGN_CENTER = 1
WD_ALIGN_RIGHT = 2
WD_ALIGN_JUSTIFY = 3

# WdLineSpacing 枚举值
WD_LINE_SPACE_SINGLE = 0
WD_LINE_SPACE_1PT5 = 1
WD_LINE_SPACE_DOUBLE = 2
WD_LINE_SPACE_AT_LEAST = 3
WD_LINE_SPACE_EXACTLY = 4
WD_LINE_SPACE_MULTIPLE = 5

# WdWrapType 枚举（图片环绕）
WD_WRAP_INLINE = 7
WD_WRAP_TOP_BOTTOM = 1
WD_WRAP_SQUARE = 0
WD_WRAP_TIGHT = 2
WD_WRAP_BEHIND = 3
WD_WRAP_FRONT = 4


# 环绕方式字符串 -> WdWrapType
_WRAP_MAP: Dict[str, int] = {
    "inline": WD_WRAP_INLINE,
    "top_and_bottom": WD_WRAP_TOP_BOTTOM,
    "square": WD_WRAP_SQUARE,
    "tight": WD_WRAP_TIGHT,
    "behind": WD_WRAP_BEHIND,
    "front": WD_WRAP_FRONT,
}


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass
class DocHandle:
    """打开文档的句柄。

    ``doc`` 为 COM Document 对象（Windows 运行时）；非 Windows 或测试环境下
    可能为 None，仅作占位。
    """

    doc_id: str
    doc: Any = None
    path: Optional[str] = None


@dataclass
class ParagraphHandle:
    """段落句柄。"""

    paragraph_id: str
    doc_id: str
    paragraph: Any = None
    index: Optional[int] = None
    text: Optional[str] = None


class WpsComClient:
    """WPS COM 文档操作客户端。

    内部维护已打开文档与已定位段落的注册表（``doc_id -> DocHandle``、
    ``paragraph_id -> ParagraphHandle``），便于 RPC 层通过字符串 ID 引用。
    """

    def __init__(self) -> None:
        self._app: Any = None
        self._documents: Dict[str, DocHandle] = {}
        self._paragraphs: Dict[str, ParagraphHandle] = {}

    # ------------------------------------------------------------------ 内部
    def _ensure_win32(self) -> None:
        if sys.platform != "win32" or _win32com_client is None:
            raise PlatformNotSupportedError(
                "WPS COM 仅在 Windows + pywin32 环境下可用"
            )

    def _wrap(self, action: str, fn: Callable[[], Any]) -> Any:
        """统一 try/except 包装：捕获后记录日志并抛 WpsOperationError。"""
        try:
            return fn()
        except (PlatformNotSupportedError, WpsOperationError):
            raise
        except Exception as exc:
            logger.exception("WPS COM 操作失败: %s", action)
            raise WpsOperationError(f"{action} 失败: {exc}") from exc

    def _resolve_doc(self, doc_id: Optional[str]) -> Optional[DocHandle]:
        """按 doc_id 解析文档句柄；doc_id 为空时退化到第一个打开的文档。"""
        if doc_id:
            return self._documents.get(doc_id)
        for h in self._documents.values():
            return h
        return None

    def _resolve_paragraph(self, paragraph_id: str) -> ParagraphHandle:
        """按 paragraph_id 解析段落句柄；不存在抛 WpsOperationError。"""
        h = self._paragraphs.get(paragraph_id)
        if h is None:
            raise WpsOperationError(f"找不到段落句柄: {paragraph_id}")
        return h

    def get_document(self, doc_id: str) -> Optional[DocHandle]:
        """公开访问器：按 doc_id 取已打开的文档句柄。"""
        return self._documents.get(doc_id)

    # ------------------------------------------------------------------ 生命周期
    def start_application(self) -> None:
        """启动 WPS Application（通过 win32com.client.Dispatch("KWPS.Application")）。"""
        self._ensure_win32()

        def _do() -> None:
            self._app = _win32com_client.Dispatch(WPS_PROG_ID)  # type: ignore[union-attr]
            try:
                self._app.Visible = False
                self._app.DisplayAlerts = False
            except Exception:
                # 部分属性在 WPS 中可能命名不同，忽略
                pass

        self._wrap("start_application", _do)

    def quit_application(self) -> None:
        """退出 WPS Application。"""
        if self._app is None:
            return

        def _do() -> None:
            try:
                self._app.Quit()
            finally:
                self._app = None
                self._documents.clear()
                self._paragraphs.clear()

        self._wrap("quit_application", _do)

    # ------------------------------------------------------------------ 文档
    def open_document(self, path: str) -> DocHandle:
        """打开文档，返回 :class:`DocHandle`。"""
        self._ensure_win32()
        if self._app is None:
            self.start_application()

        def _do() -> DocHandle:
            doc = self._app.Documents.Open(path)
            handle = DocHandle(doc_id=_new_id("doc"), doc=doc, path=path)
            self._documents[handle.doc_id] = handle
            return handle

        return self._wrap("open_document", _do)

    def add_document(self) -> DocHandle:
        """新建文档（用于骨架生成）。"""
        self._ensure_win32()
        if self._app is None:
            self.start_application()

        def _do() -> DocHandle:
            doc = self._app.Documents.Add()
            handle = DocHandle(doc_id=_new_id("doc"), doc=doc)
            self._documents[handle.doc_id] = handle
            return handle

        return self._wrap("add_document", _do)

    def close_document(self, save: bool = True) -> None:
        """关闭当前活动文档。"""
        self._ensure_win32()

        def _do() -> None:
            doc = self._app.ActiveDocument
            doc.Close(SaveChanges=save)

        self._wrap("close_document", _do)

    def close_doc(self, doc_id: str, save: bool = True) -> None:
        """按 doc_id 关闭文档。"""
        handle = self._documents.pop(doc_id, None)
        if handle is None or handle.doc is None:
            return

        def _do() -> None:
            handle.doc.Close(SaveChanges=save)  # type: ignore[union-attr]

        self._wrap("close_doc", _do)

    def save_document(
        self, doc_id: Optional[str] = None, path: Optional[str] = None
    ) -> None:
        """保存文档；``path`` 非空时另存为。"""
        handle = self._resolve_doc(doc_id)
        if handle is None or handle.doc is None:
            raise WpsOperationError("save_document: 找不到文档句柄")

        def _do() -> None:
            if path:
                handle.doc.SaveAs(path)  # type: ignore[union-attr]
                handle.path = path
            else:
                handle.doc.Save()  # type: ignore[union-attr]

        self._wrap("save_document", _do)

    # ------------------------------------------------------------------ 段落定位
    def find_paragraph_by_heading(
        self, text: str, doc_id: Optional[str] = None
    ) -> ParagraphHandle:
        """按标题文本定位段落。

        遍历 Paragraphs，匹配 Range.Text 或 Style.NameLocal 含目标文本。
        未匹配抛 :class:`WpsOperationError`。
        """
        handle = self._resolve_doc(doc_id)
        if handle is None or handle.doc is None:
            raise WpsOperationError(
                "find_paragraph_by_heading: 找不到文档句柄"
            )
        target = (text or "").strip()

        def _do() -> ParagraphHandle:
            paragraphs = handle.doc.Paragraphs  # type: ignore[union-attr]
            count = paragraphs.Count
            for i in range(1, count + 1):
                p = paragraphs.Item(i)
                range_text = ""
                style_name = ""
                try:
                    range_text = p.Range.Text or ""
                except Exception:
                    pass
                try:
                    style_name = p.Style.NameLocal or ""
                except Exception:
                    pass
                if target and (target in range_text or target in style_name):
                    ph = ParagraphHandle(
                        paragraph_id=_new_id("para"),
                        doc_id=handle.doc_id,
                        paragraph=p,
                        index=i,
                        text=range_text,
                    )
                    self._paragraphs[ph.paragraph_id] = ph
                    return ph
            raise WpsOperationError(f"未找到匹配段落: {text}")

        return self._wrap("find_paragraph_by_heading", _do)

    # ------------------------------------------------------------------ 内容插入
    def insert_text_after(self, paragraph: ParagraphHandle, text: str) -> None:
        """段落后插入文本（新段落）。"""
        if paragraph is None or paragraph.paragraph is None:
            raise WpsOperationError("insert_text_after: 段落句柄无效")

        def _do() -> None:
            rng = paragraph.paragraph.Range  # type: ignore[union-attr]
            end = rng.End
            doc = rng.Document
            insert_range = doc.Range(end, end)
            insert_range.InsertAfter("\r" + text)

        self._wrap("insert_text_after", _do)

    def insert_image_after(
        self,
        paragraph: ParagraphHandle,
        image_path: str,
        wrap: str = "square",
    ) -> None:
        """段落后插入图片，设置环绕方式。

        ``wrap`` 取值：inline / square / tight / top_and_bottom / behind / front。
        """
        if paragraph is None or paragraph.paragraph is None:
            raise WpsOperationError("insert_image_after: 段落句柄无效")
        wrap_value = _WRAP_MAP.get((wrap or "square").lower(), WD_WRAP_SQUARE)

        def _do() -> None:
            rng = paragraph.paragraph.Range  # type: ignore[union-attr]
            end = rng.End
            doc = rng.Document
            insert_range = doc.Range(end, end)
            # InlineShape -> Shape 转换以设置环绕方式
            inline_shape = doc.InlineShapes.AddPicture(
                FileName=image_path,
                Range=insert_range,
            )
            try:
                shape = inline_shape.ConvertToShape()
                shape.WrapFormat.Type = wrap_value
            except Exception:
                # 退化：保留为 inline 形式
                logger.warning("设置图片环绕方式失败，保留为 inline")

        self._wrap("insert_image_after", _do)

    def insert_caption(self, paragraph: ParagraphHandle, caption: str) -> None:
        """插入题注：一段居中、五号宋体的图题文字。"""
        if paragraph is None or paragraph.paragraph is None:
            raise WpsOperationError("insert_caption: 段落句柄无效")

        def _do() -> None:
            rng = paragraph.paragraph.Range  # type: ignore[union-attr]
            end = rng.End
            doc = rng.Document
            insert_range = doc.Range(end, end)
            insert_range.InsertAfter("\r" + caption)
            # 对新插入的段落套用题注样式：居中、五号宋体
            try:
                new_para = doc.Paragraphs.Item(doc.Paragraphs.Count)
                new_para.Range.Font.Name = "宋体"
                try:
                    new_para.Range.Font.NameFarEast = "宋体"
                except Exception:
                    pass
                new_para.Range.Font.Size = 10.5  # 五号
                new_para.Range.Font.Bold = False
                new_para.Range.Font.Italic = False
                new_para.Alignment = WD_ALIGN_CENTER
            except Exception:
                logger.warning("题注样式应用失败")

        self._wrap("insert_caption", _do)

    # ------------------------------------------------------------------ 格式应用
    def apply_font(
        self,
        paragraph: ParagraphHandle,
        font_name: Optional[str] = None,
        size_pt: Optional[float] = None,
        bold: Optional[bool] = None,
        italic: Optional[bool] = None,
    ) -> None:
        """应用字体：font_name / size_pt / bold / italic（None 表示不修改）。"""
        if paragraph is None or paragraph.paragraph is None:
            raise WpsOperationError("apply_font: 段落句柄无效")

        def _do() -> None:
            font = paragraph.paragraph.Range.Font  # type: ignore[union-attr]
            if font_name is not None:
                font.Name = font_name
                try:
                    font.NameFarEast = font_name
                except Exception:
                    pass
            if size_pt is not None:
                font.Size = size_pt
            if bold is not None:
                font.Bold = -1 if bold else 0
            if italic is not None:
                font.Italic = -1 if italic else 0

        self._wrap("apply_font", _do)

    def apply_paragraph_format(
        self,
        paragraph: ParagraphHandle,
        line_spacing: Optional[float] = None,
        first_line_indent: Optional[float] = None,
        alignment: Optional[int] = None,
    ) -> None:
        """应用段落格式：行距 / 首行缩进 / 对齐。

        - ``line_spacing``: 启发式判断，< 5 视为倍数（1.5/2.0），否则视为磅值。
        - ``first_line_indent``: 首行缩进磅值。
        - ``alignment``: 0=左 / 1=居中 / 2=右 / 3=两端对齐。
        """
        if paragraph is None or paragraph.paragraph is None:
            raise WpsOperationError("apply_paragraph_format: 段落句柄无效")

        def _do() -> None:
            fmt = paragraph.paragraph.Format  # type: ignore[union-attr]
            if line_spacing is not None:
                if line_spacing < 5:
                    fmt.LineSpacingRule = WD_LINE_SPACE_MULTIPLE
                    fmt.LineSpacing = line_spacing * 12
                else:
                    fmt.LineSpacingRule = WD_LINE_SPACE_EXACTLY
                    fmt.LineSpacing = line_spacing
            if first_line_indent is not None:
                fmt.FirstLineIndent = first_line_indent
            if alignment is not None:
                paragraph.paragraph.Alignment = alignment  # type: ignore[union-attr]

        self._wrap("apply_paragraph_format", _do)

    def apply_style(self, paragraph: ParagraphHandle, style_name: str) -> None:
        """对段落套用命名样式（如 'Heading 1'）。"""
        if paragraph is None or paragraph.paragraph is None:
            raise WpsOperationError("apply_style: 段落句柄无效")

        def _do() -> None:
            paragraph.paragraph.Style = style_name  # type: ignore[union-attr]

        self._wrap("apply_style", _do)

    # ------------------------------------------------------------------ 读取
    def get_selection_text(self) -> str:
        """获取当前选区文本。"""
        self._ensure_win32()

        def _do() -> str:
            return self._app.Selection.Text or ""

        return self._wrap("get_selection_text", _do)

    def get_selection_paragraph(
        self, doc_id: Optional[str] = None
    ) -> ParagraphHandle:
        """获取当前选区所在段落，返回 :class:`ParagraphHandle`。

        实现策略（按优先级）：
        1. 用 ``Selection.Range.Start`` 在活动文档的 Paragraphs 中定位
           首个 ``Range.Start <= sel.Start <= Range.End`` 的段落。
        2. 退化到选区文本：若选区有非空文本，调用
           :meth:`find_paragraph_by_heading` 反查（按子串匹配）。
        3. 都失败抛 :class:`WpsOperationError`。

        ``doc_id`` 可选：若提供且匹配活动文档，则记录到该 doc_id；
        否则按"当前活动文档"找到的第一个打开文档登记。
        """
        self._ensure_win32()

        def _do() -> ParagraphHandle:
            sel = self._app.Selection
            sel_range = None
            try:
                sel_range = sel.Range
            except Exception as exc:  # pragma: no cover - 依赖运行时
                logger.warning("取 Selection.Range 失败: %s", exc)

            # 优先路径：用 sel.Start 在活动文档段落中定位
            if sel_range is not None:
                try:
                    doc = sel_range.Document
                    start = sel_range.Start
                    paragraphs = doc.Paragraphs
                    count = paragraphs.Count
                    # 找到 doc_id（与活动文档匹配的打开句柄；无则用首个）
                    handle = None
                    for h in self._documents.values():
                        if h.doc is doc:
                            handle = h
                            break
                    if handle is None and doc_id:
                        handle = self._documents.get(doc_id)
                    if handle is None:
                        # 退化：取第一个打开的文档
                        for h in self._documents.values():
                            handle = h
                            break
                    target_doc_id = handle.doc_id if handle else ""
                    for i in range(1, count + 1):
                        p = paragraphs.Item(i)
                        try:
                            rng = p.Range
                            rs = rng.Start
                            re_ = rng.End
                        except Exception:
                            continue
                        if rs <= start <= re_:
                            text = ""
                            try:
                                text = rng.Text or ""
                            except Exception:
                                pass
                            ph = ParagraphHandle(
                                paragraph_id=_new_id("para"),
                                doc_id=target_doc_id,
                                paragraph=p,
                                index=i,
                                text=text,
                            )
                            self._paragraphs[ph.paragraph_id] = ph
                            return ph
                except Exception as exc:
                    logger.warning(
                        "通过 Selection.Range 定位段落失败，退化到文本反查: %s",
                        exc,
                    )

            # 退化路径：选区文本反查
            text = ""
            try:
                text = (sel.Text or "").strip()
            except Exception:
                text = ""
            if text:
                return self.find_paragraph_by_heading(text, doc_id=doc_id)

            raise WpsOperationError(
                "无法定位选区所在段落：选区为空且 Range 定位失败"
            )

        return self._wrap("get_selection_paragraph", _do)

    def get_active_document_styles(self) -> List[Dict[str, Any]]:
        """读取活动文档样式表，返回字典列表。"""
        self._ensure_win32()

        def _do() -> List[Dict[str, Any]]:
            doc = self._app.ActiveDocument
            styles = doc.Styles
            result: List[Dict[str, Any]] = []
            for i in range(1, styles.Count + 1):
                s = styles.Item(i)
                item: Dict[str, Any] = {
                    "name": None,
                    "name_local": None,
                    "type": None,
                    "font_name": None,
                    "font_size": None,
                }
                try:
                    item["name"] = s.Name
                except Exception:
                    pass
                try:
                    item["name_local"] = s.NameLocal
                except Exception:
                    pass
                try:
                    item["type"] = int(s.Type)
                except Exception:
                    pass
                try:
                    item["font_name"] = s.Font.Name
                except Exception:
                    pass
                try:
                    item["font_size"] = float(s.Font.Size)
                except Exception:
                    pass
                result.append(item)
            return result

        return self._wrap("get_active_document_styles", _do)

    # ------------------------------------------------------------------ 辅助
    def append_paragraph(
        self,
        doc_id: str,
        text: str = "",
        style_name: Optional[str] = None,
    ) -> ParagraphHandle:
        """在文档末尾追加段落，返回句柄（骨架生成用）。"""
        handle = self._resolve_doc(doc_id)
        if handle is None or handle.doc is None:
            raise WpsOperationError("append_paragraph: 找不到文档句柄")

        def _do() -> ParagraphHandle:
            doc = handle.doc  # type: ignore[union-attr]
            content = doc.Content
            end = content.End
            # 在文档末尾插入；End-1 避免落到最后一个段落标记之后
            insert_range = doc.Range(end - 1, end - 1)
            insert_range.InsertAfter(text + "\r")
            idx = doc.Paragraphs.Count
            p = doc.Paragraphs.Item(idx)
            if style_name:
                try:
                    p.Style = style_name
                except Exception:
                    logger.warning("套用样式失败: %s", style_name)
            ph = ParagraphHandle(
                paragraph_id=_new_id("para"),
                doc_id=handle.doc_id,
                paragraph=p,
                index=idx,
                text=text,
            )
            self._paragraphs[ph.paragraph_id] = ph
            return ph

        return self._wrap("append_paragraph", _do)
