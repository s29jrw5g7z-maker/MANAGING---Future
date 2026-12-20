"""GIGO BOT v2 entry point. Paper mode unless TRADING_MODE=live.

    python -m gigobot.main dashboard
    python -m gigobot.main run --dashboard
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import threading

from .config import CONFIG
from . import db, memory


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description="GIGO BOT v2")
    parser.add_argument("command", choices=["run", "dashboard"])
    parser.add_argument("--dashboard", action="store_true")
    args = parser.parse_args()
    db.init_db()
    memory.init_memory()
    print(f"GIGO BOT v2 mode={CONFIG.trading_mode} (paper is default)")
    if args.command == "dashboard" or args.dashboard:
        from . import dashboard

        if args.command == "dashboard":
            dashboard.serve()
            return
        threading.Thread(target=dashboard.serve, daemon=True).start()
    from . import loop

    asyncio.run(loop.run_forever())


if __name__ == "__main__":
    main()
