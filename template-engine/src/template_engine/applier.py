"""按模板应用格式到选区（含预览确认）。

不直接 import wps-bridge 的 COM 依赖，而是接受 :class:`WpsComClient` 实例
（同进程注入；跨进程时由调用方通过 RPC 桥接）。

调用 wps_client 的：
  - :meth:`open_document` / :meth:`save_document`
  - :meth:`find_paragraph_by_heading`（按 paragraph_id 反查已注册句柄）
  - :meth:`apply_font` / :meth:`apply_paragraph_format` / :meth:`apply_style`

``preview`` 不实际修改文档，只返回"将要应用的规则"摘要；
``apply`` 实际落盘并返回 ``applied_count / failed / doc_id``。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from .schema import (
    FontRule,
    FormatTemplate,
    ParagraphRule,
)

logger = logging.getLogger(__name__)


class TemplateApplier:
    """按 :class:`FormatTemplate` 把格式应用到 WPS 文档段落。"""

    def __init__(self, wps_client: Any) -> None:
        """注入 :class:`WpsComClient` 实例。

        为避免硬依赖 wps-bridge 包导致无第三方包时 import 失败，
        此处不做静态类型校验，仅做 duck typing。
        """
        if wps_client is None:
            raise ValueError("wps_client 不能为空")
        self.wps_client = wps_client

    # ------------------------------------------------------------------ preview
    def preview(
        self,
        doc_path: str,
        paragraph_specs: List[Dict[str, Any]],
        template: FormatTemplate,
    ) -> Dict[str, Any]:
        """不实际修改文档，只返回"将要应用的规则"摘要。

        ``paragraph_specs`` 形如::

            [
                {"paragraph_id": "para_xxx", "level": 1},
                {"paragraph_id": "para_yyy", "level": 0},  # level=0 表示正文
                ...
            ]

        返回::

            {
                "doc_path": ...,
                "items": [
                    {
                        "paragraph_id": ...,
                        "level": ...,
                        "matched": True/False,
                        "will_apply_style": "Heading 1" / None,
                        "will_apply_font": {"font_name": ..., "size_pt": ..., ...},
                        "will_apply_paragraph": {"line_spacing": ..., ...},
                    },
                    ...
                ]
            }
        """
        items: List[Dict[str, Any]] = []
        for spec in paragraph_specs or []:
            pid = spec.get("paragraph_id")
            level = int(spec.get("level", 0) or 0)
            item: Dict[str, Any] = {
                "paragraph_id": pid,
                "level": level,
                "matched": False,
                "will_apply_style": None,
                "will_apply_font": None,
                "will_apply_paragraph": None,
            }
            rule = self._match_rule(template, level)
            if rule is not None:
                font_rule, para_rule, style_name = rule
                item["matched"] = True
                item["will_apply_style"] = style_name
                item["will_apply_font"] = font_rule.to_dict()
                item["will_apply_paragraph"] = para_rule.to_dict()
            items.append(item)
        return {"doc_path": doc_path, "items": items}

    # ------------------------------------------------------------------ apply
    def apply(
        self,
        doc_path: str,
        paragraph_specs: List[Dict[str, Any]],
        template: FormatTemplate,
        save: bool = True,
    ) -> Dict[str, Any]:
        """实际应用格式，返回 ``{"applied_count", "failed", "doc_id"}``。

        - 打开文档 → 遍历 paragraph_specs → 按 level 匹配 template.headings[level-1]
          或 template.body → 调用 wps_client.apply_font / apply_paragraph_format /
          apply_style
        - paragraph_specs 中的 ``paragraph_id`` 必须是 wps_client 已注册的句柄 ID
          （由调用方事先通过 ``find_paragraph_by_heading`` 等方法注册）
        """
        handle = self.wps_client.open_document(doc_path)
        doc_id = handle.doc_id

        applied_count = 0
        failed: List[Dict[str, Any]] = []

        for spec in paragraph_specs or []:
            pid = spec.get("paragraph_id")
            level = int(spec.get("level", 0) or 0)
            if not pid:
                failed.append({"paragraph_id": pid, "error": "missing paragraph_id"})
                continue

            try:
                ph = self.wps_client._resolve_paragraph(str(pid))
            except Exception as e:  # noqa: BLE001
                failed.append({"paragraph_id": pid, "error": str(e)})
                continue

            rule = self._match_rule(template, level)
            if rule is None:
                failed.append(
                    {
                        "paragraph_id": pid,
                        "error": f"no rule for level={level}",
                    }
                )
                continue

            font_rule, para_rule, style_name = rule
            try:
                if style_name:
                    try:
                        self.wps_client.apply_style(ph, style_name)
                    except Exception as e:  # noqa: BLE001
                        # 样式不存在等：记录但不中断
                        logger.warning("apply_style 失败: %s", e)

                self._apply_font(ph, font_rule)
                self._apply_paragraph(ph, para_rule)
                applied_count += 1
            except Exception as e:  # noqa: BLE001
                failed.append({"paragraph_id": pid, "error": str(e)})

        if save:
            try:
                self.wps_client.save_document(doc_id=doc_id)
            except Exception as e:  # noqa: BLE001
                logger.warning("save_document 失败: %s", e)
                failed.append({"error": f"save failed: {e}"})

        return {
            "applied_count": applied_count,
            "failed": failed,
            "doc_id": doc_id,
        }

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _match_rule(
        template: FormatTemplate, level: int
    ) -> Optional[tuple[FontRule, ParagraphRule, Optional[str]]]:
        """按 level 匹配模板规则。

        - ``level >= 1``: 取 template.headings[level-1]（按 level 字段查）
        - ``level == 0``: 取 template.body
        - 未匹配返回 None
        """
        if level >= 1:
            h = template.heading_for_level(level)
            if h is None:
                return None
            return h.font, h.paragraph, h.style_name
        if level == 0:
            return template.body.font, template.body.paragraph, template.body.style_name
        return None

    def _apply_font(self, paragraph_handle: Any, font_rule: FontRule) -> None:
        """仅应用非 None 字段。"""
        self.wps_client.apply_font(
            paragraph_handle,
            font_name=font_rule.font_name,
            size_pt=font_rule.size_pt,
            bold=font_rule.bold,
            italic=font_rule.italic,
        )

    def _apply_paragraph(
        self, paragraph_handle: Any, para_rule: ParagraphRule
    ) -> None:
        """仅应用非 None 字段。

        line_spacing 根据规则传倍数或磅值；wps_client.apply_paragraph_format
        内部对 < 5 视为倍数，否则视为磅值。
        """
        # 优先用磅值（first_line_indent_pt），无则由 chars 估算
        # （中文论文常用 2 字符 ≈ 24pt，按 size_pt 估算；这里交给上层处理，
        #  applier 只在 first_line_indent_pt 非 None 时传）
        self.wps_client.apply_paragraph_format(
            paragraph_handle,
            line_spacing=para_rule.line_spacing,
            first_line_indent=para_rule.first_line_indent_pt,
            alignment=para_rule.alignment,
        )
