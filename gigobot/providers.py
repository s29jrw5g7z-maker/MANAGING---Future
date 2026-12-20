"""Market facts from DexScreener, RugCheck, Helius RPC, optional GMGN. Fail closed on errors."""
from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from .config import CONFIG
from .gmgn import enrich as gmgn_enrich

logger = logging.getLogger("gigo.providers")
DEX = "https://api.dexscreener.com"
RUG = "https://api.rugcheck.xyz/v1"
_URLISH = re.compile(r"https?://\S+", re.I)


class ProviderError(RuntimeError):
    pass


def _safe(exc: BaseException) -> str:
    return _URLISH.sub("[rpc]", type(exc).__name__)


async def _get(url: str, headers: dict | None = None) -> Any:
    async with httpx.AsyncClient(timeout=12) as client:
        resp = await client.get(url, headers=headers or {})
        resp.raise_for_status()
        return resp.json()


async def dex_pair(mint: str) -> dict | None:
    data = await _get(f"{DEX}/latest/dex/tokens/{mint}")
    pairs = [p for p in (data.get("pairs") or []) if (p.get("baseToken") or {}).get("address") == mint]
    if not pairs:
        return None
    return max(pairs, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0))


async def rugcheck(mint: str) -> dict:
    headers = {}
    if CONFIG.rugcheck_api_key:
        headers["Authorization"] = f"Bearer {CONFIG.rugcheck_api_key}"
    return await _get(f"{RUG}/tokens/{mint}/report", headers)


async def rpc(method: str, params: list) -> Any:
    url = CONFIG.helius_http_url()
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            resp = await client.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            resp.raise_for_status()
            body = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise ProviderError(f"RPC {method}: {_safe(exc)}") from None
    if body.get("error"):
        raise ProviderError(f"RPC {method}: error")
    return body.get("result")


async def mint_authorities(mint: str) -> dict:
    result = await rpc("getAccountInfo", [mint, {"encoding": "jsonParsed"}])
    value = (result or {}).get("value") or {}
    parsed = ((value.get("data") or {}).get("parsed") or {}).get("info") or {}
    if not parsed:
        raise ProviderError("mint account missing")
    return {
        "mint_authority": parsed.get("mintAuthority"),
        "freeze_authority": parsed.get("freezeAuthority"),
        "supply": parsed.get("supply"),
        "decimals": parsed.get("decimals"),
    }


def _best_price(pair: dict | None) -> float | None:
    if not pair or pair.get("priceUsd") in (None, ""):
        return None
    try:
        return float(pair["priceUsd"])
    except (TypeError, ValueError):
        return None


async def token_facts(mint: str) -> dict:
    """Collect facts used by FILTER, MEMORY, velocity and callouts. Missing stays missing."""
    facts: dict[str, Any] = {"mint": mint}
    pair = None
    try:
        pair = await dex_pair(mint)
    except Exception as exc:  # noqa: BLE001
        logger.info("dexscreener failed: %s", type(exc).__name__)
        facts["dex_error"] = type(exc).__name__
    if pair:
        facts["symbol"] = (pair.get("baseToken") or {}).get("symbol")
        facts["price"] = _best_price(pair)
        facts["market_cap_usd"] = pair.get("marketCap") or pair.get("fdv")
        facts["liquidity_usd"] = (pair.get("liquidity") or {}).get("usd")
        facts["first_hour_pct"] = (pair.get("priceChange") or {}).get("h1")
        facts["buys_h1"] = (pair.get("txns") or {}).get("h1", {}).get("buys")
        facts["sells_h1"] = (pair.get("txns") or {}).get("h1", {}).get("sells")
        created = pair.get("pairCreatedAt")
        if created:
            facts["pair_created_ms"] = created

    try:
        auth = await mint_authorities(mint)
        facts["mint_authority"] = auth.get("mint_authority")
        facts["freeze_authority"] = auth.get("freeze_authority")
        facts["supply"] = auth.get("supply")
    except Exception as exc:  # noqa: BLE001
        facts["rpc_error"] = _safe(exc)

    try:
        report = await rugcheck(mint)
        facts["creator"] = report.get("creator") or "missing"
        facts["rugged"] = report.get("rugged")
        top = report.get("topHolders") or []
        if top:
            facts["top10_pct"] = sum(float(h.get("pct") or 0) for h in top[:10])
        risks = report.get("risks") or []
        facts["rug_risks"] = [r.get("name") for r in risks if isinstance(r, dict)]
    except Exception as exc:  # noqa: BLE001
        facts["rug_error"] = type(exc).__name__

    extra = await gmgn_enrich(mint)
    for key, value in extra.items():
        facts.setdefault(key, value)
    return facts


async def price_of(mint: str) -> float | None:
    try:
        pair = await dex_pair(mint)
    except Exception:  # noqa: BLE001
        return None
    return _best_price(pair)


class LiveProviders:
    token_facts = staticmethod(token_facts)
    price_of = staticmethod(price_of)


PROVIDERS = LiveProviders()
