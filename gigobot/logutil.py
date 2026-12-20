"""Structured single-line LOGGER events. Never logs secrets or RPC URLs."""
from __future__ import annotations

import logging
import re

logger = logging.getLogger("gigo")

_SECRETISH = re.compile(
    r"(https?://\S+|api[-_]?key=\S+|Bearer\s+\S+)",
    re.I,
)


def _clean(value: object) -> str:
    text = str(value).replace("\n", " ").replace("\r", " ")
    return _SECRETISH.sub("[redacted]", text)


def event(kind: str, **fields: object) -> str:
    """One log line: GIGO event=KIND key=value ..."""
    parts = [f"GIGO event={_clean(kind).upper()}"]
    for key, value in fields.items():
        if value is None:
            continue
        parts.append(f"{key}={_clean(value)}")
    line = " ".join(parts)
    logger.info(line)
    return line
