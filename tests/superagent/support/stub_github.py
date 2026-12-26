from __future__ import annotations

from typing import Any, Callable

from superagent.infra.commands import repo_api_path, valid_items


class StubGithubCommands:
    repository = "acme/widgets"

    def __init__(self) -> None:
        self.gh_responses: list[Any] = []
        self.gh_calls: list[list[str]] = []
        self.pages_responses: dict[str, list[Any]] = {}

    def enqueue_gh(self, *responses: Any) -> None:
        self.gh_responses.extend(responses)

    async def gh(self, args: list[str]) -> Any:
        self.gh_calls.append(list(args))
        if not self.gh_responses:
            raise RuntimeError(f"unexpected gh call: {args}")
        return self.gh_responses.pop(0)

    async def api(self, _schema: Any, path: str, *flags: str) -> Any:
        from superagent.infra.commands import repo_api_path

        full = repo_api_path(self.repository, path)
        return await self.gh(["api", full, *flags])

    async def pages(
        self,
        path: str,
        parse_item: Callable[[Any], dict[str, Any] | None],
        tally: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        items = self.pages_responses.get(path, [])
        flat: list[Any] = []
        if items and isinstance(items[0], list):
            for page in items:
                flat.extend(page)
        else:
            flat = list(items)
        return valid_items(parse_item, flat, tally)