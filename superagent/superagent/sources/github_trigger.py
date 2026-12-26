from __future__ import annotations

import re
from typing import Any

from superagent.core.ids import key
from superagent.infra.text import escape_reg_exp, same_name

SOURCE = "github"


def github_channel(number: int, url: str | None = None) -> dict[str, Any]:
    address: dict[str, str] = {"number": str(number)}
    if url:
        address["url"] = url
    return {"source": SOURCE, "thread": f"github:{number}", "address": address}


def github_page(repository: str, number: int, pr: bool = False) -> str:
    kind = "pull" if pr else "issues"
    return f"https://github.com/{repository}/{kind}/{number}"


def github_address(url: str, repository: str) -> dict[str, Any] | None:
    pattern = re.compile(
        r"^https://(?:api\.github\.com/repos|github\.com)/([^/]+/[^/]+)/(issues|pulls?)/(\d+)/?"
        r"(?:#discussion_r(\d+)|#[\w-]*)?$",
        re.I,
    )
    match = pattern.match(url)
    if not match or not same_name(match.group(1), repository):
        return None
    out: dict[str, Any] = {
        "number": int(match.group(3)),
        "pr": match.group(2).lower() != "issues",
    }
    if match.group(4):
        out["discussion"] = int(match.group(4))
    return out


def normalize_user(user: Any) -> dict[str, str]:
    if user is None:
        return {"login": "ghost", "type": "User"}
    if not isinstance(user, dict):
        raise TypeError("user must be object or null")
    login = user.get("login")
    if not isinstance(login, str):
        raise ValueError("user.login required")
    out = {"login": login}
    if user.get("type") is not None:
        out["type"] = str(user["type"])
    return out


def parse_comment(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    if "id" not in raw or not isinstance(raw["id"], (int, float)):
        return None
    try:
        user = normalize_user(raw.get("user"))
    except (TypeError, ValueError):
        return None
    item = dict(raw)
    item["user"] = user
    item["id"] = int(raw["id"])
    return item


def is_human_login(user: dict[str, str]) -> bool:
    login = user.get("login", "")
    user_type = user.get("type")
    if re.search(r"\[bot\]$", login):
        return False
    return user_type in (None, "", "User")


def review_place(comment: dict[str, Any]) -> str:
    line = comment.get("line")
    if line is None:
        line = comment.get("original_line")
    hunk_lines = (comment.get("diff_hunk") or "").split("\n")
    hunk = "\n".join(hunk_lines[-3:])
    path = comment.get("path") or ""
    head = f"{path}:{line}" if line is not None else path
    return "\n".join(part for part in (head, hunk) if part)


def mentions(text: str, login: str) -> bool:
    pattern = rf"(?:^|[^a-zA-Z0-9_@])@{escape_reg_exp(login)}(?![a-zA-Z0-9_-])"
    return re.search(pattern, text, re.I) is not None


def _author(user: dict[str, str], agent: str) -> dict[str, Any]:
    return {
        "actor": {"source": SOURCE, "id": user["login"]},
        "human": is_human_login(user) and not same_name(user["login"], agent),
    }


def _comment_text(comment: dict[str, Any], kind: str) -> str:
    decided = kind == "review" and comment.get("state") and comment["state"] != "COMMENTED"
    decision = (
        f"{comment['state']} review of commit {comment.get('commit_id') or 'unknown'}"
        if decided
        else ""
    )
    place = review_place(comment) if kind == "inline" and comment.get("path") else ""
    return "\n\n".join(part for part in (decision, place, comment.get("body") or "") if part)


def comment_trigger(
    comment: dict[str, Any],
    ref: dict[str, Any],
    kind: str,
    agent: str,
) -> dict[str, Any]:
    at = (
        comment.get("updated_at")
        or comment.get("submitted_at")
        or comment.get("created_at")
        or ""
    )
    version = comment.get("updated_at") or comment.get("submitted_at") or ""
    cid = key(
        "github-comment",
        comment.get("html_url") or f"github:{ref['number']}",
        str(comment["id"]),
        version,
    )
    body = comment.get("body") or ""
    trigger: dict[str, Any] = {
        "id": cid,
        "source": SOURCE,
        "threads": [{"source": SOURCE, "id": str(ref["number"])}],
        **_author(comment["user"], agent),
        "at": at,
        "text": _comment_text(comment, kind),
        "channel": github_channel(ref["number"], comment.get("html_url")),
        "meta": {
            "number": ref["number"],
            "isPr": ref["isPr"],
            "commentId": comment["id"],
            "kind": kind,
        },
    }
    if ref.get("prAuthor"):
        trigger["meta"]["prAuthor"] = ref["prAuthor"]
    if comment.get("path"):
        trigger["meta"]["path"] = comment["path"]
        trigger["meta"]["line"] = comment.get("line", comment.get("original_line"))
    if comment.get("in_reply_to_id"):
        trigger["meta"]["inReplyTo"] = comment["in_reply_to_id"]
    if mentions(body, agent):
        trigger["addressed"] = "mention"
    url = comment.get("html_url") or ref.get("url")
    if url:
        trigger["url"] = url
    return trigger


def issue_trigger(issue: dict[str, Any], agent: str) -> dict[str, Any]:
    body = issue.get("body") or ""
    title = issue.get("title") or ""
    number = int(issue["number"])
    trigger: dict[str, Any] = {
        "id": key("github-issue", str(number)),
        "source": SOURCE,
        "threads": [{"source": SOURCE, "id": str(number)}],
        **_author(issue["user"], agent),
        "at": issue["created_at"],
        "text": f"{title}\n\n{body}",
        "channel": github_channel(number, issue.get("html_url")),
        "meta": {"number": number, "isPr": False, "kind": "issue"},
    }
    if issue.get("html_url"):
        trigger["url"] = issue["html_url"]
    if mentions(body, agent):
        trigger["addressed"] = "mention"
    return trigger


def pull_trigger(pull: dict[str, Any], agent: str) -> dict[str, Any]:
    base = issue_trigger(pull, agent)
    base["meta"] = {
        "number": pull["number"],
        "isPr": True,
        "prAuthor": pull["user"]["login"],
        "kind": "pull",
    }
    return base


def branch_ci_trigger(branch: str, sha: str, revision: int, summary: str, url: str) -> dict[str, Any]:
    from datetime import datetime, timezone

    return {
        "id": key("github-ci", f"branch:{branch}", str(revision)),
        "source": SOURCE,
        "threads": [{"source": SOURCE, "id": f"ci:{branch}"}],
        "actor": {"source": SOURCE, "id": ""},
        "human": False,
        "at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "text": summary,
        "url": url,
        "meta": {"ci": True, "branch": branch, "sha": sha, "revision": revision},
    }


def ci_trigger(pr: dict[str, Any], revision: int, summary: str) -> dict[str, Any]:
    from datetime import datetime, timezone

    number = int(pr["number"])
    return {
        "id": key("github-ci", str(number), str(revision)),
        "source": SOURCE,
        "threads": [{"source": SOURCE, "id": str(number)}],
        "actor": {"source": SOURCE, "id": ""},
        "human": False,
        "at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "text": summary,
        "channel": github_channel(number),
        "url": pr.get("html_url"),
        "meta": {
            "number": number,
            "isPr": True,
            "prAuthor": pr["user"]["login"],
            "ci": True,
            "revision": revision,
        },
    }