"""Persistent mint blocklist, pre-seeded with the known multi-wallet rugpull mint."""
from __future__ import annotations

import time

from . import db
from .config import KNOWN_RUG_MINT


def list_mints() -> list[dict]:
    return db.rows("SELECT mint, reason, added_ts FROM blocklist ORDER BY added_ts ASC")


def contains(mint: str) -> bool:
    if not mint:
        return False
    row = db.one("SELECT mint FROM blocklist WHERE mint=?", (mint,))
    return row is not None


def add(mint: str, reason: str = "manual") -> str | None:
    mint = (mint or "").strip()
    if not mint:
        return "mint ontbreekt"
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO blocklist(mint, reason, added_ts) VALUES (?, ?, ?)",
            (mint, (reason or "manual")[:200], time.time()),
        )
    db.log_event("blocklist_add", reason or "manual", mint)
    return None


def remove(mint: str) -> str | None:
    if mint == KNOWN_RUG_MINT:
        return "de bekende rugpull-mint blijft op de lijst"
    with db.connect() as conn:
        conn.execute("DELETE FROM blocklist WHERE mint=?", (mint,))
    return None


def seed() -> None:
    add(KNOWN_RUG_MINT, "known multi-wallet rugpull")
