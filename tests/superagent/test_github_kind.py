import unittest

from superagent.sources.github_kind import github_config_schema, github_scope


class TestGithubKind(unittest.TestCase):
    def test_scope_issue_pull_comment_ci(self):
        cfg = {
            "observeIssues": True,
            "observePulls": False,
            "observeComments": True,
            "observeCi": True,
        }
        self.assertEqual(
            github_scope({"meta": {"kind": "issue"}}, cfg),
            {"listened": True, "observed": True, "row": "issues"},
        )
        self.assertEqual(
            github_scope({"meta": {"kind": "pull"}}, cfg),
            {"listened": True, "observed": False, "row": "pulls"},
        )
        self.assertEqual(
            github_scope({"meta": {"kind": "inline"}}, cfg),
            {"listened": True, "observed": True, "row": "comments"},
        )
        self.assertEqual(
            github_scope({"meta": {"ci": True, "branch": "main"}}, cfg),
            {"listened": True, "observed": True, "row": "ci"},
        )
        self.assertEqual(
            github_scope({"meta": {"ci": True}}, cfg),
            {"listened": True, "observed": False},
        )
        self.assertEqual(
            github_scope({"meta": {"kind": "unknown"}}, cfg),
            {"listened": True, "observed": False},
        )

    def test_config_schema_enforces_poll_floor(self):
        with self.assertRaises(ValueError):
            github_config_schema({"pollSeconds": 59})
        self.assertEqual(github_config_schema({"pollSeconds": 60})["pollSeconds"], 60)
        self.assertEqual(github_config_schema({"pollSeconds": 120})["pollSeconds"], 120)


if __name__ == "__main__":
    unittest.main()