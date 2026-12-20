"""AI check before a BUY. Sells never call this. Fail closed when a key is set and the call fails."""
from __future__ import annotations

import httpx

from .config import CONFIG
from .logutil import event


def _heuristic(facts: dict) -> dict:
    bundled = float(facts.get("bundled_block0_pct") or 0)
    snipers = float(facts.get("sniper_pct") or 0)
    if bundled >= 15 or snipers >= 20:
        return {"ok": False, "reason": "heuristic: bundled or snipers elevated", "source": "heuristic"}
    return {"ok": True, "reason": "heuristic pass (no AI key)", "source": "heuristic"}


async def _groq(facts: dict) -> dict:
    prompt = (
        "You are a safety checker for a Solana memecoin buy. "
        "Reply with PASS or BLOCK and one short reason. "
        f"Facts: mint={facts.get('mint')} bundled={facts.get('bundled_block0_pct')} "
        f"snipers={facts.get('sniper_pct')} top10={facts.get('top10_pct')} "
        f"dev={facts.get('dev_pct')}."
    )
    async with httpx.AsyncClient(timeout=12) as client:
        resp = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {CONFIG.groq_api_key}"},
            json={
                "model": "llama-3.3-70b-versatile",
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 40,
            },
        )
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"]
    blocked = "BLOCK" in text.upper()
    return {"ok": not blocked, "reason": text.strip()[:160], "source": "groq"}


async def _gemini(facts: dict) -> dict:
    prompt = (
        "Safety check a Solana memecoin buy. Reply PASS or BLOCK. "
        f"mint={facts.get('mint')} bundled={facts.get('bundled_block0_pct')} snipers={facts.get('sniper_pct')}"
    )
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.0-flash:generateContent?key={CONFIG.gemini_api_key}"
    )
    async with httpx.AsyncClient(timeout=12) as client:
        resp = await client.post(url, json={"contents": [{"parts": [{"text": prompt}]}]})
        resp.raise_for_status()
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
    blocked = "BLOCK" in text.upper()
    return {"ok": not blocked, "reason": text.strip()[:160], "source": "gemini"}


async def check(facts: dict) -> dict:
    mint = facts.get("mint")
    try:
        if CONFIG.groq_api_key:
            result = await _groq(facts)
        elif CONFIG.gemini_api_key:
            result = await _gemini(facts)
        else:
            result = _heuristic(facts)
    except Exception as exc:  # noqa: BLE001
        event("SKIP", mint=mint, reason="ai_error", detail=type(exc).__name__)
        return {"ok": False, "reason": f"ai_error:{type(exc).__name__}", "source": "fail_closed"}
    if not result["ok"]:
        event("SKIP", mint=mint, reason="ai_block", detail=result.get("reason"))
    return result
