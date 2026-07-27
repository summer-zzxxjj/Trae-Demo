"""template-engine 模块入口。

命令行用法::

    # 启动 RPC 服务（默认 0=自动端口，启动后打印 TEMPLATE_ENGINE_PORT=<port>）
    python -m template_engine [--port N] [--host HOST] [--log-level LEVEL]

    # 直接调用（便于调试，不走 HTTP）
    python -m template_engine --recognize <image> [--provider <name>] [--model <id>]
    python -m template_engine --parse <docx>
    python -m template_engine --merge <img_id> <docx_id>   # 仅占位：CLI 不持久化模板，
                                                            # 实际合并需通过 RPC / API 调用

注意：``--recognize`` 需要预先通过环境变量配置 Provider（API Key 等），
且依赖 ai-gateway 包；``--parse`` 仅依赖标准库，可离线运行。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from typing import List, Optional


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="template-engine",
        description="模板识别与格式复制引擎 RPC 服务 / 命令行工具",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="RPC 监听端口（0=自动选择，默认 0）",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="RPC 监听地址（默认 127.0.0.1）",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="日志级别（默认 INFO）",
    )
    parser.add_argument(
        "--recognize",
        metavar="IMAGE",
        default=None,
        help="直接识别图片格式（不走 RPC），输出 JSON",
    )
    parser.add_argument(
        "--parse",
        metavar="DOCX",
        default=None,
        help="直接解析 .docx 样例文档格式（不走 RPC），输出 JSON",
    )
    parser.add_argument(
        "--merge",
        nargs=2,
        metavar=("IMG_JSON", "DOCX_JSON"),
        default=None,
        help="合并两个已导出的模板 JSON（图片模板 + docx 模板），输出合并后 JSON",
    )
    parser.add_argument(
        "--provider",
        default=None,
        help="--recognize 模式下使用的 Provider 名称（默认 deepseek）",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="--recognize 模式下使用的模型 ID（默认 deepseek-vision）",
    )
    parser.add_argument(
        "--name",
        default=None,
        help="模板名称（可选）",
    )
    parser.add_argument(
        "--output",
        "-o",
        default=None,
        help="输出 JSON 文件路径（不传则打印到 stdout）",
    )
    return parser


def _emit(result: dict, output: Optional[str]) -> int:
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"已写入: {output}", file=sys.stderr)
    else:
        print(text)
    return 0


def _run_recognize(args: argparse.Namespace) -> int:
    from .image_recognizer import ImageFormatRecognizer
    from .rpc_server import TemplateEngineCore

    provider_name = args.provider or "deepseek"
    model_id = args.model or os.environ.get("TEMPLATE_ENGINE_MODEL", "deepseek-vision")

    # 自动从环境变量构造 Provider 配置
    api_key = os.environ.get("TEMPLATE_ENGINE_API_KEY", "")
    base_url = os.environ.get(
        "TEMPLATE_ENGINE_BASE_URL", "https://api.deepseek.com/v1"
    )
    core = TemplateEngineCore()
    core.register_provider(
        provider_name,
        "deepseek",
        {"api_key": api_key, "base_url": base_url},
    )
    provider = core._providers[provider_name]
    recognizer = ImageFormatRecognizer(provider, model_id)
    template = recognizer.recognize(args.recognize, name=args.name)
    return _emit(template.to_dict(), args.output)


def _run_parse(args: argparse.Namespace) -> int:
    from .docx_parser import DocxFormatParser

    parser_obj = DocxFormatParser()
    template = parser_obj.parse(args.parse, name=args.name)
    return _emit(template.to_dict(), args.output)


def _run_merge(args: argparse.Namespace) -> int:
    from .merger import TemplateMerger
    from .schema import FormatTemplate

    img_json, docx_json = args.merge
    with open(img_json, "r", encoding="utf-8") as f:
        img_data = json.load(f)
    with open(docx_json, "r", encoding="utf-8") as f:
        docx_data = json.load(f)
    img_tpl = FormatTemplate.from_dict(img_data)
    docx_tpl = FormatTemplate.from_dict(docx_data)
    merger = TemplateMerger()
    merged = merger.merge(img_tpl, docx_tpl, name=args.name)
    return _emit(merged.to_dict(), args.output)


def _run_server(args: argparse.Namespace) -> int:
    from .rpc_server import TemplateEngineCore, run_server

    core = TemplateEngineCore()
    run_server(core, host=args.host, port=args.port)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    # 命令行子命令优先；都没有则启动 RPC 服务
    if args.recognize:
        return _run_recognize(args)
    if args.parse:
        return _run_parse(args)
    if args.merge:
        return _run_merge(args)
    return _run_server(args)


if __name__ == "__main__":
    sys.exit(main())
