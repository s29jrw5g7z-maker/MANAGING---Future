"""BUY path: FILTER -> MEMORY -> AI -> RISK -> EXECUTOR. SELL skips AI and FILTER."""
from __future__ import annotations

from . import ai, db, executor, filter as hard_filter, memory, risk, swap, wallets
from .logutil import event
from .providers import PROVIDERS


async def consider_buy(
    mint: str,
    source: str,
    facts: dict | None = None,
    wallet_address: str | None = None,
    size_sol: float | None = None,
) -> dict:
    facts = dict(facts or {})
    facts.setdefault("mint", mint)
    if "price" not in facts or facts.get("price") in (None, "", "missing"):
        fetched = await PROVIDERS.token_facts(mint)
        facts = {**fetched, **{k: v for k, v in facts.items() if v not in (None, "", "missing")}}

    blocked = risk.buy_blocked(mint)
    if blocked:
        event("SKIP", mint=mint, reason=blocked, source=source)
        db.log_event("skip", blocked, mint)
        return {"outcome": "skip", "reason": blocked}

    filt = hard_filter.run(facts)
    if not filt["ok"]:
        return {"outcome": "kill", "reason": filt["rule"], "detail": filt.get("detail")}

    mem = memory.evaluate(facts)
    if mem["decision"] != "CLEAR":
        return {"outcome": mem["decision"].lower(), "reason": mem["reason"], "memory": mem}

    verdict = await ai.check(facts)
    if not verdict.get("ok"):
        db.log_event("skip", verdict.get("reason") or "ai", mint)
        return {"outcome": "skip", "reason": verdict.get("reason"), "ai": verdict}

    wallet = wallets.get(wallet_address) if wallet_address else None
    mode = wallets.execution_mode(wallet) if wallet_address else "paper"
    if not wallet_address:
        from .config import CONFIG

        mode = "live" if CONFIG.live_globally else "paper"
        if mode == "live" and not CONFIG.solana_private_key:
            mode = "paper"

    price = facts.get("price")
    try:
        price = float(price)
    except (TypeError, ValueError):
        event("SKIP", mint=mint, reason="missing_price", source=source)
        return {"outcome": "skip", "reason": "missing_price"}

    size = size_sol if size_sol is not None else executor.size_for(source)
    swapped = False
    if mode == "live":
        from .config import CONFIG

        if not CONFIG.live_globally or not CONFIG.solana_private_key:
            event("SKIP", mint=mint, reason="live_not_ready", source=source)
            return {"outcome": "skip", "reason": "live_not_ready"}
        try:
            await swap.BUY(mint, size)
            swapped = True
        except Exception as exc:  # noqa: BLE001
            event("SKIP", mint=mint, reason="live_buy_failed", detail=type(exc).__name__, source=source)
            db.log_event("skip", f"live_buy_failed:{type(exc).__name__}", mint)
            return {"outcome": "skip", "reason": "live_buy_failed"}

    opened = executor.open_position(
        mint,
        str(facts.get("symbol") or mint[:6]),
        size,
        price,
        source,
        wallet_address,
        mode,
        swapped=swapped,
    )
    if not opened.get("ok"):
        return {"outcome": "skip", "reason": opened.get("reason") or "open_failed"}
    return {"outcome": "bought", "mode": mode, "order": opened, "memory": mem}


async def mirror_sell(
    mint: str,
    pct: float,
    price: float | None,
    facts: dict | None = None,
    wallet: str | None = None,
) -> dict:
    """Fast-path sell: no AI, no FILTER. Mirrors the followed wallet's sold percentage."""
    return await executor.fast_sell(mint, pct, price, "mirror_sell", facts, wallet=wallet)
