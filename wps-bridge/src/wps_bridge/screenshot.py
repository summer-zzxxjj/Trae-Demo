"""WPS 窗口截图能力。

优先策略：pywinauto 找到 WPS 窗口句柄 -> win32gui.GetWindowRect 取区域
-> PIL.ImageGrab.grab(bbox) 截图。
退化策略：找不到窗口时抛 :class:`WindowNotFoundError`。

非 Windows 平台保持可导入，运行时调用抛 :class:`PlatformNotSupportedError`。
"""

from __future__ import annotations

import io
import logging
import sys
from typing import Optional, Tuple

from .exceptions import PlatformNotSupportedError, WindowNotFoundError

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Windows-only 依赖：非 Windows 平台占位为 None，避免导入失败
# ---------------------------------------------------------------------------
if sys.platform == "win32":  # pragma: no cover - 仅 Windows 环境
    try:
        import win32gui  # type: ignore
    except ImportError:  # pragma: no cover
        win32gui = None  # type: ignore
        logger.warning("win32gui 不可用，截图能力降级")

    try:
        import pywinauto  # type: ignore  # noqa: F401
        from pywinauto import Desktop  # type: ignore
    except ImportError:  # pragma: no cover
        Desktop = None  # type: ignore
        logger.warning("pywinauto 不可用，将回退到 EnumWindows")

    try:
        from PIL import ImageGrab  # type: ignore
    except ImportError:  # pragma: no cover
        ImageGrab = None  # type: ignore
        logger.warning("Pillow 不可用，截图无法生成")
else:
    win32gui = None  # type: ignore
    Desktop = None  # type: ignore
    ImageGrab = None  # type: ignore


# WPS 窗口标题包含的关键字（按优先级排序）
WPS_WINDOW_KEYWORDS: Tuple[str, ...] = (
    "WPS 文字",
    "WPS 文档",
    "WPS",
    ".docx",
    ".doc",
    ".wps",
)


def _ensure_platform() -> None:
    """运行时平台检查：非 Windows 或缺少依赖时抛 PlatformNotSupportedError。"""
    if sys.platform != "win32":
        raise PlatformNotSupportedError("截图仅在 Windows 平台可用")
    if win32gui is None or ImageGrab is None:
        raise PlatformNotSupportedError("win32gui / Pillow 不可用，截图无法执行")


def _find_wps_window() -> Optional[Tuple[int, str]]:
    """返回 (hwnd, title) 或 None。

    优先用 pywinauto；不可用时回退到 win32gui.EnumWindows。
    """
    # 优先路径：pywinauto
    if Desktop is not None:
        try:
            desktop = Desktop(backend="uia")
            for kw in WPS_WINDOW_KEYWORDS:
                try:
                    wins = desktop.windows(title_re=f".*{kw}.*")
                    if wins:
                        return int(wins[0].handle), str(wins[0].window_text())
                except Exception:
                    continue
        except Exception:
            logger.warning("pywinauto 找窗口失败，回退到 EnumWindows")

    # 回退路径：EnumWindows
    if win32gui is None:
        return None

    found: list[Tuple[int, str]] = []

    def _enum_cb(hwnd, _extra):  # noqa: ANN001
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd) or ""
        except Exception:
            return True
        if not title:
            return True
        for kw in WPS_WINDOW_KEYWORDS:
            if kw in title:
                found.append((int(hwnd), title))
                return False  # 找到即停
        return True

    try:
        win32gui.EnumWindows(_enum_cb, None)
    except Exception:
        # EnumWindows 找到目标后会通过 return False 触发内部异常，忽略
        pass

    return found[0] if found else None


def capture_wps_window() -> bytes:
    """截取 WPS 主窗口返回 PNG 字节。

    找不到窗口时抛 :class:`WindowNotFoundError`；非 Windows 平台抛
    :class:`PlatformNotSupportedError`。
    """
    _ensure_platform()

    win = _find_wps_window()
    if win is None:
        raise WindowNotFoundError("未找到 WPS 窗口")
    hwnd, _title = win

    try:
        rect = win32gui.GetWindowRect(hwnd)  # type: ignore[union-attr]
    except Exception as exc:  # pragma: no cover - 依赖运行时环境
        raise WindowNotFoundError(f"获取窗口区域失败: {exc}") from exc

    left, top, right, bottom = rect
    if right <= left or bottom <= top:
        raise WindowNotFoundError(f"窗口区域无效: {rect}")

    bbox = (int(left), int(top), int(right), int(bottom))
    img = ImageGrab.grab(bbox=bbox)  # type: ignore[union-attr]
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def capture_screen_region(x: int, y: int, w: int, h: int) -> bytes:
    """截取屏幕指定区域 (x, y, w, h) 返回 PNG 字节。"""
    _ensure_platform()
    if w <= 0 or h <= 0:
        raise ValueError("宽高必须为正数")

    bbox = (int(x), int(y), int(x + w), int(y + h))
    img = ImageGrab.grab(bbox=bbox)  # type: ignore[union-attr]
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def save_screenshot(image_bytes: bytes, path: str) -> None:
    """将 PNG 字节保存到文件。"""
    if not isinstance(image_bytes, (bytes, bytearray)):
        raise TypeError("image_bytes 必须为 bytes")
    with open(path, "wb") as f:
        f.write(image_bytes)
