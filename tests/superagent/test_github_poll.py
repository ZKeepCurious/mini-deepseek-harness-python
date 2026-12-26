import unittest

from superagent.sources.github_poll import poll_failure


class TestGithubPoll(unittest.TestCase):
    def test_poll_failure_threshold(self):
        self.assertIsNone(poll_failure(1, 3, RuntimeError("net")))
        health = poll_failure(3, 3, RuntimeError("net"))
        self.assertIsNotNone(health)
        self.assertEqual(health["state"], "error")


if __name__ == "__main__":
    unittest.main()