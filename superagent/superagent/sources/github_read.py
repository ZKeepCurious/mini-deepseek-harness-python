from __future__ import annotations

import json
import re
from typing import Any

from superagent.infra.commands import GhCommands, github_api, valid_items
from superagent.sources.github_trigger import is_human_login, normalize_user, parse_comment, review_place

FAILING = frozenset(
    {"failure", "timed_out", "cancelled", "action_required", "startup_failure", "error"}
)


def ci_counts(snapshot: dict[str, Any]) -> dict[str, int]:
    statuses = snapshot.get("statuses") or []
    checks = snapshot.get("checks") or []
    failed = sum(1 for check in checks if (check.get("conclusion") or "") in FAILING)
    failed += sum(1 for status in statuses if status.get("state") in FAILING)
    running = sum(1 for check in checks if check.get("status") != "completed")
    running += sum(1 for status in statuses if status.get("state") == "pending")
    return {"failed": failed, "running": running}


def ci_summary(snapshot: dict[str, Any], where: str, read: str) -> str:
    checks = [
        {
            "name": check["name"],
            "failed": (check.get("conclusion") or "") in FAILING,
            "running": check.get("status") != "completed",
        }
        for check in snapshot.get("checks") or []
    ]
    statuses = [
        {
            "name": status["context"],
            "failed": status.get("state") in FAILING,
            "running": status.get("state") == "pending",
        }
        for status in snapshot.get("statuses") or []
    ]
    results = checks + statuses
    failed = [r["name"] for r in results if r["failed"]]
    running = [r["name"] for r in results if r["running"]]

    def names(lst: list[str]) -> str:
        head = ", ".join(lst[:5])
        if len(lst) > 5:
            head += f", and {len(lst) - 5} more"
        return head

    head = snapshot.get("head") or ""
    at = f"on {where} at {head[:7]}"
    still = f"; {len(running)} still running" if running else ""
    if failed:
        line = f"CI failed {len(failed)}/{len(results)} {at}: {names(failed)}{still}"
    elif running:
        line = f"CI running {len(running)}/{len(results)} {at}: {names(running)}"
    else:
        line = f"CI passed {len(results)}/{len(results)} {at}"
    return f"{line}\nRead {read} for every check."


def ci_failures(snapshot: dict[str, Any]) -> list[str]:
    names = [
        check["name"]
        for check in snapshot.get("checks") or []
        if (check.get("conclusion") or "") in FAILING
    ]
    names.extend(
        status["context"]
        for status in snapshot.get("statuses") or []
        if status.get("state") in FAILING
    )
    return sorted(names)


def ci_fact(counts: dict[str, int]) -> dict[str, Any]:
    if counts.get("failed"):
        return {"label": {"zh": "CI 失败", "en": "CI failed"}, "value": str(counts["failed"]), "problem": True}
    if counts.get("running"):
        return {"label": {"zh": "CI 进行中", "en": "CI running"}, "value": str(counts["running"])}
    return {"label": "CI", "value": {"zh": "通过", "en": "passed"}}


def _github_message(item: dict[str, Any], text: str, mid: str) -> dict[str, Any]:
    line = item.get("line")
    if line is None:
        line = item.get("original_line")
    message: dict[str, Any] = {
        "id": mid,
        "from": item["user"]["login"],
        "at": item.get("created_at") or item.get("submitted_at") or "",
        "text": text,
    }
    if not is_human_login(item["user"]):
        message["bot"] = True
    if item.get("html_url"):
        message["url"] = item["html_url"]
    if item.get("path"):
        message["path"] = item["path"]
        if line is not None:
            message["line"] = line
    return message


def _review_text(review: dict[str, Any]) -> str:
    state = review.get("state")
    body = review.get("body") or ""
    if state and state != "COMMENTED":
        return f"{state}\n\n{body}".strip()
    return body


