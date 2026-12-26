from __future__ import annotations

import re

from superagent.infra.commands import CliError
from superagent.sources.host import health

RETRY_WINDOW_MS = 24 * 3600_000


def poll_failure(failures: int, threshold: int, error: object) -> dict[str, object] | None:
    if failures >= threshold:
        return health("error", "pollFailures", {"count": str(failures), "error": str(error)})
    return None


def github_deleted(error: object) -> bool:
    return isinstance(error, CliError) and error.code == 410


def included(raw: str) -> dict[str, str]:
    split = re.search(r"\r?\n\r?\n", raw)
    if split is None:
        raise RuntimeError("GitHub returned no HTTP headers")
    index = split.start()
    return {"headers": raw[:index], "body": raw[index:].strip()}