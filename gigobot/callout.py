"""Pump.fun callout agent for @ShyVibeLeader. Default is a ready-to-copy draft, not an autopost."""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone

import httpx

from . import alerts, db
from .config import CONFIG
from .logutil import event

SPAM = re.compile(
    r"\b(100x|guaranteed|garantie|moon|risk[- ]free|zekere winst|get rich|pump it)\b",
    re.I,
)
MAX_CHARS = 110


def _today_count(now: float) -> int:
    start = datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    row = db.one("SELECT COUNT(*) AS n FROM callouts WHERE ts>=?", (start,))
    return int(row["n"] if row else 0)


def already_called(mint: str) -> bool:
    return db.one("SELECT id FROM callouts WHERE mint=?", (mint,)) is not None


def last_call_ts() -> float:
    row = db.one("SELECT MAX(ts) AS ts FROM callouts")
    return float(row["ts"]) if row and row["ts"] is not None else 0.0


def eligible(facts: dict, now: float | None = None) -> str | None:
    now = time.time() if now is None else now
    mint = facts.get("mint")
    if not mint:
        return "missing mint"
    gain = facts.get("gain_15m_pct")
    if gain in (None, "", "missing"):
        return "missing 15m gain"
    if float(gain) < CONFIG.callout_min_gain_pct:
        return f"gain {gain} < {CONFIG.callout_min_gain_pct}"
    if facts.get("liquidity_rising") is not True:
        return "liquidity not rising"
    if already_called(mint):
        return "already called"
    if now - last_call_ts() < CONFIG.callout_cooldown_s and last_call_ts() > 0:
        return "cooldown 90 min"
    if _today_count(now) >= CONFIG.callout_max_per_day:
        return "max 4 callouts today"
    return None


def template(facts: dict) -> str:
    symbol = str(facts.get("symbol") or "coin")[:12]
    if CONFIG.callout_lang.lower().startswith("en"):
        text = f"{CONFIG.callout_account}: {symbol} is moving. Check the chart yourself. Not advice."
    else:
        text = f"{CONFIG.callout_account}: {symbol} beweegt. Kijk zelf de chart. Geen advies."
    return sanitize(text)


def sanitize(text: str) -> str:
    text = SPAM.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_CHARS]


async def generate(facts: dict) -> str:
    prompt = (
        f"Write one callout of at most {MAX_CHARS} characters in "
        f"{'English' if CONFIG.callout_lang.lower().startswith('en') else 'Dutch'}. "
        "No profit promises, no spam words, no 100x. Mention the ticker only. "
        f"Ticker: {facts.get('symbol') or 'coin'}."
    )
    try:
        if CONFIG.groq_api_key:
            async with httpx.AsyncClient(timeout=12) as client:
                resp = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {CONFIG.groq_api_key}"},
                    json={
                        "model": "llama-3.3-70b-versatile",
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 60,
                    },
                )
                resp.raise_for_status()
                return sanitize(resp.json()["choices"][0]["message"]["content"])
        if CONFIG.gemini_api_key:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-2.0-flash:generateContent?key={CONFIG.gemini_api_key}"
            )
            async with httpx.AsyncClient(timeout=12) as client:
                resp = await client.post(url, json={"contents": [{"parts": [{"text": prompt}]}]})
                resp.raise_for_status()
                return sanitize(resp.json()["candidates"][0]["content"]["parts"][0]["text"])
    except Exception:  # noqa: BLE001
        pass
    return template(facts)


async def maybe_call(facts: dict, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    why = eligible(facts, now)
    if why:
        return {"outcome": "skip", "reason": why}
    text = await generate(facts)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO callouts(ts, mint, text, posted) VALUES (?, ?, ?, 0)",
            (now, facts["mint"], text),
        )
    event("CALLOUT", mint=facts["mint"], reason="draft", text=text)
    await alerts.send(f"Callout draft {CONFIG.callout_account}: {text}")
    posted = False
    if CONFIG.callout_autopost:
        posted = await autopost(text)
        if posted:
            with db.connect() as conn:
                conn.execute("UPDATE callouts SET posted=1 WHERE mint=?", (facts["mint"],))
    return {"outcome": "draft", "text": text, "posted": posted}


async def autopost(text: str) -> bool:
    """Headless Playwright post using pump_session.json. Off unless CALLOUT_AUTOPOST=1."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        event("CALLOUT", reason="playwright_missing")
        return False
    path = CONFIG.pump_session_path
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(storage_state=path)
            page = await context.new_page()
            await page.goto("https://pump.fun", wait_until="domcontentloaded")
            box = page.locator("textarea[placeholder*='callout' i], textarea[name*='callout' i]").first
            if await box.count() == 0:
                await browser.close()
                event("CALLOUT", reason="composer_missing")
                return False
            await box.fill(text)
            await page.keyboard.press("Enter")
            appeared = page.get_by_text(text[:40])
            ok = await appeared.count() > 0
            await browser.close()
        return bool(ok)
    except Exception as exc:  # noqa: BLE001
        event("CALLOUT", reason="autopost_failed", detail=type(exc).__name__)
        return False
