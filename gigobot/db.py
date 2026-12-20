"""SQLite persistence for GIGO BOT v2. Paths come from config, never from user HTML."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from .config import CONFIG, KNOWN_RUG_MINT

SCHEMA = """
CREATE TABLE IF NOT EXISTS wallets (
    address TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    tier TEXT NOT NULL DEFAULT 'small',
    enabled INTEGER NOT NULL DEFAULT 1,
    live_enabled INTEGER NOT NULL DEFAULT 0,
    added_ts REAL NOT NULL,
    paper_until REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS blocklist (
    mint TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    added_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS memory (
    record_id TEXT PRIMARY KEY,
    pattern TEXT NOT NULL,
    token_facts TEXT NOT NULL,
    entry_reason TEXT NOT NULL,
    result TEXT NOT NULL,
    lesson TEXT NOT NULL,
    timestamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watches (
    mint TEXT PRIMARY KEY,
    first_ts REAL NOT NULL,
    score INTEGER NOT NULL,
    record_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS positions (
    mint TEXT PRIMARY KEY,
    symbol TEXT,
    source TEXT NOT NULL,
    wallet TEXT,
    mode TEXT NOT NULL,
    size_sol REAL NOT NULL,
    tokens REAL NOT NULL,
    entry_price REAL NOT NULL,
    peak_price REAL NOT NULL,
    trailing_armed INTEGER NOT NULL DEFAULT 0,
    opened_ts REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    mint TEXT NOT NULL,
    symbol TEXT,
    side TEXT NOT NULL,
    pct REAL,
    size_sol REAL,
    price REAL,
    pnl_pct REAL,
    mode TEXT NOT NULL,
    source TEXT,
    wallet TEXT,
    reason TEXT,
    latency_ms REAL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    mint TEXT,
    reason TEXT,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS skips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    mint TEXT NOT NULL,
    price REAL,
    record_id TEXT,
    match_score INTEGER,
    evaluated INTEGER NOT NULL DEFAULT 0,
    outcome TEXT,
    later_price REAL
);
CREATE TABLE IF NOT EXISTS stops (
    mint TEXT PRIMARY KEY,
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS callouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    mint TEXT NOT NULL,
    text TEXT NOT NULL,
    posted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS prices (
    mint TEXT NOT NULL,
    ts REAL NOT NULL,
    price REAL NOT NULL,
    liquidity REAL,
    PRIMARY KEY (mint, ts)
);
CREATE TABLE IF NOT EXISTS wallet_stats (
    address TEXT PRIMARY KEY,
    trades INTEGER NOT NULL DEFAULT 0,
    wins INTEGER NOT NULL DEFAULT 0,
    pnl_sol REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS launches (
    mint TEXT PRIMARY KEY,
    launch_ts REAL NOT NULL,
    scanned INTEGER NOT NULL DEFAULT 0
);
"""


def connect() -> sqlite3.Connection:
    path = Path(CONFIG.db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT OR IGNORE INTO blocklist(mint, reason, added_ts) VALUES (?, ?, ?)",
            (KNOWN_RUG_MINT, "known multi-wallet rugpull", time.time()),
        )
        conn.execute(
            "INSERT OR IGNORE INTO settings(key, value) VALUES ('velocity_enabled', '0')"
        )
        conn.execute(
            "INSERT OR IGNORE INTO settings(key, value) VALUES ('desk_paused_until', '0')"
        )
        conn.execute(
            "INSERT OR IGNORE INTO settings(key, value) VALUES ('loss_streak', '0')"
        )


def get_setting(key: str, default: str = "") -> str:
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def log_event(kind: str, reason: str, mint: str | None = None, detail: dict | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO events(ts, kind, mint, reason, detail) VALUES (?, ?, ?, ?, ?)",
            (time.time(), kind, mint, reason, json.dumps(detail or {})),
        )


def rows(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def one(sql: str, params: tuple = ()) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None
