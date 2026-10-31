"""
ui.py — Console trace helpers (PROVIDED).

An agent you cannot observe is an agent you cannot debug. Every step of the
loop is printed: what the model decided, which tool ran, what came back.
"""

from __future__ import annotations

import os
import sys

_COLORS = {
    "user": "\033[1;37m",     # bold white
    "thought": "\033[36m",    # cyan
    "action": "\033[33m",     # yellow
    "observation": "\033[32m",  # green
    "final": "\033[1;35m",    # bold magenta
    "warning": "\033[1;31m",  # bold red
    "info": "\033[2m",        # dim
}
_RESET = "\033[0m"
_USE_COLOR = sys.stdout.isatty() and os.getenv("NO_COLOR") is None

MAX_PREVIEW = int(os.getenv("TRACE_PREVIEW_CHARS", "300"))


def _shorten(text: str, limit: int = MAX_PREVIEW) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def trace(kind: str, text: str, step: int | None = None, full: bool = False) -> None:
    """Print one trace line.

    kind: user | thought | action | observation | final | warning | info
    full: print the whole text instead of a one-line preview (used for final answers)
    """
    label = kind.upper().ljust(11)
    prefix = f"[{step:02d}] " if step is not None else "     "
    body = str(text).strip() if full else _shorten(text)
    if _USE_COLOR:
        print(f"{prefix}{_COLORS.get(kind, '')}{label}{_RESET} {body}")
    else:
        print(f"{prefix}{label} {body}")


def banner(title: str) -> None:
    line = "=" * max(60, len(title) + 4)
    print(f"\n{line}\n  {title}\n{line}")
