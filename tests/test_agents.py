"""Phase 4c（R4）：轻量 agent 实例注册表 ctx.agents + assertLive 边界。

对齐 packages/core/agent/src/index.ts 的 AgentRegistry：
  * install_agents 幂等装配（重复 provide / 收养现存服务）
  * publish() 注册 live 实例；id 与会话不符 / 同 id 碰撞 → fail loud
  * get/list/roots/is_owned_by 查询面；agent/created、agent/disposed 事件
  * dispose 自动注销（scope effect + 显式 disposer，agent/disposed 补发）
  * assert_live：登记实例通过、陈旧/重复实例 AgentNotLive
  * 边界：未安装 agents 服务的裸装配不强制（assert_live_agent 为 no-op）
  * jobs/_assert_access、goal/_prepare_mutation 共用 assertLive 边界
"""
from __future__ import annotations

import unittest

from miniharness.core.scope import Context
from miniharness.core.session_store import install_sessions
from miniharness.core.agents import (
    AGENT_INVALID_OPTIONS,
    NO_FACTORY_MESSAGE,
    AgentNotLive,
    AgentRegistry,
    assert_live_agent,
    install_agents,
)
from miniharness.core.session import Session
from miniharness.core.agent_loop.agent import AgentLoop
from miniharness.core.agent_loop.factory import install_agent_loop_factory
from miniharness.llm import FakeLlmAdapter
from miniharness.core.tools import ToolRegistry
from miniharness.jobs import JobDoneBox, install_jobs


def _loop(ctx: Context, session_id: str = "s1") -> AgentLoop:
    reg = ctx.get("tools") or ToolRegistry(ctx)
    return AgentLoop(Session(session_id), FakeLlmAdapter(final_text="ok"), reg, ctx,
                     system_prompt="你是代理。")


class _Shim:
    """register() 最小鸭子对象：暴露 id / session / ctx / carrier。"""

    def __init__(self, aid: str, session_id: str):
        self.id = aid
        self.session = type("S", (), {"session_id": session_id})()
        self.ctx = Context(name="shim")
        self._carrier = self.ctx


class TestInstallAgents(unittest.TestCase):
    def test_idempotent_installs_once(self):
        ctx = Context(name="root")
        a1 = install_agents(ctx)
        a2 = install_agents(ctx)
        self.assertIs(a1, a2)
        self.assertIs(ctx.get("agents"), a1)

    def test_adopts_existing_service(self):
        ctx = Context(name="root")
        reg = AgentRegistry(ctx)
        self.assertIs(install_agents(ctx), reg)
        self.assertIs(ctx.get("agents"), reg)


class TestRegisterQuery(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="root")
        install_sessions(self.ctx)
        install_agents(self.ctx)

    def test_register_then_query(self):
        loop = _loop(self.ctx)
        loop.publish()
        agents = self.ctx.get("agents")
        self.assertIs(agents.get("s1"), loop)
        self.assertEqual(agents.list(), [loop])
        self.assertEqual(agents.roots(), [loop])
        self.assertTrue(agents.is_owned_by("s1", None))
        loop.dispose()

    def test_register_emits_created_and_disposed(self):
        loop = _loop(self.ctx, "s1")
        created, disposed = [], []
        self.ctx.on("agent/created", lambda p: created.append(p["agent"].id))
        self.ctx.on("agent/disposed", lambda p: disposed.append(p["agent"].id))
        loop.publish()
        self.assertEqual(created, ["s1"])
        loop.dispose()
        self.assertEqual(disposed, ["s1"])
        self.assertIsNone(self.ctx.get("agents").get("s1"))

    def test_register_id_mismatch_fails_loud(self):
        agents = self.ctx.get("agents")
        shim = _Shim(aid="s1", session_id="s9")      # id 与会话不符
        with self.assertRaisesRegex(RuntimeError, "does not match session id"):
            agents.register(shim)
        self.assertIsNone(agents.get("s1"))

    def test_register_collision_fails_loud(self):
        agents = self.ctx.get("agents")
        detach = agents.register(_Shim("s1", "s1"))
        with self.assertRaisesRegex(RuntimeError, "is already registered"):
            agents.register(_Shim("s1", "s1"))
        self.assertIsNotNone(agents.get("s1"))   # 首次登记保留
        detach()
        self.assertIsNone(agents.get("s1"))

    def test_dispose_auto_unregisters_even_without_explicit_disposer(self):
        loop = _loop(self.ctx, "s1")
        loop.publish()
        self.assertIsNotNone(self.ctx.get("agents").get("s1"))
        loop.dispose()
        self.assertIsNone(self.ctx.get("agents").get("s1"))


