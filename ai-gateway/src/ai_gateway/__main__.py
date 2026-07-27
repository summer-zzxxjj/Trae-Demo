"""ai-gateway 模块入口：解析命令行参数并启动 RPC 服务。"""
from __future__ import annotations

import argparse
import os


def _find_defaults() -> str | None:
    """查找默认 providers 配置 JSON 路径。

    优先级：环境变量 ``AI_GATEWAY_DEFAULTS`` > 当前工作目录下的
    ``config/defaults/models.json`` > 相对于本包向上回溯到仓库根的
    ``config/defaults/models.json``。
    """
    candidates: list[str] = []
    env_path = os.environ.get("AI_GATEWAY_DEFAULTS")
    if env_path:
        candidates.append(env_path)
    candidates.append(os.path.join(os.getcwd(), "config", "defaults", "models.json"))
    pkg_dir = os.path.dirname(os.path.abspath(__file__))
    # pkg_dir = <repo>/ai-gateway/src/ai_gateway，向上 3 层到 <repo>
    candidates.append(
        os.path.normpath(
            os.path.join(pkg_dir, "..", "..", "..", "config", "defaults", "models.json")
        )
    )
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="ai-gateway RPC server")
    parser.add_argument(
        "--port", type=int, default=0, help="监听端口（默认 0=随机端口）"
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）"
    )
    parser.add_argument(
        "--defaults",
        default=None,
        help="默认 providers 配置 JSON 路径（不传则自动查找 config/defaults/models.json）",
    )
    args = parser.parse_args()

    # 延迟导入，避免 __main__ 被 import 时拉起 rpc_server 依赖
    from .rpc_server import GatewayCore, load_defaults, run_server

    core = GatewayCore()
    defaults_path = args.defaults or _find_defaults()
    if defaults_path:
        load_defaults(core, defaults_path)
    run_server(core, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
