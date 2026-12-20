"""Market facts from DexScreener, RugCheck, Helius RPC, optional GMGN. Fail closed on errors."""
from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx

from .config import CONFIG, PUMPFUN_PROGRAM
from .gmgn import enrich as gmgn_enrich

logger = logging.getLogger("gigo.providers")
DEX = "https://api.dexscreener.com"
RUG = "https://api.rugcheck.xyz/v1"
GECKO = "https://api.geckoterminal.com/api/v2"
_URLISH = re.compile(r"https?://\S+", re.I)
_PCT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
INITIAL_REAL_TOKEN = 793_100_000_000_000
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


def _pct_from_risk(risks: list, needle: str) -> float | None:
    for risk in risks:
        if not isinstance(risk, dict):
            continue
        name = str(risk.get("name") or "").lower()
        if needle not in name:
            continue
        blob = " ".join(str(risk.get(k) or "") for k in ("value", "description", "name"))
        match = _PCT.search(blob)
        if match:
            return float(match.group(1))
        try:
            return float(risk.get("score"))
        except (TypeError, ValueError):
            continue
    return None


def _bundled_pct(report: dict, supply: float | None) -> float | None:
    if "graphInsidersDetected" not in report:
        return None
    networks = report.get("insiderNetworks")
    if not networks:
        if report.get("graphInsidersDetected"):
            return None
        return 0.0
    held = 0.0
    for net in networks:
        if not isinstance(net, dict) or net.get("currentHolding") is None:
            return None
        held += float(net["currentHolding"])
    if not supply:
        return None
    return held / float(supply) * 100.0


def _creator_pct(report: dict, creator: str | None) -> float | None:
    if not creator:
        return None
    for holder in report.get("topHolders") or []:
        owner = holder.get("owner") or holder.get("address")
        if owner == creator and holder.get("pct") is not None:
            try:
                return float(holder["pct"])
            except (TypeError, ValueError):
                return None
    return None


async def _dev_funder(creator: str) -> str | None:
    try:
        sigs = await rpc("getSignaturesForAddress", [creator, {"limit": 20}])
    except Exception:  # noqa: BLE001
        return None
    if not sigs:
        return None
    for row in reversed(list(sigs)):
        sig = row.get("signature")
        if not sig:
            continue
        try:
            tx = await rpc(
                "getTransaction",
                [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}],
            )
        except Exception:  # noqa: BLE001
            continue
        if not tx:
            continue
        keys = []
        for key in (((tx.get("transaction") or {}).get("message") or {}).get("accountKeys") or []):
            keys.append(key.get("pubkey") if isinstance(key, dict) else str(key))
        meta = tx.get("meta") or {}
        pre = meta.get("preBalances") or []
        post = meta.get("postBalances") or []
        if creator not in keys:
            continue
        idx = keys.index(creator)
        if idx >= len(pre) or idx >= len(post):
            continue
        if float(post[idx]) <= float(pre[idx]):
            continue
        for i, key in enumerate(keys):
            if i == idx or i >= len(pre) or i >= len(post):
                continue
            if float(post[i]) < float(pre[i]) and key:
                return str(key)
    return None


async def _curve_pct(mint: str) -> float | None:
    try:
        from solders.pubkey import Pubkey

        mint_pk = Pubkey.from_string(mint)
        program = Pubkey.from_string(PUMPFUN_PROGRAM)
        pda, _ = Pubkey.find_program_address([b"bonding-curve", bytes(mint_pk)], program)
        result = await rpc("getAccountInfo", [str(pda), {"encoding": "base64"}])
    except Exception:  # noqa: BLE001
        return None
    value = (result or {}).get("value") or {}
    data = value.get("data")
    raw = None
    if isinstance(data, list) and data:
        import base64

        try:
            raw = base64.b64decode(data[0])
        except Exception:  # noqa: BLE001
            return None
    if not raw or len(raw) < 40:
        return None
    real_token = int.from_bytes(raw[24:32], "little")
    if INITIAL_REAL_TOKEN <= 0:
        return None
    filled = (1.0 - (real_token / INITIAL_REAL_TOKEN)) * 100.0
    return max(0.0, min(100.0, filled))


