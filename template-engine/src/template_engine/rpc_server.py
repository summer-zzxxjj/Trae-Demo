"""RPC 暴露给桌面外壳。

风格与 wps-bridge / ai-gateway 一致：``http.server`` + ``json``，
监听 127.0.0.1:0（动态端口），启动打印 ``TEMPLATE_ENGINE_PORT=<port>``。

请求体 ``{"method": "...", "params": {...}}``，
响应体 ``{"ok": true, "result": {...}}`` 或
``{"ok": false, "error": "...", "error_type": "..."}``。

暴露方法：
  - ``ping``
  - ``providers.register`` {name, type, config}  # 注册 ai-gateway Provider
  - ``template.from_image`` {image_path, provider_name, model_id, hints?, name?}
  - ``template.from_docx`` {docx_path, name?}
  - ``template.merge`` {image_template_id, docx_template_id, name?}
  - ``template.list``
  - ``template.get`` {id}
  - ``template.delete`` {id}
  - ``template.save`` {id, path}        # 导出 JSON
  - ``template.load`` {path}            # 导入 JSON
  - ``applier.preview`` {doc_path, paragraph_specs, template_id}
  - ``applier.apply`` {doc_path, paragraph_specs, template_id, save?}
  - ``skeleton.generate`` {output_path, structure, template_id}
"""
from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

from . import __version__
from .applier import TemplateApplier
from .docx_parser import DocxFormatParser
from .image_recognizer import ImageFormatRecognizer
from .merger import TemplateMerger
from .skeleton_generator import SkeletonGenerator
from .schema import (
    FormatTemplate,
    RecognizerError,
    TemplateEngineError,
    TemplateNotFoundError,
    UnsupportedFormatError,
)

logger = logging.getLogger(__name__)

# ai-gateway 同进程依赖；缺失时仍可 import rpc_server（from_image 调用时报错）
try:  # pragma: no cover - 依赖可选
    from ai_gateway.providers.base import BaseProvider  # type: ignore[import-not-found]
    from ai_gateway.providers.deepseek import (  # type: ignore[import-not-found]
        DeepSeekProvider,
    )
    from ai_gateway.providers.relay import (  # type: ignore[import-not-found]
        RelayProvider,
    )

    _AI_GATEWAY_AVAILABLE = True
    _PROVIDER_TYPES: Dict[str, type] = {
        "deepseek": DeepSeekProvider,
        "relay": RelayProvider,
    }
except ImportError:  # pragma: no cover
    BaseProvider = None  # type: ignore[assignment]
    _AI_GATEWAY_AVAILABLE = False
    _PROVIDER_TYPES = {}

# wps-bridge 同进程依赖；缺失时仍可 import rpc_server（apply/skeleton 调用时报错）
try:  # pragma: no cover - 依赖可选
    from wps_bridge.com_client import WpsComClient  # type: ignore[import-not-found]

    _WPS_BRIDGE_AVAILABLE = True
except ImportError:  # pragma: no cover
    WpsComClient = None  # type: ignore[assignment]
    _WPS_BRIDGE_AVAILABLE = False


