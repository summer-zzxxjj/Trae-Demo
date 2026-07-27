"""AI 网关：多模型路由、会话管理、上下文裁剪、视觉能力探测。

统一 Provider 接口给桌面外壳调用，默认接入 DeepSeek，
并支持通过 OpenAI 兼容协议接入任意中转站模型。
"""
from __future__ import annotations

from .capability import CapabilityDetector, is_vision_request
from .providers.base import (
    AuthError,
    BaseProvider,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ModelCapability,
    ModelNotFoundError,
    ProviderError,
    RateLimitError,
)
from .providers.deepseek import DeepSeekProvider
from .providers.relay import RelayProvider
from .router import ModelRouter
from .session import Session, SessionManager, estimate_tokens

__version__ = "0.1.0"

__all__ = [
    "AuthError",
    "BaseProvider",
    "CapabilityDetector",
    "ChatMessage",
    "ChatRequest",
    "ChatResponse",
    "DeepSeekProvider",
    "ModelCapability",
    "ModelNotFoundError",
    "ModelRouter",
    "ProviderError",
    "RateLimitError",
    "RelayProvider",
    "Session",
    "SessionManager",
    "__version__",
    "estimate_tokens",
    "is_vision_request",
]
