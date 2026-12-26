import asyncio
import unittest
from datetime import datetime

from superagent.sources.feishu_read import feishu_read, feishu_references, read_feishu, read_feishu_link
from tests.superagent.support.stub_feishu import StubLarkCommands


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


EVENT = {"triggerId": "source", "chatId": "oc_chat", "messageId": "om_source"}
SOURCE = {
    "message_id": "om_source",
    "chat_id": "oc_chat",
    "parent_id": "om_parent",
    "root_id": "om_root",
    "thread_id": "omt_thread",
}
MESSAGE = {
    "message_id": "om_root",
    "chat_id": "oc_chat",
    "msg_type": "merge_forward",
    "content": "<forwarded_messages>Earlier discussion ![Image](img_one)</forwarded_messages>",
    "sender": {"id": "ou_user", "name": "User", "sender_type": "user"},
    "create_time": "2026-09-11 12:00",
}


class TestFeishuRead(unittest.TestCase):
    def test_references(self):
        refs = feishu_references(EVENT)
        self.assertEqual(refs["thread"], "feishu/source/thread")

    def test_reads_root_without_thread_expansion(self):
        commands = StubLarkCommands()
        commands.enqueue({"items": [SOURCE]}, {"messages": [MESSAGE]})
        result = run(read_feishu(commands, EVENT, "feishu/source/root", 20))
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["message"]["content"], MESSAGE["content"])
        self.assertEqual(commands.lark_calls[1][0:4], ["im", "+messages-mget", "--message-ids", "om_root"])

    def test_thread_pagination_cursor(self):
        commands = StubLarkCommands()
        reply = {
            **MESSAGE,
            "message_id": "om_reply",
            "thread_id": "omt_thread",
            "updated": True,
            "update_time": "2026-09-11 12:01",
        }
        commands.enqueue(
            {"items": [SOURCE]},
            {
                "thread_id": "omt_thread",
                "has_more": True,
                "page_token": "a/b+next=",
                "messages": [reply],
            },
        )
        first = run(read_feishu(commands, EVENT, "feishu/source/thread", 2))
        self.assertEqual(first["next_resource"], "feishu/source/thread/a%2Fb%2Bnext%3D")
        commands.enqueue({"items": [SOURCE]}, {"thread_id": "omt_thread", "has_more": False, "messages": []})
        run(read_feishu(commands, EVENT, "feishu/source/thread/a%2Fb%2Bnext%3D", 2))
        self.assertIn("a/b+next=", commands.lark_calls[-1])

    def test_skips_unreadable_topic_messages(self):
        commands = StubLarkCommands()
        commands.enqueue(
            {"items": [SOURCE]},
            {
                "thread_id": "omt_thread",
                "has_more": False,
                "messages": [
                    {**MESSAGE, "message_id": "om_reply", "thread_id": "omt_thread"},
                    {**MESSAGE, "message_id": "om_odd", "sender": {"sender_type": "app"}},
                ],
            },
        )
        page = run(read_feishu(commands, EVENT, "feishu/source/thread", 20))
        self.assertEqual(page.get("skipped"), 1)
        self.assertEqual(page["messages"][0]["message_id"], "om_reply")

    def test_rejects_bad_paths(self):
        commands = StubLarkCommands()
        with self.assertRaises(RuntimeError):
            run(read_feishu(commands, EVENT, "feishu/other/thread", 20))
        with self.assertRaises(RuntimeError):
            run(read_feishu(commands, EVENT, "feishu/source/root/cursor", 20))
        self.assertEqual(commands.lark_calls, [])
        commands.enqueue({"items": []})
        with self.assertRaises(RuntimeError):
            run(read_feishu(commands, EVENT, "feishu/source/message", 20))
        commands.enqueue({"items": [{**SOURCE, "chat_id": "oc_elsewhere"}]})
        with self.assertRaises(RuntimeError):
            run(read_feishu(commands, EVENT, "feishu/source/root", 20))

    def test_no_thread_and_deleted(self):
        commands = StubLarkCommands()
        commands.enqueue({"items": [{"message_id": "om_source", "chat_id": "oc_chat"}]})
        result = run(read_feishu(commands, EVENT, "feishu/source/thread", 20))
        self.assertEqual(result["status"], "no_thread")
        commands.lark_responses.clear()
        commands.enqueue({"items": [{"message_id": "om_source", "chat_id": "oc_chat"}]})
        parent = run(read_feishu(commands, EVENT, "feishu/source/parent", 20))
        self.assertEqual(parent["status"], "no_parent")
        commands.enqueue({"items": [SOURCE]}, {"messages": [{**MESSAGE, "deleted": True}]})
        deleted = run(read_feishu(commands, EVENT, "feishu/source/root", 20))
        self.assertEqual(deleted["status"], "deleted")

    def test_read_link(self):
        commands = StubLarkCommands()
        linked = {
            "message_id": "om_source",
            "chat_id": "oc_chat",
            "message_app_link": "https://applink.feishu.cn/client/message/link/open?token=source",
        }
        commands.enqueue({"messages": [linked]})
        self.assertEqual(run(read_feishu_link(commands, EVENT)), linked["message_app_link"])

    def test_feishu_read_model_messages(self):
        commands = StubLarkCommands()
        commands.enqueue(
            {"items": [SOURCE]},
            {
                "thread_id": "omt_thread",
                "has_more": False,
                "messages": [
                    {
                        **MESSAGE,
                        "message_id": "om_reply",
                        "thread_id": "omt_thread",
                        "parent_id": "om_root",
                        "message_app_link": "https://applink.feishu.cn/x",
                    },
                    {
                        **MESSAGE,
                        "message_id": "om_bot",
                        "sender": {"id": "cli_bot", "name": "Bot", "sender_type": "app"},
                    },
                ],
            },
        )
        result = run(feishu_read(commands, EVENT, "feishu/source/thread", 20))
        at = datetime.fromisoformat("2026-09-11T12:00:00+00:00").isoformat().replace("+00:00", "Z")
        self.assertEqual(
            result["messages"][0],
            {
                "id": "om_reply",
                "from": "User",
                "at": at,
                "text": MESSAGE["content"],
                "reply_to": "om_root",
                "url": "https://applink.feishu.cn/x",
            },
        )
        self.assertTrue(result["messages"][1].get("bot"))


if __name__ == "__main__":
    unittest.main()