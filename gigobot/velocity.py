"""Early Velocity Scanner: Pump.fun tokens 3-10 minutes after launch."""
from __future__ import annotations

import time

from . import alerts, db, pipeline
from .config import CONFIG
from .logutil import event
from .providers import PROVIDERS


def enabled() -> bool:
    return db.get_setting("velocity_enabled", "0") == "1"


def set_enabled(on: bool) -> None:
    db.set_setting("velocity_enabled", "1" if on else "0")
    db.log_event("velocity", "aan" if on else "uit")


def criteria(facts: dict, now: float | None = None) -> str | None:
    """Return a reject reason, or None if the coin passes every velocity rule. Fail closed."""
    now = time.time() if now is None else now
    launch = facts.get("launch_ts") or facts.get("pair_created_ts")
    if launch in (None, "", "missing"):
        created_ms = facts.get("pair_created_ms")
        if created_ms not in (None, "", "missing"):
            launch = float(created_ms) / 1000.0
    if launch in (None, "", "missing"):
        return "missing launch time"
    age = now - float(launch)
    if age < CONFIG.velocity_min_age_s or age > CONFIG.velocity_max_age_s:
        return f"age {age:.0f}s outside {CONFIG.velocity_min_age_s}-{CONFIG.velocity_max_age_s}s"

    buyers = facts.get("unique_buyers")
    if buyers in (None, "", "missing"):
        return "missing unique buyers"
    if int(buyers) < CONFIG.velocity_min_buyers:
        return f"unique buyers {buyers} < {CONFIG.velocity_min_buyers}"

    buys, sells = facts.get("buys"), facts.get("sells")
    if buys in (None, "", "missing") or sells in (None, "", "missing"):
        return "missing buy/sell counts"
    sells_n = float(sells)
    ratio = float(buys) / sells_n if sells_n else float(buys)
    if ratio <= CONFIG.velocity_min_buy_sell_ratio:
        return f"buy/sell ratio {ratio:.2f} <= {CONFIG.velocity_min_buy_sell_ratio}"

    curve = facts.get("curve_pct")
    if curve in (None, "", "missing"):
        return "missing bonding curve"
    curve = float(curve)
    if curve < CONFIG.velocity_curve_min or curve > CONFIG.velocity_curve_max:
        return f"curve {curve:.1f}% outside {CONFIG.velocity_curve_min}-{CONFIG.velocity_curve_max}"

    mcap = facts.get("market_cap_usd")
    if mcap in (None, "", "missing"):
        return "missing market cap"
    mcap = float(mcap)
    if mcap < CONFIG.velocity_mcap_min or mcap > CONFIG.velocity_mcap_max:
        return f"mcap {mcap:.0f} outside {CONFIG.velocity_mcap_min}-{CONFIG.velocity_mcap_max}"

    dev = facts.get("dev_pct")
    creator_holds = facts.get("creator_holds")
    if dev in (None, "", "missing") and creator_holds in (None, "", "missing"):
        return "missing developer holdings"
    dumped = False
    if creator_holds is False:
        dumped = True
    if dev not in (None, "", "missing") and float(dev) >= CONFIG.velocity_max_dev_pct and creator_holds is not True:
        # still holding some is ok if under 5%; at/above 5% without explicit hold flag fails the dump rule
        if float(dev) >= CONFIG.velocity_max_dev_pct:
            dumped = True
    if creator_holds is True:
        dumped = False
    elif dev not in (None, "", "missing") and float(dev) < CONFIG.velocity_max_dev_pct:
        dumped = False
    if dumped:
        return "developer dump"
    return None


async def consider(facts: dict, now: float | None = None) -> dict:
    mint = facts.get("mint")
    if not enabled():
        return {"outcome": "off", "reason": "velocity scanner off"}
    why = criteria(facts, now)
    if why:
        event("SKIP", mint=mint, reason=why, source="velocity")
        db.log_event("skip", why, mint)
        return {"outcome": "skip", "reason": why}

    await alerts.send(
        f"🔥 EARLY VELOCITY ALERT {facts.get('symbol') or mint} "
        f"buyers={facts.get('unique_buyers')} mcap={facts.get('market_cap_usd')} curve={facts.get('curve_pct')}%"
    )
    db.log_event("velocity_alert", "EARLY VELOCITY ALERT", mint, facts)
    return await pipeline.consider_buy(mint, "velocity", facts)


async def scan_mint(mint: str, extra: dict | None = None) -> dict:
    facts = await PROVIDERS.token_facts(mint)
    if extra:
        facts.update(extra)
    return await consider(facts)
