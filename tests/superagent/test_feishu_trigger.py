import unittest

from superagent.sources.feishu_trigger import feishu_time, feishu_trigger, history_text, with_mention_names


class TestFeishuTrigger(unittest.TestCase):
    def test_feishu_time_formats(self):
        iso = feishu_time("1694433600000")
        self.assertTrue(iso.endswith("Z"))
        local = feishu_time("2026-09-11 12:00")
        self.assertIn("2026-09-11", local)

    def test_with_mention_names(self):
        text = with_mention_names("hello @_user_1", [{"key": "@_user_1", "name": "Alice"}])
        self.assertIn("@Alice", text)

    def test_feishu_trigger_skips_bot(self):
        event = {
            "message_id": "om_1",
            "chat_id": "oc_chat",
            "chat_type": "group",
            "sender_id": "bot_1",
            "sender_type": "bot",
            "content": "hi",
            "create_time": "1694433600000",
            "mentions": [],
        }
        self.assertIsNone(feishu_trigger(event, "bot_1", "app_1"))

    def test_feishu_trigger_user_message(self):
        event = {
            "message_id": "om_2",
            "chat_id": "oc_chat",
            "chat_type": "p2p",
            "sender_id": "ou_user",
            "sender_type": "user",
            "content": "help",
            "create_time": "1694433600000",
            "mentions": [],
        }
        trigger = feishu_trigger(event, "bot_1", "app_1")
        self.assertIsNotNone(trigger)
        self.assertEqual(trigger["addressed"], "direct")

    def test_history_text_json_body(self):
        body = {"body": {"content": '{"text": "hello"}'}}
        self.assertEqual(history_text(body), "hello")


if __name__ == "__main__":
    unittest.main()