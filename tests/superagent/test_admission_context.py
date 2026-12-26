import asyncio
import unittest

from superagent.sources.admission_context import admission_context, thread_window
from tests.superagent.support.stub_github import StubGithubCommands


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def message(index: int) -> dict:
    return {"id": f"om_{index}", "from": "ou_user", "at": str(index), "text": f"Message {index}"}


class TestAdmissionContext(unittest.TestCase):
    def test_thread_window_neighbors_and_gaps(self):
        messages = [message(i) for i in range(40)]
        result = thread_window(messages, "om_25")
        positions = [entry["position"] for entry in result["entries"]]
        self.assertEqual(positions, [1, 2, 3, 4, 5, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31])
        self.assertEqual(result["entries"][5]["omitted_before"], 15)
        self.assertEqual(result["omitted_after"], 9)
        self.assertTrue(result["source_found"])

    def test_overlap_and_absent_source(self):
        messages = [message(i) for i in range(12)]
        positions = [entry["position"] for entry in thread_window(messages, "om_3")["entries"]]
        self.assertEqual(positions, [1, 2, 3, 4, 5, 6, 7, 8, 9])
        absent = thread_window(messages, "om_absent")
        self.assertFalse(absent["source_found"])
        self.assertEqual(absent["loaded_messages"], 12)
        self.assertEqual(absent["omitted_after"], 7)

    def test_admission_context_pagination_limit(self):
        commands = StubGithubCommands()
        reads: list[tuple] = []

        async def read(_commands, part, cursor):
            reads.append((part, cursor))
            if cursor is None:
                return {"messages": [message(0), message(1)], "next": "next", "status": "chat_neighbours"}
            return {"messages": [message(2)], "next": None}

        context = {"messageId": "om_9", "read": read}
        result = run(admission_context(context, commands, 1))
        self.assertFalse(result["complete"])
        self.assertEqual(result["next"], "next")
        self.assertFalse(result["window"]["source_found"])

    def test_repeated_cursor_raises(self):
        async def read(_commands, part, cursor):
            return {"messages": [], "next": "same"}

        context = {"messageId": "x", "read": read}
        with self.assertRaises(RuntimeError):
            run(admission_context(context, StubGithubCommands(), 3))


if __name__ == "__main__":
    unittest.main()