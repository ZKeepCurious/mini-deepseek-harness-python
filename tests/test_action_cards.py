import unittest

from miniharness.core.scope import Context
from miniharness.core.session import Session
from miniharness.core.session.message import create_message, text_block
from miniharness.experimental.action_cards import install_action_cards
from miniharness.experimental.action_cards.fence import action_card_fences
from miniharness.session_projection import install_session_projections


class _Agent:
    def __init__(self, session: Session):
        self.session = session
        self.id = session.session_id


def _install(ctx: Context):
    install_session_projections(ctx)
    cards = install_action_cards(ctx)
    return cards


def _append_assistant(session: Session, message: dict, *, interrupted: bool | None = None):
    payload: dict = {"turn": 1, "message": message}
    if interrupted is True:
        payload["interrupted"] = True
    session.append("assistant/message", payload, surfaceOp="append")


class ActionCardsTest(unittest.IsolatedAsyncioTestCase):
    async def test_pre_step_emits_action_cards_notice(self):
        ctx = Context()
        self.addCleanup(ctx.dispose)
        cards = _install(ctx)
        cards.register_kind({
            "action": "demo-action",
            "verbs": {"dismiss": {}},
            "openPhases": (),
            "act": lambda *_args, **_kwargs: None,
        })
        session = Session(session_id="ac1", meta={"id": "ac1"})
        ctx.emit("session/created", {"session": session})
        agent = _Agent(session)
        cards.record(agent, {
            "cardId": "card-1",
            "action": "demo-action",
            "phase": "dismissed",
        })
        for event in session.events:
            ctx.emit("session/event", {"session": session, "event": event})

        async def next_fn():
            return {"kind": "enter", "messages": []}

        class _Signal:
            aborted = False

        result = await cards._on_pre_step({"agent": agent, "signal": _Signal()}, next_fn)
        self.assertEqual(len(result["messages"]), 1)
        source = result["messages"][0]["source"]
        self.assertEqual(source["kind"], "action-cards")
        self.assertEqual(source["form"], "notice")
        self.assertEqual(source["through"], 0)

    def test_fence_extracts_action_card_blocks(self):
        text = (
            "hello\n"
            "```action-card\n"
            '{"action":"enable_official_plugin","title":"Enable greeter",'
            '"brief":"Turn on greeter","details":{"name":"greeter"}}\n'
            "```\n"
            "```action-card\n"
            '{"action":"create_personalized_page","title":"Second",'
            '"brief":"Ignored extra","details":{}}\n'
            "```\n"
        )
        fences = action_card_fences(text)
        self.assertEqual(len(fences), 2)

    async def test_first_valid_fence_becomes_proposal_without_replaced(self):
        ctx = Context()
        self.addCleanup(ctx.dispose)
        cards = _install(ctx)
        session = Session(session_id="ac2", meta={"id": "ac2"})
        ctx.emit("session/created", {"session": session})
        body = (
            "```action-card\n"
            '{"action":"enable_official_plugin","title":"Enable greeter",'
            '"brief":"Turn on greeter","details":{"name":"greeter"}}\n'
            "```\n"
            "```action-card\n"
            '{"action":"create_personalized_page","title":"Second",'
            '"brief":"Should not replace","details":{}}\n'
            "```\n"
        )
        message = create_message("assistant", [text_block(body)])
        _append_assistant(session, message)
        for event in session.events:
            ctx.emit("session/event", {"session": session, "event": event})
        view = cards.view(session)
        self.assertEqual(list(view["proposals"]), [message["id"]])
        proposal = view["proposals"][message["id"]]
        self.assertEqual(proposal["action"], "enable_official_plugin")
        self.assertEqual(proposal["cardId"], message["id"])
        self.assertNotIn("replaced", proposal)
        self.assertEqual(view["decisions"], {})

    async def test_subagent_and_interrupted_skip_proposals(self):
        ctx = Context()
        self.addCleanup(ctx.dispose)
        cards = _install(ctx)
        session = Session(session_id="ac3", meta={"id": "ac3", "origin": "subagent"})
        ctx.emit("session/created", {"session": session})
        body = (
            "```action-card\n"
            '{"action":"enable_official_plugin","title":"Enable greeter",'
            '"brief":"Turn on greeter","details":{"name":"greeter"}}\n'
            "```\n"
        )
        message = create_message("assistant", [text_block(body)])
        _append_assistant(session, message, interrupted=True)
        for event in session.events:
            ctx.emit("session/event", {"session": session, "event": event})
        self.assertEqual(cards.view(session)["proposals"], {})

    async def test_act_dismiss_records_decision(self):
        ctx = Context()
        self.addCleanup(ctx.dispose)
        cards = _install(ctx)
        session = Session(session_id="ac4", meta={"id": "ac4"})
        ctx.emit("session/created", {"session": session})
        body = (
            "```action-card\n"
            '{"action":"enable_official_plugin","title":"Enable greeter",'
            '"brief":"Turn on greeter","details":{"name":"greeter"}}\n'
            "```\n"
        )
        message = create_message("assistant", [text_block(body)])
        _append_assistant(session, message)
        for event in session.events:
            ctx.emit("session/event", {"session": session, "event": event})
        agent = _Agent(session)
        result = await cards.act(agent, message["id"], "dismiss")
        self.assertEqual(result["status"], "settled")
        self.assertEqual(result["decision"]["phase"], "dismissed")
        self.assertEqual(result["decision"]["cardId"], message["id"])
        described = cards.describe(agent, message["id"])
        self.assertEqual(described["action"], "enable_official_plugin")

    async def test_create_personalized_page_without_host_fails_honestly(self):
        ctx = Context()
        self.addCleanup(ctx.dispose)
        cards = _install(ctx)
        session = Session(session_id="ac5", meta={"id": "ac5"})
        ctx.emit("session/created", {"session": session})
        body = (
            "```action-card\n"
            '{"action":"create_personalized_page","title":"New page",'
            '"brief":"Create a page","details":{}}\n'
            "```\n"
        )
        message = create_message("assistant", [text_block(body)])
        _append_assistant(session, message)
        for event in session.events:
            ctx.emit("session/event", {"session": session, "event": event})
        result = await cards.act(
            _Agent(session), message["id"], "create",
            {"location": "sidebar-right"})
        self.assertEqual(result["status"], "settled")
        self.assertEqual(result["decision"]["phase"], "failed")
        self.assertEqual(
            result["decision"]["data"]["reason"], "creation-host-unavailable")
