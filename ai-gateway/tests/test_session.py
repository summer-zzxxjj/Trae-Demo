import os
import sys
import unittest

# src-layout: 将 src 加入 sys.path，便于不安装即可运行测试
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ai_gateway.providers.base import ChatMessage  # noqa: E402
from ai_gateway.session import SessionManager, estimate_tokens  # noqa: E402


class TestEstimateTokens(unittest.TestCase):
    def test_chinese(self):
        # 4 个中文字符 -> 4 * 1.5 = 6
        self.assertEqual(estimate_tokens("你好世界"), 6)

    def test_english(self):
        # 12 个 ASCII 字符 -> 12 / 4 = 3
        self.assertEqual(estimate_tokens("hello world!"), 3)

    def test_mixed(self):
        # 中文 2 字 = 3，英文 5 字符 = 1.25 -> 合计 4.25 -> int = 4
        self.assertEqual(estimate_tokens("你好world"), 4)

    def test_empty(self):
        self.assertEqual(estimate_tokens(""), 0)


class TestSessionManager(unittest.TestCase):
    def setUp(self):
        self.mgr = SessionManager()

    def test_create_and_get(self):
        s = self.mgr.create_session("deepseek", "deepseek-chat")
        self.assertEqual(s.current_provider, "deepseek")
        self.assertEqual(s.current_model, "deepseek-chat")
        self.assertIs(self.mgr.get_session(s.id), s)
        self.assertIsNone(self.mgr.get_session("nope"))

    def test_add_message_list_delete(self):
        s = self.mgr.create_session("p", "m")
        self.mgr.add_message(s.id, ChatMessage(role="user", content="hi"))
        self.assertEqual(len(self.mgr.get_session(s.id).messages), 1)
        self.assertEqual(len(self.mgr.list_sessions()), 1)
        self.assertTrue(self.mgr.delete_session(s.id))
        self.assertIsNone(self.mgr.get_session(s.id))
        self.assertFalse(self.mgr.delete_session(s.id))

    def test_switch_model_keeps_history(self):
        s = self.mgr.create_session("p1", "m1")
        self.mgr.add_message(s.id, ChatMessage(role="user", content="hi"))
        self.mgr.switch_model(s.id, "p2", "m2")
        s2 = self.mgr.get_session(s.id)
        self.assertEqual(s2.current_provider, "p2")
        self.assertEqual(s2.current_model, "m2")
        # 历史不丢失
        self.assertEqual(len(s2.messages), 1)

    def test_trim_noop_when_under_limit(self):
        s = self.mgr.create_session("p", "m", max_context_tokens=100000)
        self.mgr.add_message(s.id, ChatMessage(role="user", content="hi"))
        self.mgr.trim_context(s.id)
        self.assertEqual(len(self.mgr.get_session(s.id).messages), 1)

    def test_trim_keeps_system_and_recent(self):
        s = self.mgr.create_session("p", "m", max_context_tokens=60)
        # system ~ 4 中文字 = 6 + 4 = 10 token
        self.mgr.add_message(s.id, ChatMessage(role="system", content="你是助手"))
        for i in range(10):
            # 每条 ~ 8 中文字 = 12 + 4 = 16 token
            self.mgr.add_message(
                s.id, ChatMessage(role="user", content="问题内容内容内容内容")
            )
            self.mgr.add_message(
                s.id, ChatMessage(role="assistant", content="回答内容内容内容内容")
            )
        self.mgr.trim_context(s.id)
        msgs = self.mgr.get_session(s.id).messages
        # system 始终保留
        self.assertEqual(msgs[0].role, "system")
        # 至少保留 system + 1 条
        self.assertGreaterEqual(len(msgs), 2)
        # 总数从 21 缩减
        self.assertLess(len(msgs), 21)
        # 不应以孤立的 assistant 开头
        self.assertNotEqual(msgs[1].role, "assistant")

    def test_trim_always_keeps_system_even_when_over_budget(self):
        s = self.mgr.create_session("p", "m", max_context_tokens=30)
        # system 单独即超预算：80 中文字 = 120 + 4 = 124 token
        self.mgr.add_message(
            s.id, ChatMessage(role="system", content="你是助手" * 20)
        )
        self.mgr.add_message(s.id, ChatMessage(role="user", content="hi"))
        self.mgr.trim_context(s.id)
        msgs = self.mgr.get_session(s.id).messages
        self.assertEqual(msgs[0].role, "system")
        self.assertGreaterEqual(len(msgs), 2)

    def test_add_message_unknown_session_raises(self):
        with self.assertRaises(KeyError):
            self.mgr.add_message("nope", ChatMessage(role="user", content="x"))


if __name__ == "__main__":
    unittest.main()
