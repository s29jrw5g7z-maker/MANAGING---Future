"""Followed-wallet registry. Ships empty: no invented addresses."""
from __future__ import annotations

import re
import time

from . import db
from .config import CONFIG

ADDR_RE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")
TIERS = {"small", "mega"}
MEGA_WARNING = (
    "MEGA-wallet: dit account handelt groot en snel. Spiegelen kan je stack in seconden raken. "
    "Laat hem eerst 48 uur op papier lopen en zet live pas aan als jij dat zelf wilt."
)


def valid_address(addr: str) -> bool:
    if not ADDR_RE.fullmatch(addr or ""):
        return False
    try:
        from solders.pubkey import Pubkey

        Pubkey.from_string(addr)
    except Exception:  # noqa: BLE001
        return False
    return True


def clean_label(label: str) -> str:
    return re.sub(r"[\x00-\x1f]", " ", str(label or "")).strip()[:40]


def list_wallets() -> list[dict]:
    items = db.rows("SELECT * FROM wallets ORDER BY added_ts ASC")
    stats = {r["address"]: r for r in db.rows("SELECT * FROM wallet_stats")}
    now = time.time()
    out = []
    for item in items:
        st = stats.get(item["address"], {"trades": 0, "wins": 0, "pnl_sol": 0.0})
        trades = int(st["trades"] or 0)
        wins = int(st["wins"] or 0)
        out.append(
            {
                **item,
                "enabled": bool(item["enabled"]),
                "live_enabled": bool(item["live_enabled"]),
                "paper": now < float(item["paper_until"]) or not item["live_enabled"],
                "trades": trades,
                "wins": wins,
                "win_rate": (wins / trades * 100.0) if trades else 0.0,
                "pnl_sol": float(st["pnl_sol"] or 0.0),
            }
        )
    return out


def get(address: str) -> dict | None:
    return db.one("SELECT * FROM wallets WHERE address=?", (address,))


def add(address: str, label: str = "", tier: str = "small", confirm_mega: bool = False) -> str | None:
    address = (address or "").strip()
    tier = (tier or "small").strip().lower()
    if not valid_address(address):
        return "Geen geldig Solana-adres"
    if tier not in TIERS:
        return "tier moet small of mega zijn"
    if tier == "mega" and not confirm_mega:
        return MEGA_WARNING
    if get(address):
        return "Deze wallet staat er al in"
    now = time.time()
    paper_until = now + CONFIG.wallet_paper_hours * 3600.0
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO wallets(address, label, tier, enabled, live_enabled, added_ts, paper_until) "
            "VALUES (?, ?, ?, 1, 0, ?, ?)",
            (address, clean_label(label), tier, now, paper_until),
        )
        conn.execute(
            "INSERT OR IGNORE INTO wallet_stats(address, trades, wins, pnl_sol) VALUES (?, 0, 0, 0)",
            (address,),
        )
    db.log_event("wallet_add", f"wallet toegevoegd tier={tier}", detail={"address": address, "tier": tier})
    return None


def remove(address: str) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM wallets WHERE address=?", (address,))
        return cur.rowcount > 0


def set_enabled(address: str, enabled: bool, confirm_mega: bool = False) -> str | None:
    wallet = get(address)
    if not wallet:
        return "onbekende wallet"
    if enabled and wallet["tier"] == "mega" and not confirm_mega:
        return MEGA_WARNING
    with db.connect() as conn:
        conn.execute("UPDATE wallets SET enabled=? WHERE address=?", (1 if enabled else 0, address))
    return None


def set_live(address: str, live_enabled: bool) -> str | None:
    wallet = get(address)
    if not wallet:
        return "onbekende wallet"
    if live_enabled and time.time() < float(wallet["paper_until"]):
        return "eerst 48 uur papier; live kan daarna"
    with db.connect() as conn:
        conn.execute(
            "UPDATE wallets SET live_enabled=? WHERE address=?",
            (1 if live_enabled else 0, address),
        )
    return None


def execution_mode(wallet: dict | None) -> str:
    """Live only when global TRADING_MODE=live AND this wallet has live enabled AND paper window passed."""
    if not CONFIG.live_globally:
        return "paper"
    if not wallet:
        return "paper"
    if not wallet.get("live_enabled"):
        return "paper"
    if time.time() < float(wallet.get("paper_until") or 0):
        return "paper"
    return "live"


def record_result(address: str | None, pnl_sol: float, win: bool) -> None:
    if not address:
        return
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO wallet_stats(address, trades, wins, pnl_sol) VALUES (?, 0, 0, 0)",
            (address,),
        )
        conn.execute(
            "UPDATE wallet_stats SET trades=trades+1, wins=wins+?, pnl_sol=pnl_sol+? WHERE address=?",
            (1 if win else 0, pnl_sol, address),
        )
