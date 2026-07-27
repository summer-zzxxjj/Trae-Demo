"""统一 RPC 接口（基于 Python 标准库 ``http.server`` + ``json``）。

不引入第三方依赖。监听 127.0.0.1:0（动态端口），启动时把端口写入 stdout
一行 ``WPS_BRIDGE_PORT=<port>`` 供 Electron main.js 解析。

Endpoint：POST /rpc，body 为 ``{"method": ..., "params": ...}``，
返回 JSON。

暴露方法：
  - ``ping``
  - ``screenshot.capture``
  - ``document.open`` / ``document.find_paragraph`` / ``document.insert_image``
    / ``document.apply_format`` / ``document.close``
  - ``workflow.insert_image`` / ``workflow.apply_template``
    / ``workflow.generate_skeleton``
"""

from __future__ import annotations

import base64
import json
import logging
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional

from . import __version__
from .com_client import WpsComClient
from .exceptions import PlatformNotSupportedError, WindowNotFoundError
from .screenshot import capture_wps_window
from .workflows import (
    ApplyTemplateWorkflow,
    GenerateSkeletonWorkflow,
    InsertImageWorkflow,
    WorkflowResult,
)

logger = logging.getLogger(__name__)


def _result_to_dict(result: WorkflowResult) -> Dict[str, Any]:
    """把 WorkflowResult 序列化为可 JSON 化的字典。"""
    return {
        "success": result.success,
        "error": result.error,
        "affected_paragraphs": result.affected_paragraphs,
        "doc_id": result.doc_id,
        "extra": result.extra,
    }


def _png_size(data: bytes) -> tuple[int, int]:
    """从 PNG 字节中解析宽高（IHDR 位于 16-24 字节）。失败返回 (0, 0)。"""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
            width, height = struct.unpack(">II", data[16:24])
            return int(width), int(height)
    except Exception:
        pass
    return 0, 0


