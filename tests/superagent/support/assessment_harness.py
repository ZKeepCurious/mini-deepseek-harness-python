from __future__ import annotations

import asyncio
from typing import Any

from superagent.app.assessment import MasterAssessor, parse_eval_read
from superagent.core.engine import Engine
from superagent.core.memory import MemoryRepositories
from superagent.core.part import EngineOptions
from superagent.executor.fake import FakeExecutor
from superagent.infra.policy import SimplePolicy
from superagent.infra.policy_assessment import default_settings, validate_assessment
from superagent.sources.github_kind import GITHUB_KIND
from superagent.sources.registry import SourceRegistry

PROBE_KIND = {
    "kind": "probe",
    "health": [],
    "schema": lambda config: config,
    "scope": lambda _input, _config: {"listened": True, "observed": False},
}
from tests.superagent.support.stub_github import StubGithubCommands


class FakeEffects:
    def handle(self, kind: str, fn: Any, limit: Any = None) -> None:
        self._handler = fn

    def enqueue(self, kind: str, key: str, payload: dict[str, Any]) -> None:
        if hasattr(self, "_handler"):
            self._handler(payload, key)


class ThreadContextAdapter:
    def __init__(self, raw: dict[str, Any]) -> None:
        self._raw = raw

    @property
    def message_id(self) -> str:
        return self._raw["messageId"]

    def images(self, text: str) -> list[str]:
        fn = self._raw.get("images")
        return fn(text) if fn else []

    async def read(self, commands: Any, part: str, cursor: str | None = None) -> dict[str, Any]:
        return await self._raw["read"](commands, part, cursor)


class AssessorHost:
    def __init__(self) -> None:
        self.engine: Engine | None = None
        self.commands = StubGithubCommands()
        self.deployment = {
            "admissionContextMaxPages": 10,
            "admissionContextTimeoutMs": 15000,
        }
        self.settings_fn = default_settings
        self.effects = FakeEffects()
        self._thread_context_factory: Any = None

    def settings(self) -> dict[str, Any]:
        return self.settings_fn()

    def paused(self) -> bool:
        return False

    async def deliver(self, _request_id: str, _text: str) -> None:
        return None

    async def candidate_card(self, candidate: dict[str, Any]) -> dict[str, Any]:
        return {"eval_id": candidate["evalId"]}

    def thread_context(self, trigger: dict[str, Any]) -> ThreadContextAdapter | None:
        if self._thread_context_factory:
            raw = self._thread_context_factory(trigger)
            return ThreadContextAdapter(raw) if raw else None
        sources = self.sources
        raw = sources.thread_context(trigger) if sources else None
        return ThreadContextAdapter(raw) if raw else None


def setup_assessor(
    strength: str = "inferred",
    bodies: list[str] | None = None,
    thread_context_factory: Any = None,
) -> dict[str, Any]:
    bodies = bodies if bodies is not None else [f"comment {i}" for i in range(5)]
    comments = [
        {
            "id": i,
            "html_url": f"https://github.com/acme/widgets/issues/1#c{i}",
            "user": {"login": "bob", "type": "User"},
            "created_at": "2026-09-09T00:00:00Z",
            "body": body,
        }
        for i, body in enumerate(bodies)
    ]
    gate: dict[str, Any] = {"issue": None}
    host = AssessorHost()
    host._thread_context_factory = thread_context_factory

    async def gh_router(args: list[str]) -> Any:
        pending = gate.get("issue")
        if pending is not None:
            await pending
        path = args[1].replace(f"repos/{host.commands.repository}/", "")
        if "/comments" in path:
            return comments
        if path.startswith("contents/"):
            return "export const value = 1\n"
        number = int(path.split("/")[1])
        return {
            "id": 100 + number,
            "number": number,
            "state": "open",
            "html_url": f"https://github.com/acme/widgets/issues/{number}",
            "user": {"login": "bob", "type": "User"},
            "created_at": "2026-09-09T00:00:00Z",
            "title": "Issue",
            "body": "body",
        }

    host.commands.gh = gh_router

    host.sources = SourceRegistry(lambda: default_settings())
    host.sources.register(GITHUB_KIND)
    host.sources.register(PROBE_KIND)

    assessor = MasterAssessor(host)
    policy = SimplePolicy(
        gate=lambda _trigger, _thread, _tickets: {
            "admissible": True,
            "strength": strength,
            "basis": {"via": "followup"},
        },
        revalidate=lambda _mandate: True,
        admits_inferred=lambda rules: len(rules) > 0,
    )
    host.engine = Engine(
        EngineOptions(
            repo=MemoryRepositories(),
            policy=lambda: policy,
            scope=host.sources,
            assessor=assessor,
            executor=FakeExecutor(),
            outbox={"send": lambda _m: None, "status": lambda _i: None, "withdraw": lambda _i: None},
        )
    )

    def run(coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    tools = {
        "orchestrator_eval_read": lambda args, _signal=None: run(assessor.read(None, parse_eval_read(args))),
        "orchestrator_eval_decide": lambda args, _signal=None: run(
            assessor.decide(
                args["trigger_id"],
                validate_assessment({k: v for k, v in args.items() if k != "trigger_id"}),
            )
        ),
    }
    return {
        "repo": host.engine.repo,
        "engine": host.engine,
        "assessor": assessor,
        "tools": tools,
        "size": lambda: len(assessor._evals),
        "gate": gate,
    }


def issue(n: int, *, thread_id: str | None = None, text: str | None = None) -> dict[str, Any]:
    from datetime import datetime, timezone

    at = datetime(2026, 9, 9, 0, 0, n, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    tid = thread_id if thread_id is not None else str(n)
    return {
        "id": f"issue-{n}",
        "source": "github",
        "threads": [{"source": "github", "id": tid}],
        "actor": {"source": "github", "id": "bob"},
        "human": True,
        "at": at,
        "text": text if text is not None else f"issue {n}",
        "url": f"https://github.com/acme/widgets/issues/{n}",
        "meta": {"number": n},
    }