async def pull_checks(
    commands: GhCommands,
    head: str,
    tally: dict[str, int] | None = None,
) -> dict[str, Any]:
    pages = await commands.gh(
        ["api", f"repos/{commands.repository}/commits/{head}/check-runs?per_page=100", "--paginate", "--slurp"]
    )
    flat_runs: list[Any] = []
    if isinstance(pages, list):
        for page in pages:
            if isinstance(page, dict) and isinstance(page.get("check_runs"), list):
                flat_runs.extend(page["check_runs"])
    elif isinstance(pages, dict) and isinstance(pages.get("check_runs"), list):
        flat_runs.extend(pages["check_runs"])
    runs = valid_items(_parse_check, flat_runs, tally)
    statuses_raw = await commands.pages("commits/{head}/statuses?per_page=100".format(head=head), _parse_status, tally)
    latest: dict[str, str] = {}
    for status in statuses_raw:
        ctx = status["context"]
        if ctx not in latest:
            latest[ctx] = status["state"]
    checks = sorted(
        [{"name": r["name"], "status": r["status"], "conclusion": r.get("conclusion")} for r in runs],
        key=lambda item: json.dumps(item, separators=(",", ":")),
    )
    status_list = sorted(
        [{"context": ctx, "state": state} for ctx, state in latest.items()],
        key=lambda item: item["context"],
    )
    return {"head": head, "checks": checks, "statuses": status_list}


