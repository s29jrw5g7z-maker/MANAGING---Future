"""Helius WebSocket listener with HTTP polling fallback. RPC errors never include the URL."""
from __future__ import annotations

import asyncio
import json
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable

import httpx

from .config import CONFIG, PUMPFUN_PROGRAM

logger = logging.getLogger("gigo.helius")

EventHandler = Callable[[dict], Awaitable[None]]
WalletSource = list[str] | Callable[[], list[str]]

WSOL = "So11111111111111111111111111111111111111112"
SEEN_CAP = 4000
POLL_PAGE = 25
POLL_PAGES = 5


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


async def signatures_for(address: str, limit: int = 15, before: str | None = None) -> list[dict]:
    opts: dict = {"limit": limit}
    if before:
        opts["before"] = before
    result = await rpc("getSignaturesForAddress", [address, opts])
    return result or []


async def transaction(signature: str) -> dict | None:
    return await rpc(
        "getTransaction",
        [signature, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}],
    )


def _ui_amount(row: dict) -> float | None:
    info = row.get("uiTokenAmount") or {}
    ui = info.get("uiAmount")
    if ui is not None:
        try:
            return float(ui)
        except (TypeError, ValueError):
            return None
    raw = info.get("amount")
    decimals = info.get("decimals")
    if raw in (None, ""):
        return None
    try:
        raw_n = float(raw)
        dec = int(decimals) if decimals is not None else 0
        return raw_n / (10 ** dec)
    except (TypeError, ValueError):
        return None


def _account_keys(tx: dict) -> list[str]:
    message = ((tx.get("transaction") or {}).get("message") or {})
    keys = message.get("accountKeys") or []
    out = []
    for key in keys:
        if isinstance(key, dict):
            out.append(str(key.get("pubkey") or ""))
        else:
            out.append(str(key))
    return out


def _sol_delta(tx: dict, wallet: str) -> float | None:
    keys = _account_keys(tx)
    meta = tx.get("meta") or {}
    pre = meta.get("preBalances") or []
    post = meta.get("postBalances") or []
    if wallet not in keys:
        return None
    idx = keys.index(wallet)
    if idx >= len(pre) or idx >= len(post):
        return None
    try:
        return (float(post[idx]) - float(pre[idx])) / 1_000_000_000
    except (TypeError, ValueError):
        return None


def parse_wallet_swap(tx: dict, wallet: str) -> dict | None:
    """Detect a buy or sell by the followed wallet. Returns mint, side, pct sold.

    Transfers without an opposite SOL (or WSOL) move are ignored. WSOL itself is not a traded mint.
    """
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
            if owner != wallet or not mint or mint == WSOL:
                continue
            amt = _ui_amount(row)
            if amt is None:
                continue
            out[mint] = float(amt)
        return out

    def wsol_amount(rows: list[dict]) -> float:
        total = 0.0
        for row in rows:
            if row.get("owner") == wallet and row.get("mint") == WSOL:
                amt = _ui_amount(row)
                if amt is not None:
                    total += amt
        return total

    before, after = owned(pre), owned(post)
    mints = set(before) | set(after)
    sol_delta = _sol_delta(tx, wallet)
    wsol_delta = wsol_amount(post) - wsol_amount(pre)
    quote_delta = 0.0
    if sol_delta is not None:
        quote_delta += sol_delta
    quote_delta += wsol_delta

    best = None
    best_abs = 0.0
    for mint in mints:
        b, a = before.get(mint, 0.0), after.get(mint, 0.0)
        delta = a - b
        if abs(delta) > best_abs:
            best_abs = abs(delta)
            best = (mint, b, a, delta)
    if not best:
        return None
    mint, b, a, delta = best
    if delta > 0:
        if quote_delta >= -1e-9:
            return None
        return {"mint": mint, "side": "buy", "pct": 100.0, "wallet": wallet}
    if delta < 0 and b > 0:
        if quote_delta <= 1e-9:
            return None
        pct = ((b - a) / b) * 100.0
        return {"mint": mint, "side": "sell", "pct": pct, "wallet": wallet}
    return None


def parse_pump_create(tx: dict) -> dict | None:
    if not tx:
        return None
    logs = ((tx.get("meta") or {}).get("logMessages")) or []
    joined = " ".join(logs)
    if "Instruction: Create" not in joined and "Instruction: CreateV2" not in joined:
        return None
    post = (tx.get("meta") or {}).get("postTokenBalances") or []
    mints = [row.get("mint") for row in post if row.get("mint") and row.get("mint") != WSOL]
    mint = next((m for m in mints if m and str(m).endswith("pump")), mints[0] if mints else None)
    if not mint:
        return None
    ts = tx.get("blockTime")
    if ts in (None, ""):
        return None
    return {"mint": mint, "launch_ts": float(ts), "source": "pumpfun"}