class TemplateEngineCore:
    """template-engine 核心：模板注册表 + Provider 注册表 + 可选 wps_client。

    所有 RPC 方法最终委托到 :meth:`handle`，便于在不启动 HTTP 的情况下
    直接测试方法分发。
    """

    def __init__(
        self,
        wps_client: Any = None,
        providers: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._templates: Dict[str, FormatTemplate] = {}
        self._providers: Dict[str, Any] = dict(providers or {})
        # wps_client 可由调用方注入（同进程）；否则 lazy 创建
        self._wps_client: Any = wps_client
        self._recognizer_factory = ImageFormatRecognizer
        self._docx_parser = DocxFormatParser()
        self._merger = TemplateMerger()

    # ------------------------------------------------------------------ 注册
    def register_provider(self, name: str, ptype: str, config: dict) -> None:
        if not _AI_GATEWAY_AVAILABLE:
            raise RuntimeError(
                "ai_gateway 包未安装，无法注册 Provider"
            )
        cls = _PROVIDER_TYPES.get(ptype)
        if cls is None:
            raise ValueError(f"unknown provider type: {ptype}")
        self._providers[name] = cls(config or {})

    @property
    def wps_client(self) -> Any:
        if self._wps_client is None:
            if not _WPS_BRIDGE_AVAILABLE:
                raise RuntimeError(
                    "wps_bridge 包未安装，无法创建 WpsComClient"
                )
            self._wps_client = WpsComClient()
        return self._wps_client

    # ------------------------------------------------------------------ dispatch
    def handle(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if method == "ping":
            return {"ok": True, "version": __version__}

        if method == "providers.register":
            name = params.get("name")
            ptype = params.get("type")
            config = params.get("config", {}) or {}
            if not name or not ptype:
                raise ValueError("providers.register requires 'name' and 'type'")
            self.register_provider(name, ptype, config)
            return {"ok": True, "name": name}

        if method == "providers.list":
            return {"providers": list(self._providers.keys())}

        if method == "template.from_image":
            return self._from_image(params)

        if method == "template.from_docx":
            return self._from_docx(params)

        if method == "template.merge":
            return self._merge(params)

        if method == "template.list":
            return self._list()

        if method == "template.get":
            return self._get(params)

        if method == "template.delete":
            return self._delete(params)

        if method == "template.save":
            return self._save(params)

        if method == "template.load":
            return self._load(params)

        if method == "applier.preview":
            return self._applier_preview(params)

        if method == "applier.apply":
            return self._applier_apply(params)

        if method == "skeleton.generate":
            return self._skeleton_generate(params)

        raise ValueError(f"Unknown method: {method}")

    # ------------------------------------------------------------------ handlers
    def _from_image(self, params: Dict[str, Any]) -> Dict[str, Any]:
        image_path = params.get("image_path")
        provider_name = params.get("provider_name")
        model_id = params.get("model_id")
        if not image_path:
            raise ValueError("missing param: image_path")
        if not provider_name:
            raise ValueError("missing param: provider_name")
        if not model_id:
            raise ValueError("missing param: model_id")
        provider = self._providers.get(provider_name)
        if provider is None:
            raise KeyError(f"provider not registered: {provider_name}")
        recognizer = self._recognizer_factory(provider, model_id)
        hints = params.get("hints")
        name = params.get("name")
        template = recognizer.recognize(image_path, hints=hints, name=name)
        self._templates[template.id] = template
        return {"template_id": template.id, "template": template.to_dict()}

    def _from_docx(self, params: Dict[str, Any]) -> Dict[str, Any]:
        docx_path = params.get("docx_path")
        if not docx_path:
            raise ValueError("missing param: docx_path")
        name = params.get("name")
        template = self._docx_parser.parse(docx_path, name=name)
        self._templates[template.id] = template
        return {"template_id": template.id, "template": template.to_dict()}

    def _merge(self, params: Dict[str, Any]) -> Dict[str, Any]:
        img_id = params.get("image_template_id")
        docx_id = params.get("docx_template_id")
        if not img_id or not docx_id:
            raise ValueError(
                "missing param: image_template_id / docx_template_id"
            )
        img_tpl = self._templates.get(img_id)
        if img_tpl is None:
            raise TemplateNotFoundError(f"image template not found: {img_id}")
        docx_tpl = self._templates.get(docx_id)
        if docx_tpl is None:
            raise TemplateNotFoundError(f"docx template not found: {docx_id}")
        name = params.get("name")
        merged = self._merger.merge(img_tpl, docx_tpl, name=name)
        self._templates[merged.id] = merged
        return {"template_id": merged.id, "template": merged.to_dict()}

    def _list(self) -> Dict[str, Any]:
        return {
            "templates": [
                {
                    "id": t.id,
                    "name": t.name,
                    "source_type": t.source_type,
                    "created_at": t.created_at,
                    "headings_count": len(t.headings),
                }
                for t in self._templates.values()
            ]
        }

    def _get(self, params: Dict[str, Any]) -> Dict[str, Any]:
        tid = params.get("id")
        if not tid:
            raise ValueError("missing param: id")
        t = self._templates.get(tid)
        if t is None:
            raise TemplateNotFoundError(f"template not found: {tid}")
        return {"template": t.to_dict()}

    def _delete(self, params: Dict[str, Any]) -> Dict[str, Any]:
        tid = params.get("id")
        if not tid:
            raise ValueError("missing param: id")
        existed = self._templates.pop(tid, None) is not None
        return {"ok": True, "existed": existed}

    def _save(self, params: Dict[str, Any]) -> Dict[str, Any]:
        tid = params.get("id")
        path = params.get("path")
        if not tid or not path:
            raise ValueError("missing param: id / path")
        t = self._templates.get(tid)
        if t is None:
            raise TemplateNotFoundError(f"template not found: {tid}")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(t.to_dict(), f, ensure_ascii=False, indent=2)
        return {"ok": True, "path": path}

    def _load(self, params: Dict[str, Any]) -> Dict[str, Any]:
        path = params.get("path")
        if not path:
            raise ValueError("missing param: path")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        t = FormatTemplate.from_dict(data)
        self._templates[t.id] = t
        return {"template_id": t.id, "template": t.to_dict()}

    def _applier_preview(self, params: Dict[str, Any]) -> Dict[str, Any]:
        doc_path = params.get("doc_path")
        paragraph_specs = params.get("paragraph_specs", []) or []
        template_id = params.get("template_id")
        if not doc_path or not template_id:
            raise ValueError("missing param: doc_path / template_id")
        t = self._templates.get(template_id)
        if t is None:
            raise TemplateNotFoundError(f"template not found: {template_id}")
        applier = TemplateApplier(self.wps_client)
        return applier.preview(doc_path, paragraph_specs, t)

    def _applier_apply(self, params: Dict[str, Any]) -> Dict[str, Any]:
        doc_path = params.get("doc_path")
        paragraph_specs = params.get("paragraph_specs", []) or []
        template_id = params.get("template_id")
        save = bool(params.get("save", True))
        if not doc_path or not template_id:
            raise ValueError("missing param: doc_path / template_id")
        t = self._templates.get(template_id)
        if t is None:
            raise TemplateNotFoundError(f"template not found: {template_id}")
        applier = TemplateApplier(self.wps_client)
        return applier.apply(doc_path, paragraph_specs, t, save=save)

    def _skeleton_generate(self, params: Dict[str, Any]) -> Dict[str, Any]:
        output_path = params.get("output_path")
        structure = params.get("structure", []) or []
        template_id = params.get("template_id")
        if not output_path or not template_id:
            raise ValueError("missing param: output_path / template_id")
        t = self._templates.get(template_id)
        if t is None:
            raise TemplateNotFoundError(f"template not found: {template_id}")
        gen = SkeletonGenerator(self.wps_client)
        return gen.generate(output_path, structure, t)

    # ------------------------------------------------------------------ 调试辅助
    def register_template(self, template: FormatTemplate) -> None:
        """直接注册一个已构造的模板（供测试 / CLI 用）。"""
        self._templates[template.id] = template

    def get_template(self, template_id: str) -> Optional[FormatTemplate]:
        return self._templates.get(template_id)


def _make_handler(core: TemplateEngineCore):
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
                RecognizerError,
                UnsupportedFormatError,
                TemplateNotFoundError,
                TemplateEngineError,
            ) as e:
                self._send_json(
                    400,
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
            self._send_json(200, {"ok": True, "version": __version__})

        def log_message(self, *args, **kwargs) -> None:  # 静默
            return

    return Handler


def create_server(
    core: TemplateEngineCore, host: str = "127.0.0.1", port: int = 0
) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), _make_handler(core))


def run_server(
    core: TemplateEngineCore, host: str = "127.0.0.1", port: int = 0
) -> None:
    """阻塞运行 RPC 服务，启动打印 ``TEMPLATE_ENGINE_PORT=<port>``。"""
    server = create_server(core, host=host, port=port)
    actual_port = server.server_address[1]
    print(f"TEMPLATE_ENGINE_PORT={actual_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