class TestAssertLive(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="root")
        install_sessions(self.ctx)
        install_agents(self.ctx)

    def test_live_registered_passes(self):
        loop = _loop(self.ctx, "s1")
        loop.publish()
        assert_live_agent(loop)          # not raise
        self.ctx.get("agents").assert_live(loop)
        loop.dispose()

    def test_stale_instance_rejected(self):
        live = _loop(self.ctx, "s1")
        live.publish()
        stale = _loop(self.ctx, "s1")    # 未发布/被占：非 registry 登记实例
        with self.assertRaises(AgentNotLive):
            assert_live_agent(stale)
        with self.assertRaises(AgentNotLive):
            assert_live_agent(live if False else stale)
        live.dispose()

    def test_disposed_instance_rejected(self):
        loop = _loop(self.ctx, "s1")
        loop.publish()
        loop.dispose()
        with self.assertRaises(AgentNotLive):
            assert_live_agent(loop)

    def test_bare_ctx_without_agents_is_noop(self):
        ctx = Context(name="bare")
        install_sessions(ctx)
        loop = _loop(ctx, "s1")
        loop.publish()                   # 未安装 agents：publish 跳过注册
        assert_live_agent(loop)          # no-op，不抛
        self.assertIsNone(ctx.get("agents"))
        loop.dispose()


class TestTurnArchiveAdmission(unittest.IsolatedAsyncioTestCase):
    """`turn` 归档准入家族（对齐 packages/core/agent/src/archive-admission.ts）。

    注册表构造点安装：运行中的会话答 `{kind:'turn'}` 并接受 stop 取消。
    """

    def setUp(self):
        self.ctx = Context(name="root")
        install_sessions(self.ctx)
        self.agents = install_agents(self.ctx)

    def _running(self, session_id: str = "s1") -> AgentLoop:
        loop = _loop(self.ctx, session_id)
        loop.publish()
        loop.status = "running"     # 等价 _open_turn 的运行态（无活跃 driver）
        return loop

    def test_activity_reports_turn_while_running(self):
        loop = self._running("s1")
        activity = self.ctx.waterfall("workspace/session-activity",
                                      {"sessionId": "s1"}, base=lambda _p: [])
        self.assertEqual([entry["kind"] for entry in activity], ["turn"])
        loop.dispose()

    def test_activity_silent_while_idle(self):
        loop = _loop(self.ctx, "s1")
        loop.publish()               # status 仍为 idle
        activity = self.ctx.waterfall("workspace/session-activity",
                                      {"sessionId": "s1"}, base=lambda _p: [])
        self.assertEqual(activity, [])
        loop.dispose()

    def test_activity_unknown_session_silent(self):
        activity = self.ctx.waterfall("workspace/session-activity",
                                      {"sessionId": "ghost"}, base=lambda _p: [])
        self.assertEqual(activity, [])

    async def test_stop_cancels_running_agent_as_user(self):
        loop = self._running("s1")
        loop._turn_open = True       # 有活跃回合，cancel 才置 aborted 结束原因
        await self.ctx.aparallel("workspace/session-stop", {"sessionId": "s1"})
        self.assertTrue(loop._cancelled)
        self.assertEqual(loop._turn_end, {"kind": "aborted", "reason": {"kind": "user"}})
        loop.dispose()

    async def test_stop_ignores_idle_agent(self):
        loop = _loop(self.ctx, "s1")
        loop.publish()
        await self.ctx.aparallel("workspace/session-stop", {"sessionId": "s1"})
        self.assertFalse(loop._cancelled)
        loop.dispose()


