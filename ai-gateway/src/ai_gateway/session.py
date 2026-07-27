"""会话管理、上下文裁剪、模型热切换。

纯内存存储（dict + threading.Lock），无数据库依赖。
token 估算用简单公式：中文 1 字 ≈ 1.5 token，英文 4 字符 ≈ 1 token。
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .providers.base import ChatMessage


def estimate_tokens(text: str) -> int:
    """简单 token 估算：中文 1 字 ≈ 1.5 token，英文 4 字符 ≈ 1 token。"""
    if not text:
        return 0
    chinese_count = 0
    other_chars: List[str] = []
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            chinese_count += 1
        else:
            other_chars.append(ch)
    other_text = "".join(other_chars)
    english_tokens = len(other_text) / 4
    return int(chinese_count * 1.5 + english_tokens)


def _message_tokens(msg: ChatMessage) -> int:
    """单条消息 token 估算（含角色开销与图片粗估）。"""
    overhead = 4  # role / 结构开销
    if isinstance(msg.content, str):
        return estimate_tokens(msg.content) + overhead
    total = overhead
    for part in msg.content:
        if isinstance(part, dict):
            ptype = part.get("type")
            if ptype == "text":
                total += estimate_tokens(part.get("text", "")) + 4
            elif ptype == "image_url":
                total += 1000  # 图片 token 粗估
    return total


@dataclass
class Session:
    """单次会话状态。"""

    id: str
    messages: List[ChatMessage] = field(default_factory=list)
    current_provider: str = ""
    current_model: str = ""
    created_at: float = field(default_factory=time.time)
    max_context_tokens: int = 32000


class SessionManager:
    """会话管理器：创建 / 取回 / 加消息 / 裁剪 / 热切换 / 列举 / 删除。

    线程安全（threading.Lock），内存存储。
    """

    def __init__(self) -> None:
        self._sessions: Dict[str, Session] = {}
        self._lock = threading.Lock()

    def create_session(
        self,
        default_provider: str,
        default_model: str,
        max_context_tokens: int = 32000,
    ) -> Session:
        sid = uuid.uuid4().hex
        session = Session(
            id=sid,
            current_provider=default_provider,
            current_model=default_model,
            max_context_tokens=max_context_tokens,
        )
        with self._lock:
            self._sessions[sid] = session
        return session

    def get_session(self, session_id: str) -> Optional[Session]:
        with self._lock:
            return self._sessions.get(session_id)

    def add_message(self, session_id: str, message: ChatMessage) -> None:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise KeyError(f"Session not found: {session_id}")
            session.messages.append(message)

    def trim_context(self, session_id: str) -> None:
        """当 messages 总 token 超过 max_context_tokens 时裁剪。

        策略：保留全部 system 消息 + 最近若干轮（从尾部回填直到预算耗尽），
        并丢弃被截断处孤立的 assistant 消息。
        """
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise KeyError(f"Session not found: {session_id}")
            self._trim_locked(session)

    @staticmethod
    def _trim_locked(session: Session) -> None:
        messages = session.messages
        if not messages:
            return
        total = sum(_message_tokens(m) for m in messages)
        if total <= session.max_context_tokens:
            return
        system_msgs = [m for m in messages if m.role == "system"]
        non_system = [m for m in messages if m.role != "system"]
        kept: List[ChatMessage] = []
        kept_tokens = sum(_message_tokens(m) for m in system_msgs)
        for m in reversed(non_system):
            t = _message_tokens(m)
            if kept_tokens + t > session.max_context_tokens and kept:
                break
            kept.insert(0, m)
            kept_tokens += t
        # 丢弃被截断处孤立的 assistant 消息（无对应 user 上下文）
        while kept and kept[0].role == "assistant":
            kept.pop(0)
        session.messages = system_msgs + kept

    def switch_model(
        self, session_id: str, provider_name: str, model_id: str
    ) -> None:
        """热切换模型，不丢失历史消息。"""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise KeyError(f"Session not found: {session_id}")
            session.current_provider = provider_name
            session.current_model = model_id

    def list_sessions(self) -> List[Session]:
        with self._lock:
            return list(self._sessions.values())

    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None
