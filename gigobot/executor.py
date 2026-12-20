"""Paper and live execution. Sells skip AI and log latency in milliseconds."""
from __future__ import annotations

import time

from . import db, risk, wallets
from .config import CONFIG
from .logutil import event
from .memory import record_loss


def open_position(
    mint: str,
    symbol: str,
    size_sol: float,
    price: float,
    source: str,
    wallet: str | None,
    mode: str,
) -> dict:
    tokens = (size_sol / price) if price else 0.0
    now = time.time()
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO positions(mint, symbol, source, wallet, mode, size_sol, tokens, "
            "entry_price, peak_price, trailing_armed, opened_ts, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 'open')",
            (mint, symbol, source, wallet, mode, size_sol, tokens, price, price, now),
        )
        conn.execute(
            "INSERT INTO trades(ts, mint, symbol, side, pct, size_sol, price, mode, source, wallet, reason) "
            "VALUES (?, ?, ?, 'buy', 100, ?, ?, ?, ?, ?, ?)",
            (now, mint, symbol, size_sol, price, mode, source, wallet, source),
        )
    event("BUY", mint=mint, symbol=symbol, mode=mode, size_sol=size_sol, source=source, wallet=wallet or "")
    db.log_event("buy", source, mint, {"mode": mode, "size_sol": size_sol})
    return {"ok": True, "mode": mode, "mint": mint, "size_sol": size_sol}


async def fast_sell(
    mint: str,
    pct: float,
    price: float | None,
    reason: str,
    facts: dict | None = None,
) -> dict:
    """Sell `pct` percent of the open position. No AI, no FILTER. Logs latency_ms."""
    t0 = time.perf_counter()
    pos = db.one("SELECT * FROM positions WHERE mint=? AND status='open'", (mint,))
    if not pos:
        latency_ms = (time.perf_counter() - t0) * 1000.0
        event("SELL", mint=mint, reason="no_position", latency_ms=f"{latency_ms:.2f}")
        return {"ok": False, "reason": "no_position", "latency_ms": latency_ms}

    pct = max(0.0, min(100.0, float(pct)))
    sell_tokens = float(pos["tokens"]) * (pct / 100.0)
    sell_size = float(pos["size_sol"]) * (pct / 100.0)
    px = float(price) if price not in (None, 0) else float(pos["entry_price"])
    entry = float(pos["entry_price"])
    pnl_pct = ((px - entry) / entry) * 100.0 if entry else 0.0
    pnl_sol = sell_size * pnl_pct / 100.0

    remaining_tokens = float(pos["tokens"]) - sell_tokens
    remaining_size = float(pos["size_sol"]) - sell_size
    closed = pct >= 99.999 or remaining_tokens <= 1e-12

    with db.connect() as conn:
        if closed:
            conn.execute("UPDATE positions SET status='closed', tokens=0, size_sol=0 WHERE mint=?", (mint,))
        else:
            conn.execute(
                "UPDATE positions SET tokens=?, size_sol=? WHERE mint=?",
                (remaining_tokens, remaining_size, mint),
            )
        conn.execute(
            "INSERT INTO trades(ts, mint, symbol, side, pct, size_sol, price, pnl_pct, mode, source, wallet, reason, latency_ms) "
            "VALUES (?, ?, ?, 'sell', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                time.time(),
                mint,
                pos["symbol"],
                pct,
                sell_size,
                px,
                pnl_pct,
                pos["mode"],
                pos["source"],
                pos["wallet"],
                reason,
                0.0,
            ),
        )

    latency_ms = (time.perf_counter() - t0) * 1000.0
    with db.connect() as conn:
        conn.execute(
            "UPDATE trades SET latency_ms=? WHERE id=(SELECT MAX(id) FROM trades)",
            (latency_ms,),
        )

    event(
        "SELL",
        mint=mint,
        pct=f"{pct:.2f}",
        reason=reason,
        latency_ms=f"{latency_ms:.2f}",
        pnl_pct=f"{pnl_pct:.2f}",
        mode=pos["mode"],
    )
    db.log_event("sell", reason, mint, {"pct": pct, "latency_ms": latency_ms, "pnl_pct": pnl_pct})

    if closed:
        risk.record_closed_trade(pnl_pct, mint, "stop_loss" if reason in ("hard_stop", "stop_loss") else reason)
        wallets.record_result(pos["wallet"], pnl_sol, pnl_pct > 0)
        if pnl_pct < 0:
            record_loss(
                mint,
                facts or {"mint": mint, "symbol": pos["symbol"]},
                pos["source"],
                pnl_pct,
                f"closed by {reason}",
            )

    return {
        "ok": True,
        "mint": mint,
        "pct": pct,
        "latency_ms": latency_ms,
        "pnl_pct": pnl_pct,
        "closed": closed,
        "mode": pos["mode"],
    }


def size_for(source: str) -> float:
    if source == "velocity":
        return CONFIG.velocity_size_sol
    return CONFIG.mirror_size_sol
