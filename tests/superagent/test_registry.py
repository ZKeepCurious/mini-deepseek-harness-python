import asyncio
import unittest

from superagent.sources.registry import SourceRegistry


def probe_kind(schema):
    return {
        "kind": "probe",
        "health": [],
        "schema": schema,
        "fields": [],
    }


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


class TestSourceRegistry(unittest.TestCase):
    def test_instances_and_validate(self):
        def schema(config):
            interval = config.get("interval", 5)
            if interval < 1:
                raise ValueError("interval")
            return {"interval": interval}

        settings = {
            "sources": {
                "probe": {"enabled": False, "config": {"interval": 9}},
                "retired": {"enabled": True, "config": {"x": 1}},
            }
        }
        registry = SourceRegistry(lambda: settings)
        registry.register(probe_kind(schema))
        instances = registry.instances()
        self.assertEqual(instances[0]["kind"], "probe")
        self.assertFalse(instances[0]["enabled"])
        retired = next(item for item in instances if item["id"] == "retired")
        self.assertFalse(retired["installed"])
        validated = registry.validate("probe", {"enabled": True, "config": {}})
        self.assertEqual(validated["config"]["interval"], 5)
        with self.assertRaises(ValueError):
            registry.validate("probe", {"enabled": True, "config": {"interval": 0}})
        with self.assertRaises(RuntimeError):
            registry.validate("missing", {"enabled": True, "config": {}})

    def test_send_link_and_thread_context(self):
        registry = SourceRegistry(lambda: {"sources": {"probe": {"enabled": True, "config": {"interval": 7}}}})
        sent = []

        def send(_host, message):
            sent.append(message)
            return "sent"

        async def read(_commands, trigger, part, cursor, config):
            return {
                "messages": [{"id": "m1", "from": "u", "at": "1", "text": ""}],
                "body": {"page": cursor or "first"},
            }

        registry.register(
            {
                **probe_kind(lambda config: {"interval": config.get("interval", 5)}),
                "channel": {
                    "send": send,
                    "link": lambda address: {"url": f"https://probe/{address['room']}", "label": {"zh": "探针", "en": "Probe"}},
                },
                "threadContext": {
                    "messageId": lambda trigger: str(trigger.get("meta", {}).get("id")),
                    "read": read,
                },
            }
        )
        message = {
            "id": "r1",
            "channel": {"source": "probe", "thread": "probe:1", "address": {"room": "r"}},
            "text": "hi",
            "kind": "reply",
        }
        self.assertEqual(registry.send(message, {}), "sent")
        self.assertEqual(sent, [message])
        self.assertEqual(registry.send({**message, "channel": {**message["channel"], "source": "retired"}}, {}), "waiting")
        link = registry.link(message["channel"], {})
        self.assertEqual(link["url"], "https://probe/r")
        trigger = {"source": "probe", "meta": {"id": 9}}
        ctx = registry.thread_context(trigger)
        self.assertIsNotNone(ctx)
        payload = run(ctx["read"]({}, "thread", None))
        self.assertEqual(payload["body"]["page"], "first")


if __name__ == "__main__":
    unittest.main()