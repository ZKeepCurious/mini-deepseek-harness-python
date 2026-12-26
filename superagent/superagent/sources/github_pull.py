from __future__ import annotations

from typing import Any

from superagent.infra.text import same_name
from superagent.sources.github_trigger import SOURCE, normalize_user

AUTO_MERGE_ON = {
    "label": {"zh": "自动合并", "en": "Auto-merge"},
    "value": {"zh": "已开启", "en": "on"},
}


def parse_pull(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    number = raw.get("number")
    if not isinstance(number, (int, float)):
        return None
    state = raw.get("state")
    html_url = raw.get("html_url")
    head = raw.get("head")
    if not isinstance(state, str) or not isinstance(html_url, str) or not isinstance(head, dict):
        return None
    if not isinstance(head.get("sha"), str) or not isinstance(head.get("ref"), str):
        return None
    try:
        user = normalize_user(raw.get("user"))
    except (TypeError, ValueError):
        return None
    item = dict(raw)
    item["number"] = int(number)
    item["user"] = user
    return item


def pull_number(thread: str) -> int | None:
    prefix = f"{SOURCE}:"
    if not thread.startswith(prefix):
        return None
    try:
        return int(thread[len(prefix) :])
    except ValueError:
        return None


def pulls_of(ticket: dict[str, Any], open_only: bool = False) -> list[int]:
    follows = ticket.get("follows") or []
    numbers: list[int] = []
    for item in follows:
        if open_only and item.get("closed"):
            continue
        number = pull_number(item.get("thread", ""))
        if number is not None:
            numbers.append(number)
    return numbers


def pull_of(ticket: dict[str, Any]) -> int | None:
    open_pulls = pulls_of(ticket, open_only=True)
    if open_pulls:
        return open_pulls[-1]
    all_pulls = pulls_of(ticket, open_only=False)
    return all_pulls[-1] if all_pulls else None


def agent_pull(pr: dict[str, Any], deployment: dict[str, Any]) -> bool:
    user = (pr.get("user") or {}).get("login", "")
    github = deployment.get("github") or {}
    repository = deployment.get("repository", "")
    head_repo = ((pr.get("head") or {}).get("repo") or {}).get("full_name", "")
    return same_name(user, github.get("login", "")) and same_name(head_repo, repository)


def ticket_branch(ticket: dict[str, Any], ref: str) -> bool:
    execution = ticket.get("execution") or {}
    name = execution.get("name")
    if not name:
        return False
    return ref.split("/")[-1] == name


def pull_ended(pr: dict[str, Any]) -> bool:
    return pr.get("state") == "closed" or bool(pr.get("merged"))


def auto_merge_fact(pr: dict[str, Any]) -> dict[str, Any] | None:
    if pull_ended(pr):
        return None
    if pr.get("auto_merge") is not None:
        return AUTO_MERGE_ON
    return None