import os
import sys
import unittest

# src-layout: 将 src 加入 sys.path，便于不安装即可运行测试
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ai_gateway.capability import (  # noqa: E402
    CapabilityDetector,
    is_vision_request,
)
from ai_gateway.providers.base import (  # noqa: E402
    BaseProvider,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ModelCapability,
)


class FakeProvider(BaseProvider):
    """测试用 Provider：list_models 返回可控结果。"""

    def __init__(self, config=None, models=None, name="fake", fail_list=False):
        super().__init__(config or {})
        self._models = models or []
        self._name = name
        self._fail_list = fail_list

    @property
    def base_url(self):
        return "https://fake.example.com/v1"

    @property
    def provider_name(self):
        return self._name

    def chat(self, request):
        return ChatResponse(content="ok", model=request.model, usage={}, raw={})

    def stream_chat(self, request):
        yield "ok"

    def list_models(self):
        if self._fail_list:
            raise RuntimeError("boom")
        return self._models

    def health_check(self):
        return True


class TestIsVisionRequest(unittest.TestCase):
    def test_text_only(self):
        req = ChatRequest(
            messages=[ChatMessage(role="user", content="hi")], model="m"
        )
        self.assertFalse(is_vision_request(req))

    def test_with_image(self):
        req = ChatRequest(
            messages=[
                ChatMessage(
                    role="user",
                    content=[
                        {"type": "text", "text": "看图"},
                        {
                            "type": "image_url",
                            "image_url": {"url": "file:///x.png"},
                        },
                    ],
                )
            ],
            model="m",
        )
        self.assertTrue(is_vision_request(req))

    def test_image_only(self):
        req = ChatRequest(
            messages=[
                ChatMessage(
                    role="user",
                    content=[
                        {"type": "image_url", "image_url": {"url": "file:///x.png"}}
                    ],
                )
            ],
            model="m",
        )
        self.assertTrue(is_vision_request(req))


class TestCapabilityDetector(unittest.TestCase):
    def test_detect_from_list_models(self):
        p = FakeProvider(
            models=[
                {"id": "v", "capability": ModelCapability(supports_vision=True)},
            ]
        )
        d = CapabilityDetector()
        cap = d.detect(p, "v")
        self.assertTrue(cap.supports_vision)
        self.assertTrue(cap.supports_text)

    def test_detect_default_when_model_not_listed(self):
        p = FakeProvider(
            models=[{"id": "other", "capability": ModelCapability()}]
        )
        d = CapabilityDetector()
        cap = d.detect(p, "missing-model")
        # provider_name="fake" -> 走通用默认
        self.assertFalse(cap.supports_vision)
        self.assertTrue(cap.supports_text)

    def test_detect_default_on_list_failure(self):
        p = FakeProvider(name="deepseek", fail_list=True)
        d = CapabilityDetector()
        cap = d.detect(p, "deepseek-chat")
        # provider_name="deepseek" -> deepseek 默认（无视觉）
        self.assertFalse(cap.supports_vision)
        self.assertTrue(cap.supports_text)

    def test_detect_dict_capability(self):
        p = FakeProvider(
            models=[
                {
                    "id": "v",
                    "capability": {
                        "supports_text": True,
                        "supports_vision": True,
                        "supports_streaming": False,
                    },
                }
            ]
        )
        d = CapabilityDetector()
        cap = d.detect(p, "v")
        self.assertTrue(cap.supports_vision)
        self.assertFalse(cap.supports_streaming)

    def test_can_send_image(self):
        p = FakeProvider(
            models=[
                {"id": "v", "capability": ModelCapability(supports_vision=True)},
                {"id": "t", "capability": ModelCapability(supports_vision=False)},
            ]
        )
        d = CapabilityDetector()
        self.assertTrue(d.can_send_image(p, "v"))
        self.assertFalse(d.can_send_image(p, "t"))

    def test_degrade_returns_none_for_image_on_text_model(self):
        p = FakeProvider(
            models=[
                {"id": "t", "capability": ModelCapability(supports_vision=False)},
            ]
        )
        d = CapabilityDetector()
        req = ChatRequest(
            messages=[
                ChatMessage(
                    role="user",
                    content=[
                        {"type": "image_url", "image_url": {"url": "file:///x.png"}}
                    ],
                )
            ],
            model="t",
        )
        self.assertIsNone(d.degrade_if_unsupported(p, "t", req))

    def test_degrade_returns_request_when_vision_supported(self):
        p = FakeProvider(
            models=[
                {"id": "v", "capability": ModelCapability(supports_vision=True)},
            ]
        )
        d = CapabilityDetector()
        req = ChatRequest(
            messages=[
                ChatMessage(
                    role="user",
                    content=[
                        {"type": "image_url", "image_url": {"url": "file:///x.png"}}
                    ],
                )
            ],
            model="v",
        )
        self.assertIs(req, d.degrade_if_unsupported(p, "v", req))

    def test_degrade_returns_request_for_text_request(self):
        p = FakeProvider(
            models=[
                {"id": "t", "capability": ModelCapability(supports_vision=False)},
            ]
        )
        d = CapabilityDetector()
        req = ChatRequest(
            messages=[ChatMessage(role="user", content="hi")], model="t"
        )
        self.assertIs(req, d.degrade_if_unsupported(p, "t", req))


if __name__ == "__main__":
    unittest.main()
