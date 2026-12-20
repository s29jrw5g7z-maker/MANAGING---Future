"""Main GIGO loop: listeners, risk exits, honesty, callouts. Paper unless TRADING_MODE=live."""
from __future__ import annotations

import asyncio
import logging
import time

from . import callout, db, executor, helius, honesty, mirror, risk, velocity
from .config import CONFIG
from .providers import PROVIDERS

logger = logging.getLogger("gigo.loop")
LISTENER = helius.Listener()


async def watch_risk() -> None:
    positions = db.rows("SELECT * FROM positions WHERE status='open'")
    for pos in positions:
        mint = pos["mint"]
        try:
            price = await PROVIDERS.price_of(mint)
        except Exception:  # noqa: BLE001
            price = None
        if not price:
            continue
        updated = risk.update_peak(mint, float(price))
        if not updated:
            continue
        reason = risk.exit_reason(updated, float(price))
        if reason:
            await executor.fast_sell(mint, 100.0, float(price), reason)


async def watch_callouts() -> None:
    rows = db.rows("SELECT mint, entry_price, opened_ts FROM positions WHERE status='open'")
    now = time.time()
    for row in rows:
        if now - float(row["opened_ts"]) > CONFIG.callout_window_s:
            continue
        price = await PROVIDERS.price_of(row["mint"])
        if not price or not row["entry_price"]:
            continue
        gain = ((float(price) - float(row["entry_price"])) / float(row["entry_price"])) * 100.0
        facts = await PROVIDERS.token_facts(row["mint"])
        facts["gain_15m_pct"] = gain
        liq = facts.get("liquidity_usd")
        prev = db.one(
            "SELECT liquidity FROM prices WHERE mint=? ORDER BY ts DESC LIMIT 1",
            (row["mint"],),
        )
        facts["liquidity_rising"] = bool(prev and liq is not None and float(liq) > float(prev["liquidity"] or 0))
        if liq is not None:
            with db.connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO prices(mint, ts, price, liquidity) VALUES (?, ?, ?, ?)",
                    (row["mint"], now, float(price), float(liq)),
                )
        await callout.maybe_call(facts, now)


async def on_wallet(swap: dict) -> None:
    await mirror.handle_swap(swap)


async def on_launch(launch: dict) -> None:
    if not velocity.enabled():
        return
    mint = launch.get("mint")
    if not mint:
        return
    extra = {"launch_ts": launch.get("launch_ts")}
    # Age window is 3-10 minutes; a fresh launch is stored and checked later by the loop.
    db.log_event("launch", "pumpfun launch seen", mint, extra)


async def run_forever() -> None:
    db.init_db()
    from . import memory

    memory.init_memory()
    listen = asyncio.create_task(
        LISTENER.run(mirror.enabled_addresses(), on_wallet, on_launch)
    )
    try:
        while True:
            try:
                await watch_risk()
                await honesty.evaluate()
                await watch_callouts()
            except Exception as exc:  # noqa: BLE001
                logger.info("loop cycle error: %s", type(exc).__name__)
            await asyncio.sleep(CONFIG.poll_seconds)
    finally:
        LISTENER.stop()
        listen.cancel()