class TestJobsGoalBoundary(unittest.TestCase):
    def test_jobs_access_fenced_by_session_id(self):
        # rc.1：caller 是 SessionId，作业访问按 owner 会话 id 栅栏（不再断言精确 live 实例）
        ctx = Context(name="root")
        install_sessions(ctx)
        install_agents(ctx)
        registry = install_jobs(ctx)
        live = _loop(ctx, "s1")
        live.publish()
        box = JobDoneBox()
        tid = registry.start({"kind": "bash", "label": "x", "owner": "s1",
                              "run": lambda job: {"done": box,
                                                  "cancel": lambda r=None: None}})
        self.assertEqual(registry.get(tid, "s1")["id"], tid)
        with self.assertRaises(RuntimeError):
            registry.get(tid, "s2")
        live.status = "running"   # busy → notice 注入而非唤醒，避免额外回合
        box.settle({"status": "completed"})
        live.dispose()

    def test_goal_reject_stale_agent(self):
        from miniharness.core.agents import assert_live_agent as al
        ctx = Context(name="root")
        install_sessions(ctx)
        install_agents(ctx)
        from miniharness.goal.service import GoalService
        svc = GoalService(ctx)
        live = _loop(ctx, "s1")
        live.publish()
        stale = _loop(ctx, "s1")
        with self.assertRaises(AgentNotLive):
            svc._prepare_mutation(stale)
        svc._prepare_mutation(live)      # live 通过
        live.dispose()


class _RecordingFactory:
    """E1 工厂：记录 start 请求，用真实 FakeLlmAdapter 造 AgentLoop。"""

    def __init__(self):
        self.calls: list[tuple] = []

    def start(self, owner_ctx, request):
        self.calls.append((owner_ctx, dict(request)))
        session_id = request.get("sessionId")
        if session_id is None:
            data = request["data"]
            session_id = getattr(data, "session_id", None) or "from-data"
        loop = _loop(owner_ctx, session_id)
        return {"agent": loop, "dispose": loop.dispose}


class _ClosableData:
    def __init__(self, session_id="from-data"):
        self.session_id = session_id
        self.closed = False
        self.header = type("Header", (), {"id": session_id})()

    def close(self):
        self.closed = True


