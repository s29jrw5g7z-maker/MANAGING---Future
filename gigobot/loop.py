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
        if price is None:
            continue
        price = float(price)
        if price <= 0:
            await executor.fast_sell(mint, 100.0, 0.0, "hard_stop")
            continue
        updated = risk.update_peak(mint, price)
        if not updated:
            continue
        reason = risk.exit_reason(updated, price)
        if reason:
            await executor.fast_sell(mint, 100.0, price, reason)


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
        first = db.one(
            "SELECT liquidity FROM prices WHERE mint=? AND ts>=? ORDER BY ts ASC LIMIT 1",
            (row["mint"], float(row["opened_ts"])),
        )
        if liq is not None:
            with db.connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO prices(mint, ts, price, liquidity) VALUES (?, ?, ?, ?)",
                    (row["mint"], now, float(price), float(liq)),
                )
        if not first or first.get("liquidity") is None or liq is None:
            facts["liquidity_rising"] = False
        else:
            facts["liquidity_rising"] = float(liq) > float(first["liquidity"])
        await callout.maybe_call(facts, now)


async def on_wallet(swap: dict) -> None:
    await mirror.handle_swap(swap)


async def on_launch(launch: dict) -> None:
    mint = launch.get("mint")
    launch_ts = launch.get("launch_ts")
    if not mint or launch_ts in (None, ""):
        return
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO launches(mint, launch_ts, scanned) VALUES (?, ?, 0)",
            (mint, float(launch_ts)),
        )
    db.log_event("launch", "pumpfun launch seen", mint, {"launch_ts": launch_ts})


async def scan_due_launches(now: float | None = None) -> None:
    if not velocity.enabled():
        return
    now = time.time() if now is None else now
    rows = db.rows("SELECT mint, launch_ts FROM launches WHERE scanned=0")
    for row in rows:
        age = now - float(row["launch_ts"])
        if age < CONFIG.velocity_min_age_s:
            continue
        mint = row["mint"]
        if age > CONFIG.velocity_max_age_s:
            with db.connect() as conn:
                conn.execute("UPDATE launches SET scanned=1 WHERE mint=?", (mint,))
            continue
        try:
            await velocity.scan_mint(mint, {"launch_ts": float(row["launch_ts"])})
        except Exception as exc:  # noqa: BLE001
            logger.info("velocity scan error: %s", type(exc).__name__)
            continue
        with db.connect() as conn:
            conn.execute("UPDATE launches SET scanned=1 WHERE mint=?", (mint,))


async def run_forever() -> None:
    db.init_db()
    from . import memory

    memory.init_memory()
    listen = asyncio.create_task(
        LISTENER.run(mirror.enabled_addresses, on_wallet, on_launch)
    )
    try:
        while True:
            try:
                await watch_risk()
                await honesty.evaluate()
                await watch_callouts()
                await scan_due_launches()
            except Exception as exc:  # noqa: BLE001
                logger.info("loop cycle error: %s", type(exc).__name__)
            await asyncio.sleep(CONFIG.poll_seconds)
    finally:
        LISTENER.stop()
        listen.cancel()
