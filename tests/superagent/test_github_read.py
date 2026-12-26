import asyncio
import unittest

from superagent.sources.github_read import ci_counts, ci_summary, pull_checks, read_github
from tests.superagent.support.stub_github import StubGithubCommands


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


class TestGithubRead(unittest.TestCase):
    def test_ci_counts_and_summary(self):
        snapshot = {
            "head": "abcdef1",
            "checks": [{"name": "a", "status": "completed", "conclusion": "failure"}],
            "statuses": [{"context": "build", "state": "pending"}],
        }
        counts = ci_counts(snapshot)
        self.assertEqual(counts, {"failed": 1, "running": 1})
        summary = ci_summary(snapshot, "main", "github/pulls/1/checks")
        self.assertIn("CI failed", summary)
        self.assertIn("abcdef1", summary)

    def test_reads_comment_page_with_next_resource(self):
        commands = StubGithubCommands()
        commands.enqueue_gh([{"id": i, "body": "comment", "user": {"login": "u", "type": "User"}} for i in range(20)])
        result = run(read_github(commands, "github/issues/123/comments/2"))
        self.assertEqual(result["next_resource"], "github/issues/123/comments/3")
        self.assertEqual(commands.gh_calls[0][1], "repos/acme/widgets/issues/123/comments?per_page=20&page=2")

    def test_rejects_bad_resources_without_gh(self):
        commands = StubGithubCommands()
        for resource in (
            "github/../outside",
            "github/issues/1/reviews",
            "github/pulls/1/checks/2",
            "github/issues/1?repo=other",
        ):
            with self.subTest(resource=resource):
                with self.assertRaises(RuntimeError):
                    run(read_github(commands, resource))
        self.assertEqual(commands.gh_calls, [])

    def test_pull_checks_paginates_and_canonicalizes_status(self):
        commands = StubGithubCommands()
        commands.enqueue_gh(
            [
                {"check_runs": [{"name": "z", "status": "completed", "conclusion": "success"}]},
                {"check_runs": [{"name": "a", "status": "in_progress", "conclusion": None}]},
            ]
        )
        commands.pages_responses["commits/abc/statuses?per_page=100"] = [
            {"context": "build", "state": "success"},
            {"context": "build", "state": "failure"},
        ]
        result = run(pull_checks(commands, "abc"))
        self.assertEqual([c["name"] for c in result["checks"]], ["a", "z"])
        self.assertEqual(result["statuses"], [{"context": "build", "state": "success"}])

    def test_reads_pr_checks(self):
        commands = StubGithubCommands()
        commands.enqueue_gh({"head": {"sha": "abc"}, "user": {"login": "other"}}, [{"check_runs": []}])
        commands.pages_responses["commits/abc/statuses?per_page=100"] = []
        result = run(read_github(commands, "github/pulls/123/checks"))
        self.assertEqual(result, {"head": "abc", "checks": [], "statuses": []})
        self.assertEqual(len(commands.gh_calls), 2)

    def test_review_thread_messages(self):
        def review_comment(cid: int, reply: int | None = None) -> dict:
            return {
                "id": cid,
                "body": f"comment {cid}",
                "user": {"login": "review-bot[bot]" if cid == 2 else "carol", "type": "Bot" if cid == 2 else "User"},
                "created_at": f"2026-09-09T00:00:0{cid}Z",
                "html_url": f"https://github.com/acme/widgets/pull/9#discussion_r{cid}",
                "path": "src/render.ts",
                "line": 43,
                "diff_hunk": "@@\n+  const padding = 8",
                **({"in_reply_to_id": reply} if reply else {}),
            }

        commands = StubGithubCommands()
        commands.enqueue_gh([review_comment(1), review_comment(2, 1)])
        comments = run(read_github(commands, "github/pulls/9/comments/1"))
        self.assertEqual(comments["messages"][0]["from"], "carol")
        self.assertEqual(comments["messages"][1].get("reply_to"), "1")
        self.assertTrue(comments["messages"][1].get("bot"))

        commands2 = StubGithubCommands()
        commands2.pages_responses["pulls/9/comments?per_page=100"] = [
            review_comment(3),
            review_comment(2, 1),
            review_comment(1),
            review_comment(4, 3),
        ]
        thread = run(read_github(commands2, "github/pulls/9/thread/2"))
        pairs = [(m["id"], m.get("reply_to")) for m in thread["messages"]]
        self.assertEqual(pairs, [("1", None), ("2", "1")])
        with self.assertRaises(RuntimeError):
            run(read_github(commands2, "github/issues/9/thread/2"))

    def test_reads_issue_or_pr_description(self):
        commands = StubGithubCommands()
        commands.enqueue_gh(
            {
                "number": 9,
                "title": "Fix the margin",
                "state": "open",
                "body": "Details",
                "draft": True,
                "user": {"login": "carol", "type": "User"},
                "created_at": "2026-09-09T00:00:00Z",
                "html_url": "https://github.com/acme/widgets/pull/9",
                "head": {"ref": "agent/fix"},
                "base": {"ref": "main"},
                "labels": [{"name": "ui"}],
            }
        )
        item = run(read_github(commands, "github/pulls/9"))
        self.assertEqual(
            item,
            {
                "number": 9,
                "title": "Fix the margin",
                "state": "open",
                "draft": True,
                "head": "agent/fix",
                "base": "main",
                "labels": ["ui"],
                "id": "9",
                "from": "carol",
                "at": "2026-09-09T00:00:00Z",
                "text": "Details",
                "url": "https://github.com/acme/widgets/pull/9",
            },
        )


if __name__ == "__main__":
    unittest.main()