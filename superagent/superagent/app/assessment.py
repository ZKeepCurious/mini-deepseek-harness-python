from __future__ import annotations

import json
from typing import Any

from superagent.app.cards import related_tickets, text_page
from superagent.core.model import thread_key
from superagent.core.reasons import reason_text
from superagent.infra.policy_assessment import assessment_outcome, validate_assessment
from superagent.infra.text import checked_im_text
from superagent.sources.admission_context import admission_context
from superagent.sources.github_read import read_repository_path

TRIGGER_CHARS = 4000
NEAR_CHARS = 1200
WINDOW_CHARS = 400
STUB_CHARS = 50
FINISHED = "This assessment has finished: it was decided, timed out or restarted"
EXPLICIT = (
    "This is an explicit request, which is routed instead of assessed: "
    "use orchestrator_route with its trigger_id and kind accept, attach, stop or ignore"
)
NO_CONTEXT = "This Source gives no Thread context; assess the Trigger's own text and the batch."


def parse_eval_read(raw: dict[str, Any]) -> dict[str, Any]:
    resource = raw.get("resource")
    if resource not in ("message", "root", "parent", "thread", "file", "directory", "image"):
        raise ValueError("resource")
    path = raw.get("path")
    if (resource in ("file", "directory")) != (path is not None):
        raise ValueError("path")
    if raw.get("message_id") is not None and resource != "message":
        raise ValueError("message_id")
    if raw.get("cursor") is not None and resource != "thread":
        raise ValueError("cursor")
    if (resource == "image") != (raw.get("image_id") is not None):
        raise ValueError("image_id")
    offset = int(raw.get("offset", 0))
    if offset < 0:
        raise ValueError("offset")
    return {**raw, "offset": offset, "trigger_id": raw["trigger_id"]}


