"""视觉能力探测与 UI 自适应降级。

``CapabilityDetector`` 优先查 Provider 的 ``list_models`` 获取能力，
失败时按 ``provider_name`` 回落到默认能力。``degrade_if_unsupported``
在请求含图但模型不支持时返回 ``None``，调用方据此在 UI 提示并禁用图片输入。
"""
from __future__ import annotations

from typing import Optional

from .providers.base import (
    BaseProvider,
    ChatRequest,
    ModelCapability,
)


def is_vision_request(request: ChatRequest) -> bool:
    """判断请求是否含图片输入（多模态 content 中存在 image_url 片段）。"""
    for m in request.messages:
        if isinstance(m.content, list):
            for part in m.content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    return True
    return False


class CapabilityDetector:
    """模型能力探测与降级建议。"""

    # 按 provider_name 的默认能力（list_models 不可达时使用）
    _DEFAULT_BY_NAME = {
        "deepseek": ModelCapability(
            supports_text=True, supports_vision=False, supports_streaming=True
        ),
    }
    _DEFAULT = ModelCapability()

    def detect(self, provider: BaseProvider, model_id: str) -> ModelCapability:
        """探测指定模型能力。

        优先查 ``provider.list_models()``；查不到或异常时按
        ``provider.provider_name`` 回落默认值。
        """
        try:
            models = provider.list_models()
            for m in models:
                if m.get("id") == model_id:
                    cap = m.get("capability")
                    if isinstance(cap, ModelCapability):
                        return cap
                    if isinstance(cap, dict):
                        return ModelCapability(
                            supports_text=cap.get("supports_text", True),
                            supports_vision=cap.get("supports_vision", False),
                            supports_streaming=cap.get("supports_streaming", True),
                        )
                    return ModelCapability()
        except Exception:
            pass
        return self._DEFAULT_BY_NAME.get(provider.provider_name, self._DEFAULT)

    def can_send_image(self, provider: BaseProvider, model_id: str) -> bool:
        """该模型是否可接收图片输入。"""
        return self.detect(provider, model_id).supports_vision

    def degrade_if_unsupported(
        self, provider: BaseProvider, model_id: str, request: ChatRequest
    ) -> Optional[ChatRequest]:
        """若请求含图但模型不支持视觉，返回 ``None`` 表示无法降级。

        调用方据此在 UI 提示用户切换到视觉模型并禁用图片输入；
        文本能力不受影响。若请求不含图或模型支持视觉，原样返回 request。
        """
        if not is_vision_request(request):
            return request
        if self.detect(provider, model_id).supports_vision:
            return request
        return None
