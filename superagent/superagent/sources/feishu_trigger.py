from __future__ import annotations

import json
import re
from typing import Any

from superagent.core.ids import key

SOURCE = "feishu"
_MESSAGE_ID = re.compile(r"^om_[a-zA-Z0-9_-]+$")


def feishu_channel(chat_id: str, message_id: str, direct: bool = False) -> dict[str, Any]:
    address: dict[str, str] = {"chatId": chat_id, "messageId": message_id}
    if direct:
        address["direct"] = "true"
    return {"source": SOURCE, "thread": f"feishu:{chat_id}", "address": address}


def feishu_thread_id(chat_id: str, root_id: str | None, message_id: str) -> str:
    return f"{chat_id}:{root_id or message_id}"


def feishu_trigger_id(message_id: str) -> str:
    return key("feishu", message_id)


def with_mention_names(text: str, mentions: list[dict[str, Any]]) -> str:
    result = text
    for mention in mentions:
        mkey = mention.get("key")
        name = mention.get("name")
        if mkey and name:
            result = result.replace(mkey, f"@{name}")
    return result


def feishu_time(value: str) -> str:
    from datetime import datetime, timezone

    if re.fullmatch(r"\d+", value):
        ms = int(value)
    else:
        ms = 0
        candidates = [value, value.replace("Z", "+00:00")]
        for candidate in candidates:
            try:
                dt = datetime.fromisoformat(candidate)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                ms = int(dt.timestamp() * 1000)
                break
            except ValueError:
                pass
        if not ms:
            for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
                try:
                    dt = datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
                    ms = int(dt.timestamp() * 1000)
                    break
                except ValueError:
                    continue
    if not ms:
        raise RuntimeError(f"Unreadable Feishu message time: {value}")
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def parse_feishu_event(input: dict[str, Any]) -> dict[str, Any]:
    required = ("message_id", "chat_id", "chat_type", "sender_id", "sender_type", "content", "create_time")
    for field in required:
        if field not in input:
            raise ValueError(f"missing {field}")
    if input["chat_type"] not in ("p2p", "group"):
        raise ValueError("chat_type")
    if input["sender_type"] not in ("user", "bot"):
        raise ValueError("sender_type")
    return input


def feishu_trigger(input: dict[str, Any], bot_id: str, bot_app_id: str) -> dict[str, Any] | None:
    event = parse_feishu_event(input)
    if event["sender_id"] in (bot_id, bot_app_id):
        return None
    direct = event["chat_type"] == "p2p"
    mentions = event.get("mentions") or []
    mentioned = any(m.get("id") in (bot_id, bot_app_id) for m in mentions)
    thread = feishu_thread_id(event["chat_id"], event.get("root_id"), event["message_id"])
    trigger: dict[str, Any] = {
        "id": feishu_trigger_id(event["message_id"]),
        "source": SOURCE,
        "threads": [{"source": SOURCE, "id": thread}],
        "actor": {"source": SOURCE, "id": event["sender_id"]},
        "human": event["sender_type"] == "user",
        "at": feishu_time(event["create_time"]),
        "text": with_mention_names(event["content"], mentions),
        "channel": feishu_channel(event["chat_id"], event["message_id"], direct),
        "meta": {
            "chatId": event["chat_id"],
            "messageId": event["message_id"],
            "direct": direct,
            "mentioned": mentioned,
        },
    }
    if direct:
        trigger["addressed"] = "direct"
    elif mentioned:
        trigger["addressed"] = "mention"
    if event.get("message_app_link"):
        trigger["url"] = event["message_app_link"]
    if event.get("root_id"):
        trigger["meta"]["rootId"] = event["root_id"]
    if event.get("parent_id"):
        trigger["meta"]["parentId"] = event["parent_id"]
    if event.get("thread_id"):
        trigger["meta"]["threadId"] = event["thread_id"]
    return trigger


def feishu_parent(trigger: dict[str, Any]) -> str | None:
    if trigger.get("source") != SOURCE:
        return None
    parent_id = trigger.get("meta", {}).get("parentId")
    return feishu_trigger_id(parent_id) if isinstance(parent_id, str) else None


def feishu_ref(trigger: dict[str, Any]) -> dict[str, str] | None:
    meta = trigger.get("meta") or {}
    chat_id = meta.get("chatId")
    message_id = meta.get("messageId")
    if trigger.get("source") != SOURCE or not chat_id or not message_id:
        return None
    return {
        "triggerId": trigger["id"],
        "chatId": chat_id,
        "messageId": message_id,
        "at": trigger.get("at", ""),
    }


def history_text(message: dict[str, Any]) -> str:
    raw = (message.get("body") or {}).get("content", "")
    try:
        content = json.loads(raw)
    except json.JSONDecodeError:
        content = raw
    if isinstance(content, dict) and isinstance(content.get("text"), str):
        return content["text"]
    if isinstance(content, str):
        return content
    return json.dumps(content)


def parse_feishu_message(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    mid = raw.get("message_id")
    if not isinstance(mid, str) or not _MESSAGE_ID.match(mid):
        return None
    sender = raw.get("sender")
    if (
        not isinstance(sender, dict)
        or not isinstance(sender.get("id"), str)
        or not isinstance(sender.get("sender_type"), str)
    ):
        return None
    if not isinstance(raw.get("chat_id"), str) or not isinstance(raw.get("msg_type"), str):
        return None
    if not isinstance(raw.get("create_time"), str):
        return None
    return raw


def parse_historical_message(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    mid = raw.get("message_id")
    if not isinstance(mid, str) or not isinstance(raw.get("chat_id"), str):
        return None
    if not isinstance(raw.get("create_time"), str):
        return None
    sender = raw.get("sender")
    if not isinstance(sender, dict):
        sender = {"id": "", "sender_type": "user"}
    return {**raw, "sender": sender}