class TestAgentFactory(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="factory")
        self.addCleanup(self.ctx.dispose)
        install_sessions(self.ctx)
        self.agents = install_agents(self.ctx)
        self.factory = _RecordingFactory()

    def test_create_resume_data_dispatch_kinds(self):
        self.agents.set_factory(self.factory)
        created = self.agents.create({"sessionId": "s-create", "agentOptions": {"model": "m"}})
        self.assertEqual(created["agent"].id, "s-create")
        self.assertEqual(self.factory.calls[-1][1]["kind"], "create")
        self.assertEqual(self.factory.calls[-1][1]["sessionId"], "s-create")
        self.assertEqual(self.factory.calls[-1][1]["agentOptions"], {"model": "m"})

        resumed = self.agents.resume({"resumeSessionId": "s-resume"})
        self.assertEqual(resumed["agent"].id, "s-resume")
        self.assertEqual(self.factory.calls[-1][1]["kind"], "resume")
        self.assertEqual(self.factory.calls[-1][1]["sessionId"], "s-resume")

        data = _ClosableData("s-data")
        from_data = self.agents.create_from_data(data, {"setup": lambda: None})
        self.assertEqual(from_data["agent"].id, "s-data")
        self.assertEqual(self.factory.calls[-1][1]["kind"], "data")
        self.assertIs(self.factory.calls[-1][1]["data"], data)
        self.assertFalse(data.closed)

    def test_create_assigns_session_id_when_omitted(self):
        self.agents.set_factory(self.factory)
        handle = self.agents.create()
        session_id = self.factory.calls[-1][1]["sessionId"]
        self.assertEqual(handle["agent"].id, session_id)
        self.assertEqual(len(session_id), 36)

    def test_create_rejects_history_inputs(self):
        self.agents.set_factory(self.factory)
        for options in (
            {"seed": ["x"]},
            {"inheritedEventCount": 2},
            {"parentSource": "s0"},
            {"meta": {"isSeeded": True}},
        ):
            with self.subTest(options=options):
                with self.assertRaises(RuntimeError) as caught:
                    self.agents.create(options)
                self.assertEqual(caught.exception.code, AGENT_INVALID_OPTIONS)
        self.assertEqual(self.factory.calls, [])

    def test_no_factory_message_and_closes_data(self):
        data = _ClosableData()
        with self.assertRaises(RuntimeError) as caught:
            self.agents.create()
        self.assertEqual(str(caught.exception), NO_FACTORY_MESSAGE)
        with self.assertRaises(RuntimeError) as caught:
            self.agents.create_from_data(data)
        self.assertEqual(str(caught.exception), NO_FACTORY_MESSAGE)
        self.assertTrue(data.closed)

    def test_restore_mode_rejected_and_closes_data(self):
        self.agents.set_factory(self.factory)
        data = _ClosableData()
        with self.assertRaises(RuntimeError) as caught:
            self.agents.create_from_data(data, {"mode": "restore"})
        self.assertEqual(caught.exception.code, AGENT_INVALID_OPTIONS)
        self.assertTrue(data.closed)
        self.assertEqual(self.factory.calls, [])

    def test_duplicate_factory_fail_loud_then_clear(self):
        disposer = self.agents.set_factory(self.factory)
        with self.assertRaises(RuntimeError) as caught:
            self.agents.set_factory(_RecordingFactory())
        self.assertEqual(str(caught.exception), "an agent factory is already registered")
        disposer()
        replacement = _RecordingFactory()
        self.agents.set_factory(replacement)
        self.agents.create({"sessionId": "after-clear"})
        self.assertEqual(len(replacement.calls), 1)
        self.assertEqual(self.factory.calls, [])

    def test_start_must_return_handle(self):
        class _Bad:
            def start(self, owner_ctx, request):
                return owner_ctx
        self.agents.set_factory(_Bad())
        with self.assertRaises(RuntimeError) as caught:
            self.agents.create({"sessionId": "bad"})
        self.assertIn("{agent, dispose}", str(caught.exception))


class TestAgentLoopFactory(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="loop-factory")
        self.addCleanup(self.ctx.dispose)
        install_sessions(self.ctx)
        install_agents(self.ctx)
        self.tools = ToolRegistry(self.ctx)
        self.adapter = FakeLlmAdapter(final_text="ok")
        install_agent_loop_factory(self.ctx, self.adapter, self.tools)

    def test_create_publishes_and_registers(self):
        handle = self.ctx.get("agents").create({"sessionId": "s-loop"})
        agent = handle["agent"]
        self.assertEqual(agent.id, "s-loop")
        self.assertIs(self.ctx.get("agents").get("s-loop"), agent)
        self.assertIs(self.ctx.get("sessions").get("s-loop"), agent.session)
        handle["dispose"]()
        self.assertIsNone(self.ctx.get("agents").get("s-loop"))

    def test_resume_adopts_entered_session(self):
        store = self.ctx.get("sessions")
        session = store.create("s-resume")
        handle = self.ctx.get("agents").resume({"resumeSessionId": "s-resume"})
        self.assertIs(handle["agent"].session, session)
        self.assertIs(self.ctx.get("agents").get("s-resume"), handle["agent"])
        handle["dispose"]()

    def test_create_from_data_uses_prepared_session(self):
        store = self.ctx.get("sessions")
        session = store.prepare("s-data")
        handle = self.ctx.get("agents").create_from_data(session)
        self.assertIs(handle["agent"].session, session)
        self.assertIs(store.get("s-data"), session)
        handle["dispose"]()


if __name__ == "__main__":
    unittest.main()
