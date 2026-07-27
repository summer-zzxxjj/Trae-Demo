"""wps-bridge 模块入口：启动 RPC 服务。

命令行用法::

    python -m wps_bridge [--port N] [--host HOST] [--log-level LEVEL]

``--port 0``（默认）表示让 OS 自动分配端口；启动后向 stdout 打印一行
``WPS_BRIDGE_PORT=<port>`` 供 Electron main.js 解析。
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import List, Optional

from .rpc_server import RpcServer


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="wps-bridge",
        description="WPS 桥接层 RPC 服务",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="监听端口（0=自动选择，默认 0）",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="监听地址（默认 127.0.0.1）",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="日志级别（默认 INFO）",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    server = RpcServer(host=args.host, port=args.port)
    server.start(block=True, announce=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