class MasterAssessor:
    def __init__(self, host: Any) -> None:
        self.host = host
        self._evals: dict[str, dict[str, Any]] = {}

        def on_assessment(payload: dict[str, Any], eval_id: str) -> None:
            engine = self.host.engine
            trigger_id = payload["triggerId"]
            candidate = engine.candidate(trigger_id)
            if not candidate or candidate.get("evalId") != eval_id:
                return
            engine.candidate_delivered(eval_id)

        host.effects.handle("assessment", on_assessment, limit=lambda: 0 if host.paused() else 4)

    def request(self, candidate: dict[str, Any]) -> None:
        self.host.effects.enqueue(
            "assessment",
            candidate["evalId"],
            {"triggerId": candidate["triggers"][0]["id"]},
        )

    def release(self, eval_id: str) -> None:
        self._evals.pop(eval_id, None)

    def _live(self, eval_id: str, trigger: dict[str, Any]) -> bool:
        candidate = self.host.engine.candidate(trigger["id"])
        return bool(candidate and candidate.get("evalId") == eval_id)

    def _eval_for(self, trigger_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        candidate = self.host.engine.candidate(trigger_id)
        if not candidate:
            raise RuntimeError(
                "No assessment is in progress for this trigger; it was already decided, timed out, or never reached assessment"
            )
        if candidate.get("strength") == "explicit":
            raise RuntimeError(EXPLICIT)
        trigger = next(item for item in candidate["triggers"] if item["id"] == trigger_id)
        return candidate, trigger

    def _reads(self, eval_id: str, trigger: dict[str, Any]) -> dict[str, Any]:
        reads = self._evals.get(eval_id)
        if reads:
            return reads
        if not self._live(eval_id, trigger):
            raise RuntimeError(FINISHED)
        source = self.host.thread_context(trigger)
        messages: dict[str, str] = {}
        messages[(source.message_id if source else "") or ""] = trigger.get("text", "")
        cache: dict[str, Any] = {"snapshots": {}, "images": {}, "messages": messages, "cursors": set()}
        reads = {"cache": cache}
        self._evals[eval_id] = reads
        return reads

    async def _seed(self, eval_id: str, trigger: dict[str, Any]) -> None:
        reads = self._reads(eval_id, trigger)
        if reads.get("context") is not None or reads.get("error") is not None:
            return
        thread_obj = self.host.thread_context(trigger)
        if not thread_obj:
            reads["error"] = NO_CONTEXT
            return
        thread = thread_obj._raw if hasattr(thread_obj, "_raw") else thread_obj
        if reads.get("loading") is not None:
            await reads["loading"]
            if not self._live(eval_id, trigger):
                raise RuntimeError(FINISHED)
            return

        async def load() -> None:
            try:
                max_pages = self.host.deployment.get("admissionContextMaxPages", 10)
                context = await admission_context(thread, self.host.commands, max_pages)
                reads["context"] = context
                if context.get("next"):
                    reads["cache"]["cursors"].add(context["next"])
                for message in context.get("messages", []):
                    if not message.get("deleted"):
                        reads["cache"]["messages"][message["id"]] = message.get("text", "")
            except Exception as error:
                reads["error"] = (
                    f"Thread context unavailable: {str(error)[:300]}. "
                    "Use orchestrator_eval_read before deciding based on missing context."
                )

        import asyncio

        task = asyncio.create_task(load())
        reads["loading"] = task
        await task
        reads.pop("loading", None)
        if not self._live(eval_id, trigger):
            raise RuntimeError(FINISHED)

    async def context(self, trigger_id: str) -> dict[str, Any]:
        candidate, trigger = self._eval_for(trigger_id)
        await self._seed(candidate["evalId"], trigger)
        reads = self._evals.get(candidate["evalId"], {})
        loaded = reads.get("context")
        error = reads.get("error")
        source = self.host.thread_context(trigger)

        def image_ids(mid: str, text: str) -> dict[str, Any]:
            keys = source.images(text) if source else []
            return {"images": [f"{mid}/{key}" for key in keys]} if keys else {}

        def cut(text: str, limit: int) -> dict[str, Any]:
            return {"text": text} if len(text) <= limit else {"text": f"{text[:limit]}…", "chars": len(text)}

        thread_payload: dict[str, Any]
        if loaded:
            shown = {entry["message"]["id"]: entry for entry in loaded["window"]["entries"]}
            message_id = source.message_id if source else ""
            at = next((index for index, message in enumerate(loaded["messages"]) if message["id"] == message_id), -1)
            messages_out = []
            for index, message in enumerate(loaded["messages"]):
                author = {"id": message["id"], "from": message["from"]}
                if message.get("bot"):
                    author["bot"] = True
                if message.get("deleted"):
                    messages_out.append({**author, "deleted": True})
                    continue
                if message["id"] not in shown:
                    preview = message["text"].replace("\n", " ").strip()[:STUB_CHARS]
                    messages_out.append({**author, "preview": preview})
                    continue
                if index == at:
                    messages_out.append({**author, "at": message["at"], "trigger": True})
                    continue
                near = at >= 0 and abs(index - at) <= 2
                messages_out.append(
                    {
                        **author,
                        "at": message["at"],
                        **cut(message["text"], NEAR_CHARS if near else WINDOW_CHARS),
                        **image_ids(message["id"], message["text"]),
                    }
                )
            thread_payload = {
                "complete": loaded.get("complete"),
                "loaded_messages": len(loaded.get("messages", [])),
                "source_found": loaded["window"].get("source_found"),
                **({"next_cursor": loaded["next"]} if loaded.get("next") else {}),
                "messages": messages_out,
            }
        else:
            thread_payload = {
                "error": error or "Call orchestrator_eval to load initial context",
                "complete": False,
            }

        settings = self.host.settings()
        others = [item for item in candidate["triggers"] if item["id"] != trigger["id"]]
        mid = source.message_id if source else ""
        return {
            "trigger_id": trigger["id"],
            "strength": candidate.get("strength"),
            "mode": settings.get("eval", {}).get("mode"),
            "source": {
                "kind": trigger["source"],
                "actor": trigger["actor"]["id"],
                "thread": thread_key(trigger["threads"][0]),
                **({"url": trigger["url"]} if trigger.get("url") else {}),
            },
            **cut(trigger.get("text", ""), TRIGGER_CHARS),
            **image_ids(mid, trigger.get("text", "")),
            **(
                {
                    "batch": [
                        {
                            "trigger_id": item["id"],
                            "actor": item["actor"]["id"],
                            "at": item["at"],
                            **cut(item.get("text", ""), WINDOW_CHARS),
                            **(
                                {"read": f"trigger/{item['id']}"}
                                if len(item.get("text", "")) > WINDOW_CHARS
                                else {}
                            ),
                        }
                        for item in others
                    ]
                }
                if others
                else {}
            ),
            **related_tickets(candidate.get("tickets") or []),
            "policy_version": candidate.get("policyVersion"),
            "thread": thread_payload,
        }

    async def read(self, _agent: Any, read: dict[str, Any], _signal: Any = None) -> dict[str, Any]:
        read = parse_eval_read(read)
        candidate, trigger = self._eval_for(read["trigger_id"])
        await self._seed(candidate["evalId"], trigger)
        cache = self._reads(candidate["evalId"], trigger)["cache"]
        if read["resource"] == "image":
            raise RuntimeError("Images are not implemented in this Python assessor stub")
        cache_key = json.dumps([read["resource"], read.get("path"), read.get("cursor"), read.get("message_id")])
        if read["offset"] > 0:
            cached = cache["snapshots"].get(cache_key)
            if cached is None:
                raise RuntimeError("Read this resource at offset 0 first")
            return text_page(read["resource"], cached, read["offset"], 4000)
        source = self.host.thread_context(trigger)
        if read["resource"] == "message":
            mid = read.get("message_id") or (source.message_id if source else "") or ""
            if mid not in cache["messages"]:
                raise RuntimeError("Unknown message reference. Use resource=root/parent or read the thread first; copy a returned message read call.")
            body = cache["messages"][mid]
        elif read["resource"] in ("thread", "root", "parent"):
            if not source:
                raise RuntimeError(NO_CONTEXT)
            cursor = read.get("cursor")
            if cursor is not None and cursor not in cache["cursors"]:
                raise RuntimeError('Unknown thread cursor. First call {resource:"thread"}; then copy the returned next_read exactly.')
            result = await source.read(self.host.commands, read["resource"], cursor)
            for message in result.get("messages", []):
                if not message.get("deleted"):
                    cache["messages"][message["id"]] = message.get("text", "")
            if result.get("next"):
                cache["cursors"].add(result["next"])
            next_read = (
                {"trigger_id": trigger["id"], "resource": "thread", "cursor": result["next"]} if result.get("next") else None
            )
            body = json.dumps({"next_read": next_read, **result.get("body", {})})
        else:
            body = await read_repository_path(
                self.host.commands,
                read["path"],
                "directory" if read["resource"] == "directory" else "file",
            )
        cache["snapshots"][cache_key] = body
        return text_page(read["resource"], body, read["offset"], 4000)

    async def decide(self, trigger_id: str, result: dict[str, Any], _signal: Any = None) -> dict[str, Any]:
        candidate, _trigger = self._eval_for(trigger_id)
        validated = validate_assessment(result)
        outcome = assessment_outcome(validated, self.host.settings(), candidate.get("strength", "inferred"))
        if outcome.get("kind") == "accept" and outcome.get("acknowledgement"):
            outcome = {**outcome, "acknowledgement": checked_im_text(outcome["acknowledgement"])}
        decision = self.host.engine.decide(trigger_id, {**outcome, "evalId": candidate["evalId"]})
        reason = decision.get("reason")
        if isinstance(reason, dict):
            text = reason_text(reason)
        else:
            text = str(reason)
        return {
            "state": decision.get("kind"),
            **({"ticket_id": decision["ticketId"]} if decision.get("ticketId") else {}),
            "reason": text,
        }

    def stop(self) -> None:
        return None