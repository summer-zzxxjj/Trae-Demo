"""模板识别与格式复制引擎。

把"图片"或"样例文档"中的格式规则提取为结构化对象，并能把这些规则应用
到目标论文段落或生成新论文骨架。

主要组件：
  - :class:`FormatTemplate` 及其子规则：结构化格式 schema（schema.py）
  - :class:`ImageFormatRecognizer`：图片格式识别（image_recognizer.py）
  - :class:`DocxFormatParser`：.docx 样例文档格式解析（docx_parser.py）
  - :class:`TemplateMerger`：规则合并与冲突消解（merger.py）
  - :class:`TemplateApplier`：按模板应用格式到选区（applier.py）
  - :class:`SkeletonGenerator`：按模板生成新论文骨架（skeleton_generator.py）
  - :class:`TemplateEngineCore` / :func:`run_server`：RPC 暴露（rpc_server.py）
"""
from __future__ import annotations

# __version__ 必须在子模块 import 之前定义：rpc_server.py 等子模块在模块加载时
# 执行 ``from . import __version__``，若放在子模块 import 之后会触发循环导入。
__version__ = "0.1.0"

from .schema import (
    BodyRule,
    CaptionRule,
    FontRule,
    FormatTemplate,
    HeadingRule,
    PageRule,
    ParagraphRule,
    RecognizerError,
    TemplateEngineError,
    TemplateNotFoundError,
    UnsupportedFormatError,
)
from .image_recognizer import ImageFormatRecognizer
from .docx_parser import DocxFormatParser, parse_document_paragraphs, parse_styles_xml
from .merger import TemplateMerger
from .applier import TemplateApplier
from .skeleton_generator import SkeletonGenerator
from .rpc_server import TemplateEngineCore, create_server, run_server

__all__ = [
    "__version__",
    # schema
    "FontRule",
    "ParagraphRule",
    "HeadingRule",
    "BodyRule",
    "CaptionRule",
    "PageRule",
    "FormatTemplate",
    # exceptions
    "TemplateEngineError",
    "RecognizerError",
    "UnsupportedFormatError",
    "TemplateNotFoundError",
    # engine
    "ImageFormatRecognizer",
    "DocxFormatParser",
    "parse_styles_xml",
    "parse_document_paragraphs",
    "TemplateMerger",
    "TemplateApplier",
    "SkeletonGenerator",
    # rpc
    "TemplateEngineCore",
    "create_server",
    "run_server",
]
