"""Manual pump.fun login. Saves Playwright storage_state to pump_session.json.

Never commit pump_session.json. Run locally:
    python scripts/save_pump_session.py
"""
from __future__ import annotations

import asyncio
from pathlib import Path

OUT = Path("pump_session.json")


async def main() -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto("https://pump.fun")
        print("Log in by hand in the browser window, then come back here and press ENTER.")
        await asyncio.get_event_loop().run_in_executor(None, input)
        await context.storage_state(path=str(OUT))
        await browser.close()
    print(f"saved {OUT} (gitignored). Do not share this file.")


if __name__ == "__main__":
    asyncio.run(main())