class RpcServer:
    """HTTP JSON-RPC 风格服务。

    通过 :meth:`dispatch` 可直接测试方法分发（无需起 HTTP）；
    :meth:`start` 启动 HTTP 服务，:meth:`stop` 关闭。
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        client: Optional[WpsComClient] = None,
    ) -> None:
        self.host = host
        self._requested_port = port
        self.client = client or WpsComClient()
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ dispatch
    def dispatch(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """根据 method 名分发到对应 handler，返回可 JSON 化的字典。"""
        handler = self._handlers().get(method)
        if handler is None:
            return {"error": f"unknown method: {method}"}
        try:
            return handler(params or {})
        except Exception as exc:
            logger.exception("RPC dispatch 失败: %s", method)
            return {"error": str(exc)}

    def _handlers(self) -> Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]]:
        return {
            "ping": self._ping,
            "screenshot.capture": self._screenshot_capture,
            "document.open": self._document_open,
            "document.find_paragraph": self._document_find_paragraph,
            "document.insert_image": self._document_insert_image,
            "document.apply_format": self._document_apply_format,
            "document.close": self._document_close,
            "workflow.insert_image": self._workflow_insert_image,
            "workflow.apply_template": self._workflow_apply_template,
            "workflow.generate_skeleton": self._workflow_generate_skeleton,
        }

    # ------------------------------------------------------------------ handlers
    def _ping(self, _params: Dict[str, Any]) -> Dict[str, Any]:
        return {"ok": True, "version": __version__}

    def _screenshot_capture(self, _params: Dict[str, Any]) -> Dict[str, Any]:
        try:
            data = capture_wps_window()
        except WindowNotFoundError as exc:
            return {"error": str(exc)}
        except PlatformNotSupportedError as exc:
            return {"error": str(exc)}
        b64 = base64.b64encode(data).decode("ascii")
        width, height = _png_size(data)
        return {"image_base64": b64, "width": width, "height": height}

    def _document_open(self, params: Dict[str, Any]) -> Dict[str, Any]:
        path = params.get("path")
        if not path:
            return {"error": "missing param: path"}
        handle = self.client.open_document(str(path))
        return {"doc_id": handle.doc_id, "path": handle.path}

    def _document_find_paragraph(self, params: Dict[str, Any]) -> Dict[str, Any]:
        doc_id = params.get("doc_id")
        heading = params.get("heading")
        if not heading:
            return {"error": "missing param: heading"}
        ph = self.client.find_paragraph_by_heading(str(heading), doc_id=doc_id)
        return {
            "paragraph_id": ph.paragraph_id,
            "doc_id": ph.doc_id,
            "index": ph.index,
            "text": ph.text,
        }

    def _document_insert_image(self, params: Dict[str, Any]) -> Dict[str, Any]:
        doc_id = params.get("doc_id")
        paragraph_id = params.get("paragraph_id")
        image_path = params.get("image_path")
        caption = params.get("caption")
        wrap = params.get("wrap", "square")
        if not paragraph_id:
            return {"error": "missing param: paragraph_id"}
        if not image_path:
            return {"error": "missing param: image_path"}
        ph = self.client._resolve_paragraph(str(paragraph_id))
        self.client.insert_image_after(ph, str(image_path), wrap=str(wrap))
        affected = [ph.paragraph_id]
        if caption:
            self.client.insert_caption(ph, str(caption))
            affected.append("caption:" + str(caption)[:32])
        if doc_id:
            try:
                self.client.save_document(doc_id=str(doc_id))
            except Exception:
                logger.warning("保存文档失败: doc_id=%s", doc_id)
        return {"ok": True, "affected_paragraphs": affected}

    def _document_apply_format(self, params: Dict[str, Any]) -> Dict[str, Any]:
        paragraph_id = params.get("paragraph_id")
        if not paragraph_id:
            return {"error": "missing param: paragraph_id"}
        ph = self.client._resolve_paragraph(str(paragraph_id))
        font = params.get("font")
        size = params.get("size")
        bold = params.get("bold")
        italic = params.get("italic")
        line_spacing = params.get("line_spacing")
        first_line_indent = params.get("first_line_indent")
        alignment = params.get("alignment")
        if any(v is not None for v in (font, size, bold, italic)):
            self.client.apply_font(
                ph,
                font_name=font,
                size_pt=size,
                bold=bool(bold) if bold is not None else None,
                italic=bool(italic) if italic is not None else None,
            )
        if any(v is not None for v in (line_spacing, first_line_indent, alignment)):
            self.client.apply_paragraph_format(
                ph,
                line_spacing=line_spacing,
                first_line_indent=first_line_indent,
                alignment=alignment,
            )
        return {"ok": True, "paragraph_id": ph.paragraph_id}

    def _document_close(self, params: Dict[str, Any]) -> Dict[str, Any]:
        doc_id = params.get("doc_id")
        save = params.get("save", True)
        if doc_id:
            self.client.close_doc(str(doc_id), save=bool(save))
        else:
            self.client.close_document(save=bool(save))
        return {"ok": True}

    def _workflow_insert_image(self, params: Dict[str, Any]) -> Dict[str, Any]:
        wf = InsertImageWorkflow(client=self.client)
        result = wf.run(
            doc_path=params.get("doc_path", "") or "",
            heading_text=params.get("heading", "") or "",
            image_path=params.get("image_path", "") or "",
            caption=params.get("caption"),
            template_caption_style=params.get("template_caption_style"),
        )
        return _result_to_dict(result)

    def _workflow_apply_template(self, params: Dict[str, Any]) -> Dict[str, Any]:
        wf = ApplyTemplateWorkflow(client=self.client)
        specs = params.get("paragraph_specs", []) or []
        handles = []
        for spec in specs:
            if isinstance(spec, str):
                pid = spec
            elif isinstance(spec, dict):
                pid = spec.get("paragraph_id")
            else:
                pid = None
            if not pid:
                continue
            try:
                handles.append(self.client._resolve_paragraph(str(pid)))
            except Exception:
                logger.warning("解析段落句柄失败: %s", pid)
                continue
        result = wf.run(
            doc_path=params.get("doc_path", "") or "",
            paragraph_handles=handles,
            format_rules=params.get("format_rules", {}) or {},
        )
        return _result_to_dict(result)

    def _workflow_generate_skeleton(self, params: Dict[str, Any]) -> Dict[str, Any]:
        wf = GenerateSkeletonWorkflow(client=self.client)
        result = wf.run(
            output_path=params.get("output_path", "") or "",
            structure=params.get("structure", []) or [],
            format_rules=params.get("format_rules", {}) or {},
        )
        return _result_to_dict(result)

    # ------------------------------------------------------------------ 生命周期
    def get_port(self) -> int:
        """返回实际监听端口（启动前为请求端口，启动后为 OS 分配端口）。"""
        if self._httpd is not None:
            return int(self._httpd.server_address[1])
        return self._requested_port

    def start(self, block: bool = True, announce: bool = True) -> None:
        """启动 HTTP 服务。

        - ``block=True``：阻塞当前线程直到服务停止（``KeyboardInterrupt`` 退出）。
        - ``block=False``：在守护线程中启动，立即返回。
        - ``announce=True``：启动后向 stdout 打印 ``WPS_BRIDGE_PORT=<port>``。
        """
        if self._httpd is not None:
            return
        server = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # noqa: A002
                logger.debug("rpc %s - %s", self.address_string(), fmt % args)

            def do_POST(self):  # noqa: N802
                if self.path != "/rpc":
                    self._respond(404, {"error": "not found"})
                    return
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8") or "{}")
                    if not isinstance(payload, dict):
                        payload = {}
                except Exception:
                    self._respond(400, {"error": "invalid json"})
                    return
                method = payload.get("method")
                params = payload.get("params") or {}
                if not method or not isinstance(method, str):
                    self._respond(400, {"error": "missing method"})
                    return
                if not isinstance(params, dict):
                    params = {}
                result = server.dispatch(method, params)
                self._respond(200, result)

            def _respond(self, code: int, body: Dict[str, Any]) -> None:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self._httpd = ThreadingHTTPServer(
            (self.host, self._requested_port), _Handler
        )
        if announce:
            print(f"WPS_BRIDGE_PORT={self.get_port()}", flush=True)
        if block:
            try:
                self._httpd.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                self.stop()
        else:
            self._thread = threading.Thread(
                target=self._httpd.serve_forever, daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        """停止 HTTP 服务并清理线程。"""
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
            except Exception:
                pass
            try:
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
