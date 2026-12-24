"""Small helpers shared by the tools: address parsing, string cleaning, output bounding."""
from __future__ import annotations

import json
import re
from typing import Any

MAX_ADDR = (1 << 64) - 1

# C0/C1 control characters (keeps nothing, including newline and ESC) and the
# Unicode bidi / zero-width characters that can hide text from a human reader.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


class ToolError(Exception):
    """A problem with the arguments or the artifact. Reported as an isError tool result."""


def clean(value: Any, limit: int = 160) -> str:
    """Make a string that came out of a file safe to hand to a model.

    Map files and crash logs are data from outside. Symbol names can hold any
    text, so control characters are dropped and long values are cut. This does
    not make text trustworthy; the tool descriptions also say it is data.
    """
    s = _ANSI.sub("", str(value))
    s = _CONTROL.sub("?", s)
    if len(s) > limit:
        s = s[: limit - 3] + "..."
    return s


def parse_addr(value: Any, what: str = "address") -> int:
    """Accept an int or a string such as '0x400d1234', '400d1234h' is not accepted."""
    if isinstance(value, bool):
        raise ToolError(f"{what} must be a number or hex string")
    if isinstance(value, int):
        n = value
    elif isinstance(value, str):
        s = value.strip().replace("_", "")
        try:
            n = int(s, 16) if s.lower().startswith("0x") else int(s, 10)
        except ValueError:
            raise ToolError(f"{what} is not a number: {clean(value, 40)!r}") from None
    else:
        raise ToolError(f"{what} must be a number or hex string")
    if not 0 <= n <= MAX_ADDR:
        raise ToolError(f"{what} is out of the 64-bit range")
    return n


def hx(n: int | None, width: int = 8) -> str | None:
    if n is None:
        return None
    return f"0x{n:0{width}x}"


def basename(path: str) -> str:
    """File name of a linker path, keeping an archive member suffix: 'a/b/libc.a(printf.o)' -> 'libc.a(printf.o)'."""
    p = path.strip().replace("\\", "/")
    # An archive member is written as path/lib.a(member.o); the member itself has no slash.
    if p.endswith(")") and "(" in p:
        head, _, member = p.rpartition("(")
        return head.rsplit("/", 1)[-1] + "(" + member
    return p.rsplit("/", 1)[-1]


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=True, separators=(",", ":"), sort_keys=False)
