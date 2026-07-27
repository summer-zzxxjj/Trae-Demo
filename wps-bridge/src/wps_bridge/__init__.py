"""WPS 桥接层：Windows COM/JS API + UI 自动化。"""

__version__ = "0.1.0"

from .exceptions import (
    PlatformNotSupportedError,
    WindowNotFoundError,
    WpsBridgeError,
    WpsOperationError,
)
from .com_client import DocHandle, ParagraphHandle, WpsComClient
from .screenshot import (
    capture_screen_region,
    capture_wps_window,
    save_screenshot,
)
from .workflows import (
    ApplyTemplateWorkflow,
    GenerateSkeletonWorkflow,
    InsertImageWorkflow,
    WorkflowResult,
)
from .rpc_server import RpcServer

__all__ = [
    "__version__",
    "WpsBridgeError",
    "PlatformNotSupportedError",
    "WpsOperationError",
    "WindowNotFoundError",
    "DocHandle",
    "ParagraphHandle",
    "WpsComClient",
    "capture_wps_window",
    "capture_screen_region",
    "save_screenshot",
    "InsertImageWorkflow",
    "ApplyTemplateWorkflow",
    "GenerateSkeletonWorkflow",
    "WorkflowResult",
    "RpcServer",
]
