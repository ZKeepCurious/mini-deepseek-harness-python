from __future__ import annotations

from typing import Any, Callable, Protocol


class CliError(RuntimeError):
    def __init__(self, message: str, code: int | None = None, exit_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code


def valid_items(
    parse: Callable[[Any], dict[str, Any] | None],
    items: list[Any],
    tally: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for value in items:
        parsed = parse(value)
        if parsed is not None:
            out.append(parsed)
    if tally is not None:
        tally["skipped"] = tally.get("skipped", 0) + len(items) - len(out)
    return out


class GhCommands(Protocol):
    repository: str

    async def gh(self, args: list[str]) -> Any: ...

    async def pages(self, path: str, parse_item: Callable[[Any], dict[str, Any] | None], tally: dict[str, int] | None = None) -> list[dict[str, Any]]: ...


def repo_api_path(repository: str, path: str) -> str:
    if re_outside(path):
        raise RuntimeError("GitHub calls are restricted to the configured repository")
    return f"repos/{repository}/{path}" if path else f"repos/{repository}"


def re_outside(path: str) -> bool:
    import re

    return bool(re.search(r"^/|^[a-z]+:|(^|/)\.\.?(/|\?|$)", path, re.I))


async def github_api(commands: GhCommands, path: str, *flags: str) -> Any:
    full = repo_api_path(commands.repository, path)
    return await commands.gh(["api", full, *flags])