def _parse_check(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    status = raw.get("status")
    if not isinstance(name, str) or not isinstance(status, str):
        return None
    conclusion = raw.get("conclusion")
    return {"name": name, "status": status, "conclusion": conclusion if isinstance(conclusion, str) else None}


def _parse_status(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    context = raw.get("context")
    state = raw.get("state")
    if not isinstance(context, str) or not isinstance(state, str):
        return None
    return {"context": context, "state": state}


async def _review_thread(commands: GhCommands, number: int, comment: int, tally: dict[str, int] | None = None) -> list[dict[str, Any]]:
    comments = await commands.pages(f"pulls/{number}/comments?per_page=100", parse_comment, tally)
    root = next((item["in_reply_to_id"] for item in comments if item["id"] == comment and item.get("in_reply_to_id")), comment)
    thread = [item for item in comments if item["id"] == root or item.get("in_reply_to_id") == root]
    thread.sort(key=lambda item: item.get("created_at") or "")
    return thread


def _thread_messages(thread: list[dict[str, Any]], id_fn: Any) -> list[dict[str, Any]]:
    first = thread[0] if thread else None
    out: list[dict[str, Any]] = []
    for item in thread:
        if item is first:
            text = "\n\n".join(part for part in (review_place(item), item.get("body") or "") if part)
            out.append(_github_message(item, text, id_fn(item)))
        else:
            message = _github_message(item, item.get("body") or "", id_fn(item))
            if first:
                message["reply_to"] = id_fn(first)
            out.append(message)
    return out


async def read_repository_path(commands: GhCommands, path: str, kind: str) -> str:
    parts = [part for part in path.split("/") if part and part != "."]
    if any(part in ("..", "node_modules") or part.startswith(".") for part in parts):
        raise RuntimeError("Only non-hidden repository source paths are available")
    resource = "contents/" + "/".join(parts)
    if kind == "file":
        return str(await github_api(commands, resource, "-H", "Accept: application/vnd.github.raw"))
    entries = await github_api(commands, resource)
    if not isinstance(entries, list):
        raise RuntimeError(f"{path} is not a directory")
    names = sorted(
        entry["name"]
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("name"), str)
        and not entry["name"].startswith(".")
        and entry["name"] != "node_modules"
    )
    return "\n".join(names)


async def conversation_page(commands: GhCommands, number: int, page: int) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    if page == 1:
        issue = await github_api(commands, f"issues/{number}")
        if isinstance(issue, dict):
            user = normalize_user(issue.get("user"))
            body_text = f"{issue.get('title', '')}\n\n{issue.get('body') or ''}"
            messages.append(_github_message({**issue, "user": user}, body_text, issue.get("html_url") or str(number)))
    listed = await github_api(commands, f"issues/{number}/comments?per_page=100&page={page}")
    if not isinstance(listed, list):
        listed = []
    tally = {"skipped": 0}
    comments = valid_items(parse_comment, listed, tally)
    for comment in comments:
        messages.append(
            _github_message(comment, comment.get("body") or "", comment.get("html_url") or str(comment["id"]))
        )
    out: dict[str, Any] = {"messages": messages, "next_resource": str(page + 1) if len(listed) == 100 else None}
    if tally.get("skipped"):
        out["skipped"] = tally["skipped"]
    return out


async def github_thread_read(
    commands: GhCommands,
    trigger: dict[str, Any],
    part: str,
    cursor: str | None,
    _config: Any = None,
) -> dict[str, Any]:
    meta = trigger.get("meta") or {}
    if isinstance(meta.get("branch"), str):
        message = {
            "id": trigger.get("url") or trigger["id"],
            "from": "CI",
            "at": trigger.get("at", ""),
            "text": trigger.get("text", ""),
            "bot": True,
        }
        return {"messages": [message], "body": {"status": "branch_ci", "messages": [message]}, "status": "branch_ci"}
    number = int(meta.get("number", 0))
    if meta.get("kind") == "inline" and isinstance(meta.get("commentId"), int):
        thread = await _review_thread(commands, number, int(meta["commentId"]))
        messages = _thread_messages(thread, lambda item: item.get("html_url") or str(item["id"]))
        read_msgs = messages if part == "thread" else messages[:1]
        return {"messages": read_msgs, "body": {"status": "review_thread", "messages": read_msgs}, "status": "review_thread"}
    body = await conversation_page(commands, number, int(cursor or "1"))
    return {
        "messages": body["messages"],
        "next": body.get("next_resource"),
        "body": body,
    }


def github_thread_context() -> dict[str, Any]:
    return {
        "messageId": lambda trigger: trigger.get("url") or "",
        "read": github_thread_read,
        "images": lambda _text: [],
    }


async def read_github(commands: GhCommands, resource: str) -> Any:
    commit = re.match(r"^github/commits/([0-9a-f]{7,40})/checks$", resource)
    if commit:
        return await pull_checks(commands, commit.group(1))

    match = re.match(
        r"^github/(issues|pulls)/([1-9]\d*)(?:/(comments|reviews|checks|thread)(?:/([1-9]\d*))?)?$",
        resource,
    )
    if not match:
        raise RuntimeError(
            "Use github/issues/<number>, github/pulls/<number>, or append /comments/<page>, "
            "/reviews/<page>, /thread/<comment-id> or /checks; or github/commits/<sha>/checks"
        )
    kind, number, section, page = match.group(1), match.group(2), match.group(3), match.group(4)
    page = page or "1"
    if kind == "issues" and section in ("reviews", "checks", "thread"):
        raise RuntimeError("Reviews, review threads and checks require a pull request")
    path = f"{kind}/{number}"
    if section == "checks":
        if match.group(4):
            raise RuntimeError("Checks do not take a page number")
        pr = await github_api(commands, path)
        if not isinstance(pr, dict) or not isinstance(pr.get("head"), dict):
            raise RuntimeError("invalid PR payload")
        return await pull_checks(commands, pr["head"]["sha"])
    if section == "thread":
        if not match.group(4):
            raise RuntimeError("Name the review thread by one of its comments: github/pulls/<number>/thread/<comment-id>")
        thread = await _review_thread(commands, int(number), int(match.group(4)))
        if not thread:
            raise RuntimeError("No review comment of this PR has that id")
        return {"messages": _thread_messages(thread, lambda item: str(item["id"]))}
    if not section:
        item = await github_api(commands, path)
        if not isinstance(item, dict):
            raise RuntimeError("invalid issue/PR payload")
        user = normalize_user(item.get("user"))
        labels = [label["name"] for label in item.get("labels") or [] if isinstance(label, dict) and label.get("name")]
        branches: dict[str, Any] = {}
        if item.get("head") and item.get("base"):
            branches = {"head": item["head"]["ref"], "base": item["base"]["ref"]}
        base = _github_message(
            {**item, "user": user},
            item.get("body") or "",
            str(item.get("number")),
        )
        return {
            "number": item.get("number"),
            "title": item.get("title"),
            "state": item.get("state"),
            **({"merged": True} if item.get("merged") else {}),
            **({"draft": True} if item.get("draft") else {}),
            **branches,
            **({"labels": labels} if labels else {}),
            **base,
        }
    listed = await github_api(commands, f"{path}/{section}?per_page=20&page={page}")
    if not isinstance(listed, list):
        raise RuntimeError("expected list from GitHub API")
    tally = {"skipped": 0}
    items = valid_items(parse_comment, listed, tally)
    messages: list[dict[str, Any]] = []
    for item in items:
        if section == "reviews":
            merged = {**item, "created_at": item.get("submitted_at") or item.get("created_at")}
            messages.append(_github_message(merged, _review_text(item), str(item["id"])))
        else:
            message = _github_message(item, item.get("body") or "", str(item["id"]))
            if item.get("in_reply_to_id"):
                message["reply_to"] = str(item["in_reply_to_id"])
            messages.append(message)
    out: dict[str, Any] = {"messages": messages}
    if tally["skipped"]:
        out["skipped"] = tally["skipped"]
    if len(listed) == 20:
        out["next_resource"] = f"github/{kind}/{number}/{section}/{int(page) + 1}"
    return out