"""Helius WebSocket listener with HTTP polling fallback. RPC errors never include the URL."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable

import httpx

from .config import CONFIG, PUMPFUN_PROGRAM

logger = logging.getLogger("gigo.helius")

EventHandler = Callable[[dict], Awaitable[None]]


class HeliusError(RuntimeError):
    """RPC/WebSocket failure whose message never contains the Helius URL or API key."""


def _safe(exc: BaseException) -> str:
    return type(exc).__name__


async def rpc(method: str, params: list) -> dict | list | None:
    url = CONFIG.helius_http_url()
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            resp = await client.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            resp.raise_for_status()
            body = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise HeliusError(f"RPC {method}: {_safe(exc)}") from None
    if body.get("error"):
        raise HeliusError(f"RPC {method}: error")
    return body.get("result")


async def signatures_for(address: str, limit: int = 15) -> list[dict]:
    result = await rpc("getSignaturesForAddress", [address, {"limit": limit}])
    return result or []


async def transaction(signature: str) -> dict | None:
    return await rpc(
        "getTransaction",
        [signature, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}],
    )


def parse_wallet_swap(tx: dict, wallet: str) -> dict | None:
    """Detect a buy or sell by the followed wallet. Returns mint, side, pct sold."""
    if not tx:
        return None
    meta = tx.get("meta") or {}
    if meta.get("err"):
        return None
    pre = meta.get("preTokenBalances") or []
    post = meta.get("postTokenBalances") or []

    def owned(rows: list[dict]) -> dict[str, float]:
        out: dict[str, float] = {}
        for row in rows:
            owner = row.get("owner")
            mint = row.get("mint")
            if owner != wallet or not mint:
                continue
            amt = ((row.get("uiTokenAmount") or {}).get("uiAmount")) or 0
            out[mint] = float(amt)
        return out

    before, after = owned(pre), owned(post)
    mints = set(before) | set(after)
    for mint in mints:
        b, a = before.get(mint, 0.0), after.get(mint, 0.0)
        if a > b:
            return {"mint": mint, "side": "buy", "pct": 100.0, "wallet": wallet}
        if b > a and b > 0:
            pct = ((b - a) / b) * 100.0
            return {"mint": mint, "side": "sell", "pct": pct, "wallet": wallet}
    return None


def parse_pump_create(tx: dict) -> dict | None:
    if not tx:
        return None
    logs = ((tx.get("meta") or {}).get("logMessages")) or []
    joined = " ".join(logs)
    if "Instruction: Create" not in joined and "InitializeMint" not in joined:
        # still accept token mints that appear in post balances for the pump program tx
        pass
    post = (tx.get("meta") or {}).get("postTokenBalances") or []
    mints = [row.get("mint") for row in post if row.get("mint")]
    mint = next((m for m in mints if m and m.endswith("pump")), mints[0] if mints else None)
    if not mint:
        return None
    ts = tx.get("blockTime") or time.time()
    return {"mint": mint, "launch_ts": float(ts), "source": "pumpfun"}


class Listener:
    def __init__(self) -> None:
        self.running = False
        self.mode = "idle"
        self._seen: set[str] = set()

    async def run(
        self,
        wallets: list[str],
        on_wallet: EventHandler,
        on_launch: EventHandler,
        poll_seconds: float | None = None,
    ) -> None:
        self.running = True
        poll_seconds = CONFIG.poll_seconds if poll_seconds is None else poll_seconds
        ws_url = CONFIG.helius_websocket_url()
        if ws_url:
            try:
                self.mode = "websocket"
                await self._websocket_loop(ws_url, wallets, on_wallet, on_launch)
                return
            except Exception as exc:  # noqa: BLE001
                logger.info("helius websocket fallback: %s", _safe(exc))
        self.mode = "poll"
        await self._poll_loop(wallets, on_wallet, on_launch, poll_seconds)

    async def _websocket_loop(
        self,
        ws_url: str,
        wallets: list[str],
        on_wallet: EventHandler,
        on_launch: EventHandler,
    ) -> None:
        import websockets

        async with websockets.connect(ws_url, ping_interval=20, close_timeout=5) as ws:
            sub_id = 1
            for address in wallets:
                await ws.send(json.dumps({
                    "jsonrpc": "2.0",
                    "id": sub_id,
                    "method": "logsSubscribe",
                    "params": [{"mentions": [address]}, {"commitment": "confirmed"}],
                }))
                sub_id += 1
            await ws.send(json.dumps({
                "jsonrpc": "2.0",
                "id": sub_id,
                "method": "logsSubscribe",
                "params": [{"mentions": [PUMPFUN_PROGRAM]}, {"commitment": "confirmed"}],
            }))
            while self.running:
                raw = await asyncio.wait_for(ws.recv(), timeout=60)
                msg = json.loads(raw)
                value = ((msg.get("params") or {}).get("result") or {}).get("value") or {}
                sig = value.get("signature")
                if not sig or sig in self._seen:
                    continue
                self._seen.add(sig)
                tx = await transaction(sig)
                if not tx:
                    continue
                for wallet in wallets:
                    swap = parse_wallet_swap(tx, wallet)
                    if swap:
                        await on_wallet(swap)
                launch = parse_pump_create(tx)
                if launch:
                    await on_launch(launch)

    async def _poll_loop(
        self,
        wallets: list[str],
        on_wallet: EventHandler,
        on_launch: EventHandler,
        poll_seconds: float,
    ) -> None:
        while self.running:
            try:
                for wallet in wallets:
                    for row in await signatures_for(wallet, 8):
                        sig = row.get("signature")
                        if not sig or sig in self._seen:
                            continue
                        self._seen.add(sig)
                        tx = await transaction(sig)
                        swap = parse_wallet_swap(tx or {}, wallet)
                        if swap:
                            await on_wallet(swap)
                for row in await signatures_for(PUMPFUN_PROGRAM, 12):
                    sig = row.get("signature")
                    if not sig or sig in self._seen:
                        continue
                    self._seen.add(sig)
                    tx = await transaction(sig)
                    launch = parse_pump_create(tx or {})
                    if launch:
                        await on_launch(launch)
            except Exception as exc:  # noqa: BLE001
                logger.info("helius poll error: %s", _safe(exc))
            await asyncio.sleep(poll_seconds)

    def stop(self) -> None:
        self.running = False
