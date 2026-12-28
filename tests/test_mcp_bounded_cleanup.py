"""bounded_cleanup 与 upstream generation.finish 语义对齐。"""
from __future__ import annotations

import asyncio
import unittest

from miniharness.mcp.bounded_cleanup import CLEANUP_UNSETTLED, finish_generation_close


class BoundedCleanupTest(unittest.TestCase):
    def test_settled_with_step_error_still_confirms_close(self):
        async def fail():
            raise RuntimeError("step failed")

        async def run():
            return await finish_generation_close(
                [fail],
                timeout_s=1.0,
                transport_opened=True,
            )

        result = asyncio.run(run())
        self.assertTrue(result["closeConfirmed"])
        self.assertIn("step failed", result["cleanupError"])

    def test_unsettled_when_transport_opened_and_no_step_completed(self):
        async def hang():
            await asyncio.wait_for(asyncio.sleep(10), timeout=0.05)

        async def run():
            return await finish_generation_close(
                [hang],
                timeout_s=0.05,
                transport_opened=True,
            )

        result = asyncio.run(run())
        self.assertFalse(result["closeConfirmed"])
        self.assertTrue(result["cleanupError"])

    def test_no_transport_means_confirmed_on_unsettled(self):
        async def hang():
            await asyncio.wait_for(asyncio.sleep(10), timeout=0.05)

        async def run():
            return await finish_generation_close(
                [hang],
                timeout_s=0.05,
                transport_opened=False,
            )

        result = asyncio.run(run())
        self.assertTrue(result["closeConfirmed"])
        self.assertIn(CLEANUP_UNSETTLED, result["cleanupError"])


if __name__ == "__main__":
    unittest.main()