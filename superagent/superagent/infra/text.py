from __future__ import annotations

import re

IM_WORDS = 100
NOTE_WORDS = 30


def word_count(text: str) -> int:
    count = 0
    for segment in re.finditer(r"[\w\u4e00-\u9fff]+", text):
        if segment.group(0):
            count += 1
    return count


def checked_im_text(text: str) -> str:
    count = word_count(text)
    if count > IM_WORDS:
        raise RuntimeError(
            f"IM message has {count} words; maximum is {IM_WORDS}. "
            "Rewrite as a short high-level update. Do not split it into multiple messages."
        )
    return text


def fill(template: str, values: dict[str, str]) -> str:
    def repl(match: re.Match[str]) -> str:
        return values.get(match.group(1), "")

    return re.sub(r"\{(\w+)\}", repl, template)


def same_name(a: str, b: str) -> bool:
    return a.lower() == b.lower()


def escape_reg_exp(text: str) -> str:
    return re.escape(text)