import asyncio
import json
import unittest

from superagent.infra.policy_assessment import MAIN_ADMISSION_POLICY_STUB, validate_assessment
from tests.superagent.support.assessment_harness import issue, setup_assessor

LONG = "x" * 5000


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


class TestAssessment(unittest.TestCase):
    def test_eval_state_cleared_on_decide_and_timeout(self):
        s = setup_assessor()
        for n in range(1, 4):
            s["engine"].receive(issue(n))
            s["engine"].evaluate_due()
            run(s["assessor"].context(f"issue-{n}"))
            run(
                s["assessor"].read(
                    None,
                    {
                        "trigger_id": f"issue-{n}",
                        "resource": "file",
                        "path": "src/value.ts",
                        "offset": 0,
                    },
                )
            )
            self.assertGreater(s["size"](), 0)
            s["engine"].decide(f"issue-{n}", {"kind": "ignore", "reason": "not a request"})
            self.assertEqual(s["size"](), 0)
        s["engine"].receive(issue(9))
        s["engine"].evaluate_due()
        run(s["assessor"].context("issue-9"))
        thread = s["repo"].threads.get("github:9")
        s["repo"].threads.save(
            {
                **thread,
                "expired": 2,
                "evaluating": {
                    **thread["evaluating"],
                    "delivered": "2000-01-01T00:00:00.000Z",
                    "deadline": "2000-01-01T00:00:00.000Z",
                },
            }
        )
        s["engine"].evaluate_due()
        self.assertEqual(s["size"](), 0)

    def test_context_read_after_decide_raises_finished(self):
        s = setup_assessor()
        loop = asyncio.get_event_loop()
        gate = loop.create_future()
        s["gate"]["issue"] = gate
        s["engine"].receive(issue(1))
        s["engine"].evaluate_due()
        pending = asyncio.ensure_future(s["assessor"].context("issue-1"))
        for _ in range(100):
            loop.run_until_complete(asyncio.sleep(0))
            if gate.done() is False and s["assessor"]._evals:
                break
        s["engine"].decide("issue-1", {"kind": "ignore", "reason": "not a request"})
        gate.set_result(None)
        with self.assertRaises(RuntimeError) as ctx:
            loop.run_until_complete(pending)
        self.assertTrue("finished" in str(ctx.exception).lower() or "no assessment" in str(ctx.exception).lower())
        self.assertEqual(s["size"](), 0)

    def test_github_thread_context_and_probe_without_context(self):
        s = setup_assessor()
        s["engine"].receive(issue(1))
        s["engine"].evaluate_due()
        context = run(s["assessor"].context("issue-1"))
        self.assertEqual(context["thread"]["loaded_messages"], 6)
        self.assertTrue(context["thread"]["source_found"])
        page = s["tools"]["orchestrator_eval_read"]({"trigger_id": "issue-1", "resource": "thread", "offset": 0})
        payload = json.loads(page["text"])
        self.assertIsNone(payload.get("next_read"))
        self.assertTrue(any("comment 0" in str(m) for m in payload.get("messages", [])))
        probe = {
            **issue(2),
            "id": "other-2",
            "source": "probe",
            "threads": [{"source": "probe", "id": "2"}],
        }
        s["engine"].receive(probe)
        s["engine"].evaluate_due()
        other = run(s["assessor"].context("other-2"))
        self.assertIn("gives no Thread context", other["thread"]["error"])
        with self.assertRaises(RuntimeError):
            s["tools"]["orchestrator_eval_read"]({"trigger_id": "other-2", "resource": "thread", "offset": 0})
        msg = s["tools"]["orchestrator_eval_read"]({"trigger_id": "other-2", "resource": "message", "offset": 0})
        self.assertEqual(msg["text"], "issue 2")

    def test_explicit_routed_not_assessed(self):
        s = setup_assessor(strength="explicit")
        s["engine"].receive(issue(1))
        s["engine"].evaluate_due()
        routed = "orchestrator_route"
        with self.assertRaises(RuntimeError) as ctx:
            run(s["assessor"].context("issue-1"))
        self.assertIn(routed, str(ctx.exception))
        with self.assertRaises(RuntimeError):
            s["tools"]["orchestrator_eval_read"]({"trigger_id": "issue-1", "resource": "message", "offset": 0})

    def test_assessment_schema_decisions(self):
        self.assertNotRegex(MAIN_ADMISSION_POLICY_STUB, r"reopen|decision=stop")
        direction = {
            "implementation_requested": True,
            "target_basis": "specified",
            "requires_design_decision": False,
            "evidence": "e",
        }

        def ok(decision: str, **extra):
            validate_assessment(
                {
                    "decision": decision,
                    "rule_assessments": [],
                    "direction": direction,
                    "title": "t",
                    "scope": "s",
                    "reason": "r",
                    **extra,
                }
            )

        ok("ignore")
        ok("unavailable")
        with self.assertRaises(ValueError):
            ok("reopen")
        with self.assertRaises(ValueError):
            validate_assessment(
                {
                    "decision": "ignore",
                    "rule_assessments": [],
                    "direction": direction,
                    "title": "t",
                    "scope": "s",
                    "reason": "r",
                    "ticket_id": "t",
                }
            )

    def test_context_truncates_trigger_and_batch_siblings(self):
        s = setup_assessor()
        s["engine"].receive(issue(1, thread_id="9", text="a" * 900))
        s["engine"].receive(issue(2, thread_id="9", text=LONG))
        s["engine"].evaluate_due()
        ctx = run(s["assessor"].context("issue-2"))
        self.assertEqual(ctx["chars"], 5000)
        self.assertTrue(ctx["text"].endswith("…"))
        self.assertEqual(len(ctx["batch"]), 1)
        batch = ctx["batch"][0]
        self.assertEqual(batch["trigger_id"], "issue-1")
        self.assertIn("read", batch)
        self.assertTrue(batch["text"].endswith("…"))

    def test_context_thread_preview_far_messages(self):
        bodies = [f"body-{i}-" + ("y" * 800) for i in range(20)]
        s = setup_assessor(bodies=bodies)
        s["engine"].receive(issue(1))
        s["engine"].evaluate_due()
        ctx = run(s["assessor"].context("issue-1"))
        messages = ctx["thread"]["messages"]
        self.assertGreater(len(messages), 10)
        far = next(m for m in messages if m.get("id") == messages[-1].get("id"))
        self.assertIn("preview", far)
        self.assertNotIn("text", far)
        near = [m for m in messages if m.get("trigger")]
        self.assertEqual(len(near), 1)

    def test_thread_cursor_in_context_and_read_chain(self):
        pages: list[dict] = [
            {
                "messages": [
                    {"id": "m0", "from": "u", "at": "1", "text": "page0"},
                    {"id": "m1", "from": "u", "at": "2", "text": "trigger-here"},
                ],
                "next": "cur-2",
                "status": "available",
            },
            {
                "messages": [{"id": "m2", "from": "u", "at": "3", "text": "page2"}],
                "next": None,
                "status": "available",
            },
        ]

        def factory(_trigger):
            async def read(_commands, part, cursor):
                if part != "thread":
                    return {"messages": [], "body": {}}
                idx = 0 if cursor is None else 1
                page = pages[idx]
                return {
                    "messages": page["messages"],
                    "next": page["next"],
                    "body": {"status": page["status"], "messages": page["messages"]},
                }

            return {"messageId": "m1", "read": read, "images": lambda _t: []}

        s = setup_assessor(thread_context_factory=factory)
        s["assessor"].host.deployment["admissionContextMaxPages"] = 1
        s["engine"].receive({**issue(1), "meta": {"number": 1, "kind": "issue"}})
        s["engine"].evaluate_due()
        ctx = run(s["assessor"].context("issue-1"))
        self.assertEqual(ctx["thread"]["next_cursor"], "cur-2")
        self.assertFalse(ctx["thread"]["complete"])
        page = s["tools"]["orchestrator_eval_read"](
            {"trigger_id": "issue-1", "resource": "thread", "offset": 0}
        )
        payload = json.loads(page["text"])
        self.assertEqual(payload["next_read"]["cursor"], "cur-2")
        follow = s["tools"]["orchestrator_eval_read"](
            {
                "trigger_id": "issue-1",
                "resource": "thread",
                "cursor": "cur-2",
                "offset": 0,
            }
        )
        self.assertIn("page2", follow["text"])
        with self.assertRaises(RuntimeError):
            s["tools"]["orchestrator_eval_read"](
                {
                    "trigger_id": "issue-1",
                    "resource": "thread",
                    "cursor": "unknown",
                    "offset": 0,
                }
            )

    def test_read_file_requires_offset_zero_first(self):
        s = setup_assessor()
        s["engine"].receive(issue(1))
        s["engine"].evaluate_due()
        run(s["assessor"].context("issue-1"))
        first = s["tools"]["orchestrator_eval_read"](
            {
                "trigger_id": "issue-1",
                "resource": "file",
                "path": "src/value.ts",
                "offset": 0,
            }
        )
        self.assertIn("export", first["text"])
        second = s["tools"]["orchestrator_eval_read"](
            {
                "trigger_id": "issue-1",
                "resource": "file",
                "path": "src/value.ts",
                "offset": 10,
            }
        )
        self.assertEqual(second["offset"], 10)
        with self.assertRaises(RuntimeError):
            s["tools"]["orchestrator_eval_read"](
                {
                    "trigger_id": "issue-1",
                    "resource": "file",
                    "path": "src/other.ts",
                    "offset": 5,
                }
            )


if __name__ == "__main__":
    unittest.main()