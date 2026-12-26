from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote, unquote

from superagent.infra.commands import valid_items
from superagent.sources.feishu_trigger import (
    SOURCE,
    feishu_ref,
    feishu_time,
    history_text,
    parse_feishu_message,
    parse_historical_message,
    with_mention_names,
)

_MESSAGE_ID = re.compile(r"^om_[a-zA-Z0-9_-]+$")
_THREAD_ID = re.compile(r"^omt?_[a-zA-Z0-9_-]+$")


class LarkCommands:
    async def lark(self, args: list[str]) -> Any: ...


def feishu_references(ref: dict[str, str]) -> dict[str, str]:
    def read(section: str) -> str:
        return f"feishu/{ref['triggerId']}/{section}"

    return {
        "skill": "dsh-superagent-feishu",
        "message": read("message"),
        "root": read("root"),
        "parent": read("parent"),
        "thread": read("thread"),
        "around": read("around"),
    }


def feishu_resource(resource: str) -> dict[str, str | None]:
    match = re.match(r"^feishu/([^/]+)/(message|root|parent|thread|around)(?:/([^/]+))?$", resource)
    if not match:
        raise RuntimeError(
            "Use feishu/<trigger-id>/message, /root, /parent, /thread or /around; "
            "follow returned next_resource for another page"
        )
    section = match.group(2)
    cursor = match.group(3)
    if cursor and section not in ("thread", "around"):
        raise RuntimeError(
            "Use feishu/<trigger-id>/message, /root, /parent, /thread or /around; "
            "follow returned next_resource for another page"
        )
    return {
        "triggerId": match.group(1),
        "section": section,
        "cursor": unquote(cursor) if cursor else None,
    }


