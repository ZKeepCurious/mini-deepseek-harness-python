import unittest

from superagent.sources.github_trigger import (
    comment_trigger,
    github_address,
    is_human_login,
    issue_trigger,
    mentions,
    review_place,
)


class TestGithubTrigger(unittest.TestCase):
    def test_github_address_parses_urls(self):
        repo = "acme/widgets"
        self.assertEqual(
            github_address("https://github.com/acme/widgets/pull/9#discussion_r12", repo),
            {"number": 9, "pr": True, "discussion": 12},
        )
        self.assertIsNone(github_address("https://github.com/other/repo/issues/1", repo))

    def test_mentions_and_human_login(self):
        self.assertTrue(mentions("please @Alice fix", "Alice"))
        self.assertFalse(is_human_login({"login": "bot[bot]", "type": "Bot"}))

    def test_review_place_and_comment_trigger(self):
        comment = {
            "id": 1,
            "body": "hi",
            "user": {"login": "carol", "type": "User"},
            "path": "src/a.ts",
            "line": 10,
            "diff_hunk": "line1\nline2\nline3",
            "html_url": "https://github.com/acme/widgets/pull/1#issuecomment-1",
        }
        place = review_place(comment)
        self.assertIn("src/a.ts:10", place)
        trigger = comment_trigger(
            comment,
            {"number": 1, "isPr": True},
            "inline",
            "agent-bot",
        )
        self.assertEqual(trigger["source"], "github")
        self.assertEqual(trigger["meta"]["commentId"], 1)

    def test_issue_trigger_id_stable(self):
        issue = {
            "number": 42,
            "title": "Title",
            "body": "Body",
            "user": {"login": "bob", "type": "User"},
            "created_at": "2026-09-09T00:00:00Z",
            "html_url": "https://github.com/acme/widgets/issues/42",
        }
        first = issue_trigger(issue, "agent")
        second = issue_trigger(issue, "agent")
        self.assertEqual(first["id"], second["id"])


if __name__ == "__main__":
    unittest.main()