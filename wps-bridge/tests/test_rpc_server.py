"""wps-bridge RPC server 占位测试（仅依赖 unittest，不依赖 pytest）。

覆盖：
- ``ping`` 返回正确版本号
- 未知方法返回错误
- HTTP 端到端 ping / 未知方法（不触发 COM 调用，可在任意平台运行）
"""

from __future__ import annotations

import json
import os
import sys
import unittest
import urllib.request

# 允许在未安装包的情况下从 src layout 直接运行
_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from wps_bridge.rpc_server import RpcServer  # noqa: E402


class DispatchTests(unittest.TestCase):
    """直接测 dispatch 方法（不启动 HTTP，跨平台可用）。"""

    def setUp(self) -> None:
        self.server = RpcServer()

    def test_ping_returns_ok_with_version(self) -> None:
        result = self.server.dispatch("ping", {})
        self.assertTrue(result.get("ok"))
        self.assertEqual(result.get("version"), "0.1.0")

    def test_unknown_method_returns_error(self) -> None:
        result = self.server.dispatch("does.not.exist", {})
        self.assertIn("error", result)
        self.assertIn("unknown method", result["error"])

    def test_unknown_method_message_contains_method_name(self) -> None:
        result = self.server.dispatch("nope.nope", {})
        self.assertIn("nope.nope", result["error"])

    def test_document_open_missing_path(self) -> None:
        result = self.server.dispatch("document.open", {})
        self.assertIn("error", result)
        self.assertIn("path", result["error"])


class HttpEndToEndTests(unittest.TestCase):
    """端到端 HTTP 测试（仅 ping / 未知方法，不触发 COM）。"""

    def setUp(self) -> None:
        self.server = RpcServer(host="127.0.0.1", port=0)
        self.server.start(block=False, announce=False)
        self.base_url = f"http://127.0.0.1:{self.server.get_port()}/rpc"

    def tearDown(self) -> None:
        self.server.stop()

    def _post(self, body: dict) -> dict:
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            self.base_url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def test_http_ping(self) -> None:
        result = self._post({"method": "ping", "params": {}})
        self.assertTrue(result.get("ok"))
        self.assertEqual(result.get("version"), "0.1.0")

    def test_http_unknown_method(self) -> None:
        result = self._post({"method": "nope", "params": {}})
        self.assertIn("error", result)

    def test_http_missing_method(self) -> None:
        import urllib.error

        data = json.dumps({}).encode("utf-8")
        req = urllib.request.Request(
            self.base_url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        # 缺少 method 时服务端返回 400，urllib 会抛 HTTPError
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