def _wallet_list(source: WalletSource) -> list[str]:
    if callable(source):
        return list(source() or [])
    return list(source or [])


class Listener:
    def __init__(self) -> None:
        self.running = False
        self.mode = "idle"
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._baselined: set[str] = set()

    def _mark(self, sig: str) -> None:
        self._seen[sig] = None
        self._seen.move_to_end(sig)
        while len(self._seen) > SEEN_CAP:
            self._seen.popitem(last=False)

    def _known(self, sig: str) -> bool:
        return sig in self._seen

    async def run(
        self,
        wallets: WalletSource,
        on_wallet: EventHandler,
        on_launch: EventHandler,
        poll_seconds: float | None = None,
    ) -> None:
        self.running = True
        poll_seconds = CONFIG.poll_seconds if poll_seconds is None else poll_seconds
        ws_url = CONFIG.helius_websocket_url()
        if ws_url:
            while self.running:
                try:
                    self.mode = "websocket"
                    await self._websocket_loop(ws_url, wallets, on_wallet, on_launch)
                    return
                except HeliusError as exc:
                    if "wallet list changed" in str(exc):
                        continue
                    logger.info("helius websocket fallback: %s", _safe(exc))
                    break
                except Exception as exc:  # noqa: BLE001
                    logger.info("helius websocket fallback: %s", _safe(exc))
                    break
        self.mode = "poll"
        await self._poll_loop(wallets, on_wallet, on_launch, poll_seconds)

    async def _handle_sig(
        self,
        sig: str,
        wallets: list[str],
        on_wallet: EventHandler,
        on_launch: EventHandler,
        wallet_hint: str | None = None,
    ) -> bool:
        """Fetch and dispatch one signature. Returns True when the signature may be marked seen."""
        try:
            tx = await transaction(sig)
        except Exception as exc:  # noqa: BLE001
            logger.info("helius fetch error: %s", _safe(exc))
            return False
        if not tx:
            return False
        try:
            targets = [wallet_hint] if wallet_hint else wallets
            for wallet in targets:
                if not wallet:
                    continue
                swap = parse_wallet_swap(tx, wallet)
                if swap:
                    await on_wallet(swap)
            launch = parse_pump_create(tx)
            if launch:
                await on_launch(launch)
        except Exception as exc:  # noqa: BLE001
            logger.info("helius handler error: %s", _safe(exc))
        return True

    async def _new_signatures(self, address: str) -> list[str]:
        if address not in self._baselined:
            rows = await signatures_for(address, POLL_PAGE)
            for row in rows:
                sig = row.get("signature")
                if sig:
                    self._mark(sig)
            self._baselined.add(address)
            return []
        found: list[str] = []
        before = None
        for _ in range(POLL_PAGES):
            rows = await signatures_for(address, POLL_PAGE, before)
            if not rows:
                break
            hit_seen = False
            for row in rows:
                sig = row.get("signature")
                if not sig:
                    continue
                if self._known(sig):
                    hit_seen = True
                    break
                found.append(sig)
            if hit_seen or len(rows) < POLL_PAGE:
                break
            before = rows[-1].get("signature")
            if not before:
                break
        found.reverse()
        return found

    async def _websocket_loop(
        self,
        ws_url: str,
        wallets: WalletSource,
        on_wallet: EventHandler,
        on_launch: EventHandler,
    ) -> None:
        import websockets

        current = _wallet_list(wallets)
        async with websockets.connect(ws_url, ping_interval=20, close_timeout=5) as ws:
            sub_id = 1
            for address in current:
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
                latest = _wallet_list(wallets)
                if latest != current:
                    raise HeliusError("wallet list changed")
                raw = await asyncio.wait_for(ws.recv(), timeout=60)
                msg = json.loads(raw)
                value = ((msg.get("params") or {}).get("result") or {}).get("value") or {}
                sig = value.get("signature")
                if not sig or self._known(sig):
                    continue
                ok = await self._handle_sig(sig, latest, on_wallet, on_launch)
                if ok:
                    self._mark(sig)

    async def _poll_loop(
        self,
        wallets: WalletSource,
        on_wallet: EventHandler,
        on_launch: EventHandler,
        poll_seconds: float,
    ) -> None:
        while self.running:
            try:
                current = _wallet_list(wallets)
                for wallet in current:
                    for sig in await self._new_signatures(wallet):
                        ok = await self._handle_sig(sig, current, on_wallet, on_launch, wallet_hint=wallet)
                        if ok:
                            self._mark(sig)
                for sig in await self._new_signatures(PUMPFUN_PROGRAM):
                    ok = await self._handle_sig(sig, current, on_wallet, on_launch)
                    if ok:
                        self._mark(sig)
            except Exception as exc:  # noqa: BLE001
                logger.info("helius poll error: %s", _safe(exc))
            await asyncio.sleep(poll_seconds)

    def stop(self) -> None:
        self.running = False
