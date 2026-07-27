"""中转站 Provider（通用 OpenAI 兼容协议）。

适用于 OpenAI 官方、Azure OpenAI、one-api / new-api 等第三方中转站。
接受任意 ``base_url`` / ``api_key`` / ``model_id``，视觉能力由配置手动标注。
"""
from __future__ import annotations

from typing import Iterator, List

from .base import (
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

try:  # pragma: no cover - 依赖可选
    from openai import OpenAI
    from openai import (
        APIError,
        APIStatusError,
        AuthenticationError,
        RateLimitError as OAIRateLimitError,
    )

    _OPENAI_AVAILABLE = True
except ImportError:  # pragma: no cover
    OpenAI = None  # type: ignore[assignment]
    _OPENAI_AVAILABLE = False


_DEFAULT_TIMEOUT = 30


def _ensure_openai() -> None:
    if not _OPENAI_AVAILABLE or OpenAI is None:
        raise RuntimeError(
            "openai 包未安装，请运行 `pip install openai>=1.0` 后重试"
        )


def _has_image(messages: List[ChatMessage]) -> bool:
    for m in messages:
        if isinstance(m.content, list):
            for part in m.content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    return True
    return False


def _to_openai_messages(messages: List[ChatMessage]) -> list:
    return [{"role": m.role, "content": m.content} for m in messages]


def _map_openai_error(e: Exception) -> ProviderError:
    if isinstance(e, AuthenticationError):
        return AuthError(str(e))
    if isinstance(e, OAIRateLimitError):
        return RateLimitError(str(e))
    if isinstance(e, APIStatusError) and getattr(e, "status_code", None) == 404:
        return ModelNotFoundError(str(e))
    return ProviderError(str(e))


class RelayProvider(BaseProvider):
    """通用 OpenAI 兼容中转站 Provider。"""

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._api_key = self.config.get("api_key", "")
        self._base_url = self.config.get("base_url", "")
        self._model_id = self.config.get("model_id", "")
        self._supports_vision = bool(self.config.get("supports_vision", False))
        self._timeout = int(self.config.get("timeout", _DEFAULT_TIMEOUT))
        # name 用于 provider_name 标识，便于路由区分多个中转站
        self._name = self.config.get("name", "relay")
        self._client = None

    def _get_client(self):
        if self._client is None:
            _ensure_openai()
            self._client = OpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
            )
        return self._client

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def provider_name(self) -> str:
        return self._name

    def chat(self, request: ChatRequest) -> ChatResponse:
        if _has_image(request.messages) and not self._supports_vision:
            raise ProviderError("Model does not support vision")
        client = self._get_client()
        kwargs: dict = {
            "model": request.model,
            "messages": _to_openai_messages(request.messages),
            "temperature": request.temperature,
        }
        if request.max_tokens is not None:
            kwargs["max_tokens"] = request.max_tokens
        try:
            resp = client.chat.completions.create(**kwargs)
        except (AuthenticationError, OAIRateLimitError, APIStatusError, APIError) as e:
            raise _map_openai_error(e) from e
        content = resp.choices[0].message.content or ""
        usage: dict = {}
        if getattr(resp, "usage", None):
            usage = {
                "prompt_tokens": getattr(resp.usage, "prompt_tokens", 0),
                "completion_tokens": getattr(resp.usage, "completion_tokens", 0),
                "total_tokens": getattr(resp.usage, "total_tokens", 0),
            }
        raw = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
        return ChatResponse(content=content, model=request.model, usage=usage, raw=raw)

    def stream_chat(self, request: ChatRequest) -> Iterator[str]:
        if _has_image(request.messages) and not self._supports_vision:
            raise ProviderError("Model does not support vision")
        client = self._get_client()
        kwargs: dict = {
            "model": request.model,
            "messages": _to_openai_messages(request.messages),
            "temperature": request.temperature,
            "stream": True,
        }
        if request.max_tokens is not None:
            kwargs["max_tokens"] = request.max_tokens
        try:
            stream = client.chat.completions.create(**kwargs)
        except (AuthenticationError, OAIRateLimitError, APIStatusError, APIError) as e:
            raise _map_openai_error(e) from e
        for chunk in stream:
            try:
                delta = chunk.choices[0].delta
                if delta and delta.content:
                    yield delta.content
            except (IndexError, AttributeError):
                continue

    def list_models(self) -> List[dict]:
        """调用 GET {base_url}/models，失败时只返回配置中声明的单模型。"""
        try:
            client = self._get_client()
            resp = client.models.list()
            models: List[dict] = []
            for m in resp.data:
                mid = m.id
                models.append(
                    {
                        "id": mid,
                        "capability": ModelCapability(
                            supports_text=True,
                            supports_vision=(
                                self._supports_vision if mid == self._model_id else False
                            ),
                            supports_streaming=True,
                        ),
                    }
                )
            if models:
                return models
        except Exception:
            pass
        return [
            {
                "id": self._model_id,
                "capability": ModelCapability(
                    supports_text=True,
                    supports_vision=self._supports_vision,
                    supports_streaming=True,
                ),
            }
        ]

    def health_check(self) -> bool:
        try:
            client = self._get_client()
            resp = client.models.list()
            return bool(resp)
        except Exception:
            return False
