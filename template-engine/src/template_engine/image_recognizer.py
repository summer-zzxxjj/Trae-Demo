"""图片格式识别：视觉模型 Prompt 工程 → 结构化格式规则。

不直接调用 ai-gateway RPC，而是同进程 import
``ai_gateway.providers.base.BaseProvider``，把图片喂给视觉模型，
要求模型输出严格 JSON（字段名与 :mod:`template_engine.schema` 对齐），
解析后构造 :class:`FormatTemplate`（``source_type="image"``）。

Prompt 工程要点：
  - system prompt 明确五部分输出（headings[] / body / caption / page / metadata）
  - 附带中文示例 JSON 模板，降低模型格式漂移
  - user message 含 image_url（data URL 或 file path，由 Provider 决定如何处理）
  - 解析失败抛 :class:`RecognizerError`，``raw_response`` 保留原始返回便于调试
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from .schema import (
    BodyRule,
    CaptionRule,
    FontRule,
    FormatTemplate,
    HeadingRule,
    PageRule,
    ParagraphRule,
    RecognizerError,
    _new_id,
)

logger = logging.getLogger(__name__)

# ai-gateway 同进程依赖；缺失时仍可 import 本模块（运行时调用 chat 才报错）
try:  # pragma: no cover - 依赖可选
    from ai_gateway.providers.base import (  # type: ignore[import-not-found]
        BaseProvider,
        ChatMessage,
        ChatRequest,
    )

    _AI_GATEWAY_AVAILABLE = True
except ImportError:  # pragma: no cover - 测试 / 离线环境
    BaseProvider = None  # type: ignore[assignment]
    ChatMessage = None  # type: ignore[assignment]
    ChatRequest = None  # type: ignore[assignment]
    _AI_GATEWAY_AVAILABLE = False


# ---------------------------------------------------------------------------
# Prompt 模板
# ---------------------------------------------------------------------------
_SYSTEM_PROMPT = """你是一名论文格式识别专家。给定一张论文模板/样张图片，请从中识别格式规则并以**严格 JSON** 输出，不要任何额外说明文字、不要 markdown 代码块包裹。

输出 JSON 必须包含以下五个顶层字段：
1. "headings": 数组，每个元素描述一级标题（至少识别 Heading 1~3，能识别更多层级更好）
2. "body": 对象，正文段落格式
3. "caption": 对象，图/表题注格式
4. "page": 对象，页面边距与纸张大小
5. "metadata": 对象，论文元信息（学校名、专业等，能识别则填，无法识别则留空对象）

字段名严格使用以下 schema（None 用 null 表示）：

{
  "headings": [
    {
      "level": 1,
      "text_pattern": "第\\d+章",
      "font": {"font_name": "黑体", "size_pt": 16.0, "bold": true, "italic": false, "color": null},
      "paragraph": {
        "line_spacing": 1.5,
        "line_spacing_rule": "multiple",
        "first_line_indent_chars": null,
        "first_line_indent_pt": null,
        "alignment": 1,
        "space_before_pt": 24.0,
        "space_after_pt": 18.0
      },
      "style_name": null
    }
  ],
  "body": {
    "font": {"font_name": "宋体", "size_pt": 12.0, "bold": false, "italic": false, "color": null},
    "paragraph": {
      "line_spacing": 1.5,
      "line_spacing_rule": "multiple",
      "first_line_indent_chars": 2.0,
      "first_line_indent_pt": null,
      "alignment": 3,
      "space_before_pt": 0.0,
      "space_after_pt": 0.0
    },
    "style_name": null
  },
  "caption": {
    "font": {"font_name": "宋体", "size_pt": 10.5, "bold": false, "italic": false, "color": null},
    "paragraph": {
      "line_spacing": 1.5,
      "line_spacing_rule": "multiple",
      "first_line_indent_chars": null,
      "first_line_indent_pt": null,
      "alignment": 1,
      "space_before_pt": null,
      "space_after_pt": null
    },
    "label_pattern": "图 {chapter}-{seq}"
  },
  "page": {
    "margin_top_cm": 2.54,
    "margin_bottom_cm": 2.54,
    "margin_left_cm": 3.17,
    "margin_right_cm": 3.17,
    "page_size": "A4"
  },
  "metadata": {
    "school": "辽宁大学",
    "major": null,
    "degree": "本科"
  }
}

