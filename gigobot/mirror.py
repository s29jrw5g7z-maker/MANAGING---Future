"""Wallet mirroring: copy buys through the full gate stack; sells take the fast path."""
from __future__ import annotations

from . import db, pipeline, wallets
from .logutil import event
from .providers import PROVIDERS


async def handle_swap(swap: dict) -> dict:
    address = swap.get("wallet")
    wallet = wallets.get(address or "")
    if not wallet or not wallet.get("enabled"):
        return {"outcome": "ignored", "reason": "wallet not enabled"}
    mint = swap.get("mint")
    side = swap.get("side")
    if not mint or side not in ("buy", "sell"):
        return {"outcome": "ignored", "reason": "unparsed swap"}

    if side == "sell":
        price = None
        try:
            price = await PROVIDERS.price_of(mint)
        except Exception:  # noqa: BLE001
            price = None
        result = await pipeline.mirror_sell(mint, float(swap.get("pct") or 100.0), price, wallet=address)
        return {"outcome": "sold" if result.get("ok") else "skip", **result}

    facts = await PROVIDERS.token_facts(mint)
    result = await pipeline.consider_buy(mint, "mirror", facts, wallet_address=address)
    if result.get("outcome") != "bought":
        event("SKIP", mint=mint, reason=result.get("reason"), source="mirror", wallet=address)
    return result


def enabled_addresses() -> list[str]:
    return [w["address"] for w in wallets.list_wallets() if w.get("enabled")]
