"""Telegram and optional Slack alerts. Failures never stop trading."""
from __future__ import annotations

import logging

import httpx

from .config import CONFIG

logger = logging.getLogger("gigo.alerts")


async def send(text: str) -> None:
    if CONFIG.telegram_bot_token and CONFIG.telegram_chat_id:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(
                    f"https://api.telegram.org/bot{CONFIG.telegram_bot_token}/sendMessage",
                    json={"chat_id": CONFIG.telegram_chat_id, "text": text},
                )
        except Exception as exc:  # noqa: BLE001
            logger.info("telegram alert failed: %s", type(exc).__name__)
    if CONFIG.slack_webhook_url:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(CONFIG.slack_webhook_url, json={"text": text})
        except Exception as exc:  # noqa: BLE001
            logger.info("slack alert failed: %s", type(exc).__name__)