约束：
- alignment: 0=左 / 1=居中 / 2=右 / 3=两端对齐
- line_spacing_rule: "multiple"=倍数 / "exact"=固定磅值 / "atLeast"=最小磅值
- 字号以"磅(pt)"为单位（小四=12.0，五号=10.5，四号=14.0，三号=16.0，小二=18.0，二号=22.0）
- 凡图片中无法确定的字段一律填 null，不要瞎猜
- 输出**只能是 JSON 对象本身**，不要前后缀、不要 ```json 代码块
"""


_USER_PROMPT_TEMPLATE = """请识别这张论文模板图片中的格式规则，按系统提示中的 JSON schema 严格输出。

附加提示（可选）：
{hints}

图片："""


def _build_hints_text(hints: Optional[Dict[str, Any]]) -> str:
    if not hints:
        return "（无）"
    try:
        return json.dumps(hints, ensure_ascii=False, indent=2)
    except Exception:
        return str(hints)


def _image_to_data_url(image_path: str) -> str:
    """把本地图片转为 data URL（base64）。

    Provider 实现可能直接接受 file:// 路径，但 data URL 更通用。
    """
    ext = os.path.splitext(image_path)[1].lower().lstrip(".")
    mime = {
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "webp": "image/webp",
        "bmp": "image/bmp",
    }.get(ext, "image/png")
    with open(image_path, "rb") as f:
        data = f.read()
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}"


_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def _extract_json(content: str) -> str:
    """从模型返回中提取 JSON 文本。

    模型偶尔会无视"不要 markdown 代码块"的指令，包裹 ```json ... ```，
    这里做兜底剥离。剥离后再次校验是否是合法 JSON 由调用方负责。
    """
    if not content:
        return ""
    s = content.strip()
    # 1. 优先尝试整个 strip 后的内容
    # 2. 尝试剥离 ```json ... ```
    m = _JSON_BLOCK_RE.search(s)
    if m:
        return m.group(1).strip()
    # 3. 尝试截取第一个 { 到最后一个 }
    first = s.find("{")
    last = s.rfind("}")
    if first != -1 and last != -1 and last > first:
        return s[first : last + 1]
    return s


def _coerce_heading_list(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, list):
        return [r for r in raw if isinstance(r, dict)]
    return []


class ImageFormatRecognizer:
    """图片格式识别器。

    通过注入的 :class:`BaseProvider` 调用视觉模型，把图片转为
    :class:`FormatTemplate`。
    """

    def __init__(self, ai_provider: Any, model_id: str) -> None:
        """注入 ai-gateway 的 Provider 实例与具体模型 ID。

        ``ai_provider`` 类型为 :class:`BaseProvider`，但为避免硬依赖
        ai-gateway 包导致无第三方包时 import 失败，这里不做静态类型校验。
        """
        if not _AI_GATEWAY_AVAILABLE:
            raise RuntimeError(
                "ai_gateway 包未安装，无法使用 ImageFormatRecognizer。"
                "请确保 ai-gateway 模块在 PYTHONPATH 中。"
            )
        if ai_provider is None:
            raise ValueError("ai_provider 不能为空")
        if not model_id:
            raise ValueError("model_id 不能为空")
        self.ai_provider = ai_provider
        self.model_id = model_id

    # ------------------------------------------------------------------ public
    def recognize(
        self,
        image_path: str,
        hints: Optional[Dict[str, Any]] = None,
        name: Optional[str] = None,
    ) -> FormatTemplate:
        """识别图片中的格式规则，返回 :class:`FormatTemplate`。

        - ``image_path``: 本地图片路径；内部转为 data URL 喂给视觉模型
        - ``hints``: 附加提示（如已知的学校名），将拼到 user prompt
        - ``name``: 模板名称；不传则用图片文件名

        解析失败抛 :class:`RecognizerError`，``raw_response`` 保留模型原始返回。
        """
        if not image_path or not os.path.exists(image_path):
            raise RecognizerError(f"image not found: {image_path}")

        try:
            image_url = _image_to_data_url(image_path)
        except Exception as e:  # noqa: BLE001
            raise RecognizerError(f"read image failed: {e}") from e

        user_text = _USER_PROMPT_TEMPLATE.format(hints=_build_hints_text(hints))
        messages = [
            ChatMessage(role="system", content=_SYSTEM_PROMPT),
            ChatMessage(
                role="user",
                content=[
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ],
            ),
        ]
        request = ChatRequest(
            messages=messages,
            model=self.model_id,
            temperature=0.1,  # 格式识别要稳定，温度调低
            enable_vision=True,
        )

        try:
            resp = self.ai_provider.chat(request)
        except Exception as e:  # noqa: BLE001
            raise RecognizerError(f"provider chat failed: {e}") from e

        raw = resp.content or ""
        data = self._parse_json(raw)
        template = self._build_template(data, image_path=image_path, name=name)
        return template

    # ------------------------------------------------------------------ 内部
    def _parse_json(self, raw: str) -> Dict[str, Any]:
        """解析模型返回的 JSON，失败抛 :class:`RecognizerError`。"""
        text = _extract_json(raw)
        if not text:
            raise RecognizerError("empty response from model", raw_response=raw)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise RecognizerError(f"invalid JSON: {e}", raw_response=raw) from e
        if not isinstance(data, dict):
            raise RecognizerError(
                f"expected JSON object, got {type(data).__name__}",
                raw_response=raw,
            )
        return data

    def _build_template(
        self,
        data: Dict[str, Any],
        image_path: str,
        name: Optional[str] = None,
    ) -> FormatTemplate:
        """把解析后的 dict 构造为 :class:`FormatTemplate`。"""
        headings_raw = _coerce_heading_list(data.get("headings"))
        headings: List[HeadingRule] = []
        for h in headings_raw:
            try:
                level = int(h.get("level", 1))
            except (TypeError, ValueError):
                continue
            if level < 1:
                continue
            headings.append(
                HeadingRule(
                    level=level,
                    text_pattern=h.get("text_pattern"),
                    font=FontRule.from_dict(h.get("font")),
                    paragraph=ParagraphRule.from_dict(h.get("paragraph")),
                    style_name=h.get("style_name"),
                )
            )
        headings.sort(key=lambda x: x.level)

        body = BodyRule.from_dict(data.get("body"))
        caption = CaptionRule.from_dict(data.get("caption"))
        page = PageRule.from_dict(data.get("page"))

        metadata = data.get("metadata") or {}
        if not isinstance(metadata, dict):
            metadata = {}
        metadata = dict(metadata)
        metadata.setdefault("source_image", image_path)

        tpl_name = name or os.path.splitext(os.path.basename(image_path))[0]
        return FormatTemplate(
            id=_new_id("tpl"),
            name=tpl_name,
            source_type="image",
            headings=headings,
            body=body,
            caption=caption,
            page=page,
            metadata=metadata,
        )
