"""wps-bridge 自定义异常。

所有 wps-bridge 抛出的异常均继承自 :class:`WpsBridgeError`，便于上层
（RPC 服务、工作流）统一捕获与序列化。
"""

from __future__ import annotations


class WpsBridgeError(Exception):
    """wps-bridge 所有异常的基类。"""


class PlatformNotSupportedError(WpsBridgeError):
    """当前平台不支持该操作。

    WPS COM 与窗口截图仅在 Windows + pywin32/pywinauto/Pillow 环境下可用，
    其它平台调用会抛出本异常。
    """


class WpsOperationError(WpsBridgeError):
    """WPS COM 调用失败。

    任何被 :class:`WpsComClient` 包装的 COM 调用若抛出异常，均会被捕获、
    记录日志后以本异常重新抛出，避免 COM 内部异常泄露到上层。
    """


class WindowNotFoundError(WpsBridgeError):
    """未找到 WPS 窗口。

    截图时若 pywinauto / EnumWindows 均未定位到 WPS 主窗口，抛出本异常。
    """
