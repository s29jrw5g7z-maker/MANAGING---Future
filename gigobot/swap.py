"""Live Jupiter swaps. Paper mode never calls this. Failures raise; callers must not record a fill."""
from __future__ import annotations

import base64

import httpx

from .config import CONFIG

SOL_MINT = "So11111111111111111111111111111111111111112"
BASE = "https://api.jup.ag"
LAMPORTS = 1_000_000_000


class SwapError(RuntimeError):
    pass


def _headers() -> dict:
    headers = {"Accept": "application/json"}
    if CONFIG.jupiter_api_key:
        headers["x-api-key"] = CONFIG.jupiter_api_key
    return headers


def _keypair():
    if not CONFIG.solana_private_key:
        raise SwapError("SOLANA_PRIVATE_KEY missing")
    from solders.keypair import Keypair

    return Keypair.from_base58_string(CONFIG.solana_private_key)


async def live_buy(mint: str, size_sol: float) -> dict:
    return await _swap(SOL_MINT, mint, int(size_sol * LAMPORTS))


async def live_sell(mint: str, token_amount_raw: int) -> dict:
    if token_amount_raw <= 0:
        raise SwapError("nothing to sell")
    return await _swap(mint, SOL_MINT, token_amount_raw)


async def _swap(input_mint: str, output_mint: str, amount: int) -> dict:
    kp = _keypair()
    params = {
        "inputMint": input_mint,
        "outputMint": output_mint,
        "amount": amount,
        "taker": str(kp.pubkey()),
        "slippageBps": 300,
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            order_resp = await client.get(f"{BASE}/swap/v2/order", params=params, headers=_headers())
            order_resp.raise_for_status()
            order = order_resp.json()
            tx_b64 = order.get("transaction")
            request_id = order.get("requestId")
            if not tx_b64 or not request_id:
                raise SwapError("jupiter order missing transaction")
            from solders.transaction import VersionedTransaction

            raw = VersionedTransaction.from_bytes(base64.b64decode(tx_b64))
            signed = VersionedTransaction(raw.message, [kp])
            signed_b64 = base64.b64encode(bytes(signed)).decode()
            exe = await client.post(
                f"{BASE}/swap/v2/execute",
                json={"signedTransaction": signed_b64, "requestId": request_id},
                headers=_headers(),
                timeout=30,
            )
            exe.raise_for_status()
            body = exe.json()
    except SwapError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise SwapError(type(exc).__name__) from None
    if str(body.get("status") or "").lower() in ("failed", "error"):
        raise SwapError("jupiter execute failed")
    return body


async def token_raw_balance(mint: str) -> int:
    kp = _keypair()
    owner = str(kp.pubkey())
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            resp = await client.post(
                CONFIG.helius_http_url(),
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "getTokenAccountsByOwner",
                    "params": [owner, {"mint": mint}, {"encoding": "jsonParsed"}],
                },
            )
            resp.raise_for_status()
            body = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise SwapError(type(exc).__name__) from None
    if body.get("error"):
        raise SwapError("token balance rpc error")
    total = 0
    for row in ((body.get("result") or {}).get("value") or []):
        info = (((row.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
        amount = ((info.get("tokenAmount") or {}).get("amount"))
        if amount not in (None, ""):
            total += int(amount)
    return total


# Tests replace this with a fake. Production uses the functions above.
BUY = live_buy
SELL = live_sell
BALANCE = token_raw_balance
