"""Optional GMGN enrichment. Falls back silently so Helius/DexScreener/RugCheck stay in charge."""
from __future__ import annotations

import logging

import httpx

from .config import CONFIG

logger = logging.getLogger("gigo.gmgn")
BASE = "https://gmgn.ai/defi/quotation/v1"


async def enrich(mint: str) -> dict:
    if not (CONFIG.gmgn_enabled or CONFIG.gmgn_api_key):
        return {}
    headers = {}
    if CONFIG.gmgn_api_key:
        headers["Authorization"] = f"Bearer {CONFIG.gmgn_api_key}"
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.get(f"{BASE}/tokens/sol/{mint}", headers=headers)
            if resp.status_code >= 400:
                return {}
            data = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.info("gmgn fallback: %s", type(exc).__name__)
        return {}
    token = data.get("data", {}).get("token") or data.get("token") or data.get("data") or {}
    if not isinstance(token, dict):
        return {}
    out = {}
    mapping = {
        "holder_count": "holder_count",
        "sniper_pct": "sniper_pct",
        "bundled_block0_pct": "bundled_block0_pct",
        "top10_pct": "top10_holder_rate",
        "dev_pct": "creator_percentage",
    }
    for dest, src in mapping.items():
        if token.get(src) is not None:
            out[dest] = token.get(src)
        elif token.get(dest) is not None:
            out[dest] = token.get(dest)
    return out
