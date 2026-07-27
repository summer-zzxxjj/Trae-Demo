"""Provider 抽象接口与共享数据模型。

定义网关与具体厂商之间的契约：消息/请求/响应数据结构、能力描述、
抽象基类 ``BaseProvider`` 及一组异常类型。所有具体 Provider
（DeepSeek / 中转站等）均实现该接口。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Iterator, List, Optional, Union


@dataclass
class ChatMessage:
    """单条对话消息。

    ``content`` 为 ``str`` 时表示纯文本；为 ``list`` 时表示多模态内容，
    形如 ``[{"type": "text", "text": "..."},
             {"type": "image_url", "image_url": {"url": "..."}}]``。
    """

    role: str  # "system" / "user" / "assistant"
    content: Union[str, list]


@dataclass
class ChatRequest:
    """一次对话请求。"""

    messages: List[ChatMessage]
    model: str
    temperature: float = 0.7
    max_tokens: Optional[int] = None
    stream: bool = False
    enable_vision: bool = False


@dataclass
class ChatResponse:
    """一次对话响应。``raw`` 保留原始厂商返回以便调试。"""

    content: str
    model: str
    usage: dict
    raw: dict


@dataclass
class ModelCapability:
    """模型能力描述。"""

    supports_text: bool = True
    supports_vision: bool = False
    supports_streaming: bool = True


class ProviderError(Exception):
    """Provider 通用错误。"""


class AuthError(ProviderError):
    """认证失败（API Key 无效等）。"""


class RateLimitError(ProviderError):
    """触发限流。"""


class ModelNotFoundError(ProviderError):
    """请求的模型不存在。"""


class BaseProvider(ABC):
    """Provider 抽象基类。

    子类需实现 chat / stream_chat / list_models / health_check，
    以及 ``base_url`` / ``provider_name`` 两个只读属性。
    """

    def __init__(self, config: dict) -> None:
        self.config = config or {}

    @abstractmethod
    def chat(self, request: ChatRequest) -> ChatResponse:
        """同步对话。"""

    @abstractmethod
    def stream_chat(self, request: ChatRequest) -> Iterator[str]:
        """流式对话，生成器逐段产出增量文本。"""

    @abstractmethod
    def list_models(self) -> List[dict]:
        """返回 ``[{"id": str, "capability": ModelCapability}]``。"""

    @abstractmethod
    def health_check(self) -> bool:
        """健康检查，返回服务是否可达。"""

    @property
    @abstractmethod
    def base_url(self) -> str:
        """Provider API 根地址。"""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Provider 标识名。"""
