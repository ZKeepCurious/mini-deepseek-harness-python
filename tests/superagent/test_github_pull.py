import unittest

from superagent.sources.github_poll import github_deleted, included
from superagent.sources.github_pull import (
    agent_pull,
    auto_merge_fact,
    pull_of,
    pulls_of,
    ticket_branch,
)
from superagent.infra.commands import CliError


class TestGithubPull(unittest.TestCase):
    def test_pulls_of_and_pull_of(self):
        ticket = {
            "follows": [
                {"thread": "github:12", "closed": False},
                {"thread": "github:9", "closed": True},
            ]
        }
        self.assertEqual(pulls_of(ticket, open_only=True), [12])
        self.assertEqual(pull_of(ticket), 12)
        self.assertEqual(pulls_of(ticket), [12, 9])

    def test_agent_pull_and_ticket_branch(self):
        pr = {
            "user": {"login": "agent-bot"},
            "head": {"ref": "agent/fix-margin", "repo": {"full_name": "acme/widgets"}},
        }
        deployment = {"github": {"login": "agent-bot"}, "repository": "acme/widgets"}
        self.assertTrue(agent_pull(pr, deployment))
        self.assertTrue(ticket_branch({"execution": {"name": "fix-margin"}}, "agent/fix-margin"))
        self.assertFalse(ticket_branch({"execution": {"name": "other"}}, "agent/fix-margin"))

    def test_auto_merge_fact(self):
        open_pr = {"state": "open", "auto_merge": {}}
        self.assertIsNotNone(auto_merge_fact(open_pr))
        closed = {"state": "closed", "merged": True, "auto_merge": {}}
        self.assertIsNone(auto_merge_fact(closed))

    def test_poll_helpers(self):
        self.assertTrue(github_deleted(CliError("gone", code=410)))
        self.assertFalse(github_deleted(CliError("missing", code=404)))
        parts = included("HTTP/1.1 200 OK\r\n\r\nbody")
        self.assertEqual(parts["body"], "body")


if __name__ == "__main__":
    unittest.main()