async def _unique_buyers(mint: str) -> tuple[int | None, int | None, int | None]:
    try:
        pools = await _get(f"{GECKO}/networks/solana/tokens/{mint}/pools")
        rows = pools.get("data") or []
        if not rows:
            return None, None, None
        pool = rows[0].get("id") or ""
        pool_addr = pool.split("_")[-1] if pool else ""
        if not pool_addr:
            return None, None, None
        trades = await _get(f"{GECKO}/networks/solana/pools/{pool_addr}/trades")
    except Exception:  # noqa: BLE001
        return None, None, None
    buyers: set[str] = set()
    buys = 0
    sells = 0
    for item in trades.get("data") or []:
        attrs = item.get("attributes") or {}
        kind = str(attrs.get("kind") or "").lower()
        wallet = attrs.get("tx_from_address") or attrs.get("maker")
        if kind == "buy":
            buys += 1
            if wallet:
                buyers.add(str(wallet))
        elif kind == "sell":
            sells += 1
    unique = len(buyers) if buyers else None
    return unique, (buys or None), (sells or None)


async def token_facts(mint: str) -> dict:
    """Collect facts used by FILTER, MEMORY, velocity and callouts. Missing stays missing."""
    facts: dict[str, Any] = {"mint": mint}
    pair = None
    try:
        pair = await dex_pair(mint)
    except Exception as exc:  # noqa: BLE001
        logger.info("dexscreener failed: %s", type(exc).__name__)
        facts["dex_error"] = type(exc).__name__
    created_ts = None
    if pair:
        facts["symbol"] = (pair.get("baseToken") or {}).get("symbol")
        facts["price"] = _best_price(pair)
        facts["market_cap_usd"] = pair.get("marketCap") or pair.get("fdv")
        facts["liquidity_usd"] = (pair.get("liquidity") or {}).get("usd")
        created = pair.get("pairCreatedAt")
        if created:
            facts["pair_created_ms"] = created
            created_ts = float(created) / 1000.0
            facts["pair_created_ts"] = created_ts
        txns = pair.get("txns") or {}
        window = txns.get("m5") or txns.get("h1") or {}
        if window.get("buys") is not None:
            facts["buys"] = window.get("buys")
        if window.get("sells") is not None:
            facts["sells"] = window.get("sells")
        h1 = (pair.get("priceChange") or {}).get("h1")
        age = (time.time() - created_ts) if created_ts else None
        if age is not None and age > 3600:
            facts["in_first_hour"] = False
        elif h1 is not None:
            facts["first_hour_pct"] = h1
            if age is not None:
                facts["in_first_hour"] = True

    try:
        auth = await mint_authorities(mint)
        facts["mint_authority"] = auth.get("mint_authority")
        facts["freeze_authority"] = auth.get("freeze_authority")
        facts["supply"] = auth.get("supply")
    except Exception as exc:  # noqa: BLE001
        facts["rpc_error"] = _safe(exc)

    supply = None
    try:
        supply = float(facts["supply"]) if facts.get("supply") not in (None, "") else None
    except (TypeError, ValueError):
        supply = None

    try:
        report = await rugcheck(mint)
        creator = report.get("creator")
        if creator:
            facts["creator"] = creator
        if "rugged" in report:
            facts["rugged"] = report.get("rugged")
        top = report.get("topHolders") or []
        if top:
            facts["top10_pct"] = sum(float(h.get("pct") or 0) for h in top[:10])
        risks = report.get("risks") or []
        facts["rug_risks"] = [r.get("name") for r in risks if isinstance(r, dict)]
        bundled = _bundled_pct(report, supply)
        if bundled is not None:
            facts["bundled_block0_pct"] = bundled
        snipers = _pct_from_risk(risks, "snip")
        if snipers is not None:
            facts["sniper_pct"] = snipers
        dev_pct = _creator_pct(report, creator if isinstance(creator, str) else None)
        if dev_pct is not None:
            facts["dev_pct"] = dev_pct
            facts["creator_holds"] = dev_pct > 0
        if isinstance(creator, str) and creator:
            funder = await _dev_funder(creator)
            if funder:
                facts["dev_funder"] = funder
    except Exception as exc:  # noqa: BLE001
        facts["rug_error"] = type(exc).__name__

    curve = await _curve_pct(mint)
    if curve is not None:
        facts["curve_pct"] = curve

    unique, buys, sells = await _unique_buyers(mint)
    if unique is not None:
        facts["unique_buyers"] = unique
    if facts.get("buys") is None and buys is not None:
        facts["buys"] = buys
    if facts.get("sells") is None and sells is not None:
        facts["sells"] = sells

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
