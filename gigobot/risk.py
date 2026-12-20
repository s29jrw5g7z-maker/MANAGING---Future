"""Stops, trailing exits, re-entry cooldown, never-average-down, loss-streak pause."""
from __future__ import annotations

import time

from . import db
from .config import CONFIG
from .logutil import event


def paused_until() -> float:
    try:
        return float(db.get_setting("desk_paused_until", "0") or 0)
    except ValueError:
        return 0.0


def is_paused(now: float | None = None) -> bool:
    now = time.time() if now is None else now
    return now < paused_until()


def record_closed_trade(pnl_pct: float, mint: str, reason: str, now: float | None = None) -> None:
    now = time.time() if now is None else now
    if reason in ("stop_loss", "hard_stop", "trailing_stop"):
        with db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO stops(mint, ts) VALUES (?, ?)",
                (mint, now),
            )
    streak = int(db.get_setting("loss_streak", "0") or 0)
    if pnl_pct < 0:
        streak += 1
    else:
        streak = 0
    db.set_setting("loss_streak", str(streak))
    if streak >= CONFIG.loss_streak_pause:
        until = now + CONFIG.loss_streak_pause_s
        db.set_setting("desk_paused_until", str(until))
        db.set_setting("loss_streak", "0")
        event("PAUSE", reason="loss_streak", detail=f"{CONFIG.loss_streak_pause} losses", until=int(until))
        db.log_event("pause", f"{CONFIG.loss_streak_pause} losing trades in a row")


def reentry_blocked(mint: str, now: float | None = None) -> str | None:
    now = time.time() if now is None else now
    row = db.one("SELECT ts FROM stops WHERE mint=?", (mint,))
    if not row:
        return None
    elapsed = now - float(row["ts"])
    if elapsed < CONFIG.reentry_cooldown_s:
        return f"no re-entry within {CONFIG.reentry_cooldown_s}s of a stop"
    return None


def already_open(mint: str) -> bool:
    row = db.one("SELECT mint FROM positions WHERE mint=? AND status='open'", (mint,))
    return row is not None


def buy_blocked(mint: str, now: float | None = None) -> str | None:
    now = time.time() if now is None else now
    if is_paused(now):
        return "desk paused after losing streak"
    if already_open(mint):
        return "never average down: position already open"
    return reentry_blocked(mint, now)


def update_peak(mint: str, price: float) -> dict | None:
    pos = db.one("SELECT * FROM positions WHERE mint=? AND status='open'", (mint,))
    if not pos:
        return None
    peak = max(float(pos["peak_price"]), price)
    entry = float(pos["entry_price"])
    pnl_pct = ((price - entry) / entry) * 100.0 if entry else 0.0
    armed = bool(pos["trailing_armed"]) or pnl_pct >= CONFIG.trail_activate_pct
    with db.connect() as conn:
        conn.execute(
            "UPDATE positions SET peak_price=?, trailing_armed=? WHERE mint=?",
            (peak, 1 if armed else 0, mint),
        )
    pos["peak_price"] = peak
    pos["trailing_armed"] = armed
    pos["pnl_pct"] = pnl_pct
    return pos


def exit_reason(pos: dict, price: float) -> str | None:
    entry = float(pos["entry_price"])
    peak = max(float(pos["peak_price"]), price)
    pnl_pct = ((price - entry) / entry) * 100.0 if entry else 0.0
    if pnl_pct <= CONFIG.stop_loss_pct:
        return "hard_stop"
    armed = bool(pos["trailing_armed"]) or pnl_pct >= CONFIG.trail_activate_pct
    if armed and peak:
        drop = ((price - peak) / peak) * 100.0
        if drop <= -CONFIG.trail_drop_pct:
            return "trailing_stop"
    return None