def _parse_source_item(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    mid = raw.get("message_id")
    if not isinstance(mid, str) or not _MESSAGE_ID.match(mid):
        return None
    if not isinstance(raw.get("chat_id"), str):
        return None
    return raw


async def _source_of(commands: LarkCommands, ref: dict[str, str]) -> dict[str, Any]:
    mid = ref["messageId"]
    if not _MESSAGE_ID.match(mid):
        raise ValueError("message id")
    params = '{"message_ids": ["' + mid + '"]}'
    listed = await commands.lark(["api", "GET", "/open-apis/im/v1/messages/mget", "--params", params])
    items = listed.get("items") if isinstance(listed, dict) else None
    if not isinstance(items, list):
        raise RuntimeError("invalid mget response")
    sources = [s for s in (_parse_source_item(i) for i in items) if s]
    source = next((s for s in sources if s["message_id"] == mid), None)
    if not source or source.get("deleted"):
        raise RuntimeError("The source Feishu message is unavailable or deleted; retained trigger text is still readable")
    if source["chat_id"] != ref["chatId"]:
        raise RuntimeError("Feishu source chat does not match the accepted trigger")
    return source


def _iso_time(value: str) -> str:
    try:
        return feishu_time(value)
    except RuntimeError:
        return value


def feishu_view(message: dict[str, Any]) -> dict[str, Any]:
    sender = message.get("sender") or {}
    view: dict[str, Any] = {
        "id": message["message_id"],
        "from": sender.get("name") or sender.get("id", ""),
        "at": _iso_time(message["create_time"]),
        "text": "" if message.get("deleted") else with_mention_names(
            message.get("content") or "", message.get("mentions") or []
        ),
    }
    if sender.get("sender_type") != "user":
        view["bot"] = True
    if message.get("deleted"):
        view["deleted"] = True
    if message.get("parent_id"):
        view["reply_to"] = message["parent_id"]
    if message.get("message_app_link"):
        view["url"] = message["message_app_link"]
    return view


def _history_view(message: dict[str, Any]) -> dict[str, Any]:
    sender = message.get("sender") or {}
    view: dict[str, Any] = {
        "id": message["message_id"],
        "from": sender.get("id", ""),
        "at": _iso_time(message["create_time"]),
        "text": "" if message.get("deleted") else with_mention_names(
            history_text(message), message.get("mentions") or []
        ),
    }
    if sender.get("sender_type") != "user":
        view["bot"] = True
    if message.get("deleted"):
        view["deleted"] = True
    if message.get("parent_id"):
        view["reply_to"] = message["parent_id"]
    if message.get("message_app_link"):
        view["url"] = message["message_app_link"]
    return view


async def read_feishu_link(commands: LarkCommands, ref: dict[str, str]) -> str:
    mid = ref["messageId"]
    result = await commands.lark(["im", "+messages-mget", "--message-ids", mid, "--no-reactions"])
    messages = result.get("messages") if isinstance(result, dict) else None
    if not isinstance(messages, list):
        raise RuntimeError("Source message link unavailable")
    row = next((m for m in messages if isinstance(m, dict) and m.get("message_id") == mid), None)
    if not row or row.get("deleted") or row.get("chat_id") != ref["chatId"] or not row.get("message_app_link"):
        raise RuntimeError("Source message link unavailable")
    return row["message_app_link"]


async def read_feishu(
    commands: LarkCommands,
    ref: dict[str, str],
    resource: str,
    page_size: int,
    order: str = "asc",
) -> dict[str, Any]:
    request = feishu_resource(resource)
    if request["triggerId"] != ref["triggerId"]:
        raise RuntimeError("A Feishu source trigger is required")
    if request["section"] == "around":
        raise RuntimeError("The chat around a message is read with feishuRead")
    source = await _source_of(commands, ref)
    if request["section"] == "thread":
        thread_id = source.get("thread_id")
        if not thread_id:
            return {"status": "no_thread", "messages": [], "next_resource": None}
        args = [
            "im",
            "+threads-messages-list",
            "--thread",
            thread_id,
            "--order",
            order,
            "--page-size",
            str(page_size),
            "--no-reactions",
        ]
        if request["cursor"]:
            args.extend(["--page-token", request["cursor"]])
        result = await commands.lark(args)
        if not isinstance(result, dict):
            raise RuntimeError("invalid thread list")
        tally = {"skipped": 0}
        messages = valid_items(parse_feishu_message, result.get("messages") or [], tally)
        outside = any(
            m.get("chat_id") != source["chat_id"]
            or (m.get("thread_id") and m.get("thread_id") != source.get("thread_id"))
            for m in messages
        )
        tid = result.get("thread_id")
        if tid != source.get("thread_id") or outside:
            raise RuntimeError("Feishu returned messages outside the source thread")
        token = result.get("page_token")
        if result.get("has_more") and (not token or token == request["cursor"]):
            raise RuntimeError("Feishu thread pagination did not advance; history is incomplete")
        out: dict[str, Any] = {
            "status": "available",
            "thread_id": tid,
            "messages": messages,
            "next_resource": (
                f"feishu/{ref['triggerId']}/thread/{quote(token, safe='')}"
                if result.get("has_more") and token
                else None
            ),
        }
        if tally.get("skipped"):
            out["skipped"] = tally["skipped"]
        return out
    target = source["message_id"]
    if request["section"] == "root":
        target = source.get("root_id")
    elif request["section"] == "parent":
        target = source.get("parent_id")
    if not target:
        return {"status": f"no_{request['section']}", "message": None}
    result = await commands.lark(["im", "+messages-mget", "--message-ids", target, "--no-reactions"])
    messages = result.get("messages") if isinstance(result, dict) else None
    if not isinstance(messages, list):
        raise RuntimeError("The requested Feishu message is unavailable; do not infer its contents")
    message = next((m for m in messages if isinstance(m, dict) and m.get("message_id") == target), None)
    if not message:
        raise RuntimeError("The requested Feishu message is unavailable; do not infer its contents")
    if message.get("chat_id") != source["chat_id"]:
        raise RuntimeError("Feishu returned a message outside the source chat")
    return {
        "status": "deleted" if message.get("deleted") else "available",
        "message": parse_feishu_message(message) or message,
    }


async def _chat_around(
    commands: LarkCommands,
    ref: dict[str, str],
    cursor: str | None,
    before: int = 5,
    after: int = 5,
) -> dict[str, Any]:
    from datetime import datetime, timezone

    raw_at = ref.get("at") or ""
    try:
        time_ms = int(datetime.fromisoformat(raw_at.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        time_ms = 0
    if not time_ms:
        raise RuntimeError("The source Feishu message has no time to read the chat around")

    async def list_messages(parameters: dict[str, Any]) -> dict[str, Any]:
        import json as json_mod

        params = json_mod.dumps({"container_id_type": "chat", "container_id": ref["chatId"], **parameters})
        page = await commands.lark(["api", "GET", "/open-apis/im/v1/messages", "--params", params])
        if not isinstance(page, dict):
            raise RuntimeError("invalid history page")
        tally = {"skipped": 0}
        items = valid_items(parse_historical_message, page.get("items") or [], tally)
        items = [i for i in items if i.get("chat_id") == ref["chatId"]]
        return {**page, "items": items}

    earlier = await list_messages(
        {
            "end_time": str(int((time_ms + 999) / 1000)),
            "sort_type": "ByCreateTimeDesc",
            "page_size": 10 if cursor else before + 1,
            **({"page_token": cursor} if cursor else {}),
        }
    )
    later_items: list[dict[str, Any]] = []
    if not cursor and after:
        later_page = await list_messages(
            {
                "start_time": str(int(time_ms / 1000)),
                "sort_type": "ByCreateTimeAsc",
                "page_size": after + 1,
            }
        )
        later_items = later_page.get("items") or []
    seen: set[str] = set()
    merged: list[dict[str, Any]] = []
    for item in reversed(earlier.get("items") or []):
        if item["message_id"] not in seen:
            seen.add(item["message_id"])
            merged.append(item)
    for item in later_items:
        if item["message_id"] not in seen:
            seen.add(item["message_id"])
            merged.append(item)
    messages = [_history_view(item) for item in merged]
    token = earlier.get("page_token")
    more = earlier.get("has_more") and token and token != cursor
    next_res = f"feishu/{ref['triggerId']}/around/{quote(token, safe='')}" if more else None
    return {"status": "available", "messages": messages, "next_resource": next_res}


async def feishu_read(
    commands: LarkCommands,
    ref: dict[str, str],
    resource: str,
    page_size: int,
) -> dict[str, Any]:
    request = feishu_resource(resource)
    if request["section"] == "around":
        if request["triggerId"] != ref["triggerId"]:
            raise RuntimeError("A Feishu source trigger is required")
        await _source_of(commands, ref)
        return await _chat_around(commands, ref, request["cursor"])
    result = await read_feishu(commands, ref, resource, page_size)
    if "messages" in result:
        return {**result, "messages": [feishu_view(m) for m in result["messages"]]}
    message = result.get("message")
    return {"status": result["status"], "message": feishu_view(message) if message else None}


async def feishu_thread_read(
    commands: LarkCommands,
    trigger: dict[str, Any],
    part: str,
    cursor: str | None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if trigger.get("source") != SOURCE:
        return {"messages": [], "body": {"status": "unavailable"}, "status": "unavailable"}
    ref = feishu_ref(trigger)
    if not ref:
        return {"messages": [], "body": {"status": "unavailable"}, "status": "unavailable"}
    page_size = int((config or {}).get("readPageSize", 20))
    tid = ref["triggerId"]
    if part == "thread":
        resource = f"feishu/{tid}/thread"
        if cursor:
            resource = f"{resource}/{quote(cursor, safe='')}"
    else:
        resource = f"feishu/{tid}/message"
    body = await read_feishu(commands, ref, resource, page_size)
    messages = [feishu_view(m) for m in body.get("messages") or []]
    read_msgs = messages if part == "thread" else messages[:1]
    return {
        "messages": read_msgs,
        "next": body.get("next_resource"),
        "body": body,
        "status": body.get("status", "available"),
    }


def feishu_thread_context() -> dict[str, Any]:
    return {
        "messageId": lambda trigger: (trigger.get("meta") or {}).get("messageId")
        or trigger.get("url")
        or "",
        "read": feishu_thread_read,
        "images": lambda _text: [],
    }