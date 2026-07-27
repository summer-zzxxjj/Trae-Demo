"""RPC 暴露给桌面外壳。

风格：json + http.server，监听 127.0.0.1:0，启动打印
``AI_GATEWAY_PORT=<port>`` 供桌面外壳读取实际端口。

请求体形如 ``{"method": "...", "params": {...}}``，
响应体形如 ``{"ok": true, "result": {...}}`` 或
``{"ok": false, "error": "...", "error_type": "..."}``。
"""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Tuple

from . import __version__
from .capability import CapabilityDetector, is_vision_request
from .providers.base import (
    AuthError,
    BaseProvider,
    ChatMessage,
    ChatRequest,
    ModelNotFoundError,
    ProviderError,
    RateLimitError,
)
from .providers.deepseek import DeepSeekProvider
from .providers.relay import RelayProvider
from .router import ModelRouter
from .session import SessionManager


# provider type 字符串 -> Provider 类
_PROVIDER_TYPES: Dict[str, type] = {
    "deepseek": DeepSeekProvider,
    "relay": RelayProvider,
}


class GatewayCore:
    """网关核心：组合路由 / 会话 / 能力探测，统一分发 RPC 方法。"""

    def __init__(self) -> None:
        self.router = ModelRouter()
        self.sessions = SessionManager()
        self.detector = CapabilityDetector()
        # 当前默认 Provider 名称（由桌面外壳配置中心 set_active 设置）。
        # session.create 未显式指定 default_provider 时回退到此值。
        self._active_provider: str = ""

    def register_provider(self, name: str, ptype: str, config: dict) -> None:
        cls = _PROVIDER_TYPES.get(ptype)
        if cls is None:
            raise ValueError(f"Unknown provider type: {ptype}")
        self.router.register_provider(name, cls, config or {})

    def set_active_provider(self, name: str) -> None:
        """设置当前默认 Provider。

        :raises KeyError: name 未在 router 中注册时。
        """
        if not name:
            # 允许清空，等价于"无默认"
            self._active_provider = ""
            return
        if not self.router.is_registered(name):
            raise KeyError(f"Provider not registered: {name}")
        self._active_provider = name

    def handle(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if method == "ping":
            return {"ok": True, "version": __version__}

        if method == "providers.list":
            return {"providers": self.router.list_providers()}

        if method == "providers.register":
            name = params.get("name")
            ptype = params.get("type")
            config = params.get("config", {}) or {}
            if not name or not ptype:
                raise ValueError("providers.register requires 'name' and 'type'")
            self.register_provider(name, ptype, config)
            return {"ok": True, "name": name}

        if method == "providers.set_active":
            name = params.get("name", "") or ""
            self.set_active_provider(name)
            return {"ok": True, "active_provider": self._active_provider}

        if method == "providers.get_active":
            return {"active_provider": self._active_provider}

        if method == "session.create":
            default_provider = params.get("default_provider", "") or self._active_provider
            sess = self.sessions.create_session(
                default_provider,
                params.get("default_model", ""),
            )
            return {"session_id": sess.id}

        if method == "session.list":
            sessions = self.sessions.list_sessions()
            return {
                "sessions": [
                    {
                        "id": s.id,
                        "current_provider": s.current_provider,
                        "current_model": s.current_model,
                        "created_at": s.created_at,
                        "message_count": len(s.messages),
                    }
                    for s in sessions
                ]
            }

        if method == "session.delete":
            ok = self.sessions.delete_session(params.get("session_id", ""))
            return {"ok": ok}

        if method == "session.switch_model":
            self.sessions.switch_model(
                params.get("session_id", ""),
                params.get("provider", ""),
                params.get("model", ""),
            )
            return {"ok": True}

        if method in ("session.chat", "session.stream"):
            # stream 端点先复用非流式实现（SSE 流式留待后续）
            return self._handle_chat(params)

        if method == "capability.detect":
            provider = self.router.get_provider(params.get("provider", ""))
            cap = self.detector.detect(provider, params.get("model", ""))
            return {
                "supports_text": cap.supports_text,
                "supports_vision": cap.supports_vision,
                "supports_streaming": cap.supports_streaming,
            }

        if method == "capability.can_send_image":
            provider = self.router.get_provider(params.get("provider", ""))
            return {"ok": self.detector.can_send_image(provider, params.get("model", ""))}

        raise ValueError(f"Unknown method: {method}")

    def _handle_chat(self, params: Dict[str, Any]) -> Dict[str, Any]:
        session_id = params.get("session_id", "")
        session = self.sessions.get_session(session_id)
        if session is None:
            raise KeyError(f"Session not found: {session_id}")
        provider = self.router.get_provider(session.current_provider)

        text = params.get("message", "") or ""
        attachments = params.get("attachments", []) or []

        content_parts: List[dict] = []
        if text:
            content_parts.append({"type": "text", "text": text})
        for att in attachments:
            if att.get("type") == "image":
                path = att.get("path", "")
                content_parts.append(
                    {"type": "image_url", "image_url": {"url": path}}
                )

        if not content_parts:
            content: Any = ""
        elif len(content_parts) == 1 and content_parts[0].get("type") == "text":
            content = content_parts[0]["text"]
        else:
            content = content_parts

        has_image = any(att.get("type") == "image" for att in attachments)
        user_msg = ChatMessage(role="user", content=content)
        self.sessions.add_message(session_id, user_msg)
        self.sessions.trim_context(session_id)

        request = ChatRequest(
            messages=list(session.messages),
            model=session.current_model,
            enable_vision=has_image,
        )
        resp = provider.chat(request)

        assistant_msg = ChatMessage(role="assistant", content=resp.content)
        self.sessions.add_message(session_id, assistant_msg)
        return {
            "content": resp.content,
            "model": resp.model,
            "usage": resp.usage,
        }


def _make_handler(core: GatewayCore):
    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - http.server 约定
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length > 0 else b""
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except json.JSONDecodeError as e:
                self._send_json(400, {"ok": False, "error": f"invalid json: {e}"})
                return
            method = payload.get("method") or payload.get("action")
            params = payload.get("params") or payload.get("data") or {}
            if not method:
                self._send_json(400, {"ok": False, "error": "missing 'method'"})
                return
            try:
                result = core.handle(method, params)
                self._send_json(200, {"ok": True, "result": result})
            except (
                AuthError,
                RateLimitError,
                ModelNotFoundError,
                ProviderError,
            ) as e:
                self._send_json(
                    502,
                    {"ok": False, "error": str(e), "error_type": type(e).__name__},
                )
            except KeyError as e:
                self._send_json(404, {"ok": False, "error": str(e)})
            except ValueError as e:
                self._send_json(400, {"ok": False, "error": str(e)})
            except Exception as e:  # noqa: BLE001 - 兜底
                self._send_json(
                    500,
                    {"ok": False, "error": str(e), "error_type": type(e).__name__},
                )

        def do_GET(self) -> None:  # noqa: N802 - http.server 约定
            # 健康探针
            self._send_json(200, {"ok": True, "version": __version__})

        def log_message(self, *args, **kwargs) -> None:  # 静默
            return

    return Handler


def create_server(
    core: GatewayCore, host: str = "127.0.0.1", port: int = 0
) -> ThreadingHTTPServer:
    """创建 HTTP 服务（不启动 serve_forever）。"""
    return ThreadingHTTPServer((host, port), _make_handler(core))


def run_server(
    core: GatewayCore, host: str = "127.0.0.1", port: int = 0
) -> None:
    """创建并阻塞运行 RPC 服务，启动时打印 ``AI_GATEWAY_PORT=<port>``。"""
    server = create_server(core, host=host, port=port)
    actual_port = server.server_address[1]
    print(f"AI_GATEWAY_PORT={actual_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()


def load_defaults(core: GatewayCore, defaults_path: str) -> None:
    """从默认 providers 配置 JSON 预注册 Provider。"""
    if not defaults_path or not os.path.exists(defaults_path):
        return
    with open(defaults_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    for p in cfg.get("providers", []):
        try:
            core.register_provider(
                p.get("name"), p.get("type"), p.get("config", {}) or {}
            )
        except Exception:
            continue
