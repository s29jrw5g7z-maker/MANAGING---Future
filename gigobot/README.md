# GIGO BOT v2

Wallet mirroring, early velocity, trade memory, honesty check and pump.fun callouts.
Paper mode is the default. Live needs **both** `TRADING_MODE=live` and a per-wallet live flag after 48 hours of paper.

This package shares no database with `grokbot/` or `coredesk/`. Existing routes stay as they are.

## Start

```bash
pip install -r gigobot/requirements.txt
python -m gigobot.main dashboard          # http://127.0.0.1:8789
python -m gigobot.main run --dashboard    # bot + dashboard
```

Tests (no network, no keys):

```bash
pip install pytest
python -m pytest -q gigobot/tests
```

## Environment

| Variable | Default | Meaning |
|---|---|---|
| `TRADING_MODE` | `paper` | `live` is required for real orders |
| `SOLANA_RPC_URL` | public mainnet | RPC |
| `HELIUS_API_KEY` | empty | WebSocket + RPC; polling fallback if WS fails |
| `HELIUS_WS_URL` | empty | optional explicit WS URL |
| `SOLANA_PRIVATE_KEY` | empty | burner, live only, never in chat |
| `JUPITER_API_KEY` | empty | live swaps |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | empty | alerts and callout drafts |
| `SLACK_WEBHOOK_URL` | empty | optional Slack alerts |
| `GROQ_API_KEY` | empty | llama-3.3-70b-versatile for AI check and callouts |
| `GEMINI_API_KEY` | empty | Gemini Flash fallback |
| `GMGN_ENABLED` / `GMGN_API_KEY` | off | optional GMGN enrichment |
| `GIGO_STOP_LOSS_PCT` | `-25` | hard stop |
| `GIGO_TRAIL_ACTIVATE_PCT` | `30` | trail arms at +30% |
| `GIGO_TRAIL_DROP_PCT` | `12` | trail sells 12% below peak |
| `WALLET_PAPER_HOURS` | `48` | per-wallet paper window |
| `MIRROR_SIZE_SOL` / `VELOCITY_SIZE_SOL` | `0.05` | small test size |
| `VELOCITY_*` | see `.env.example` | age, buyers, ratio, curve, mcap, dev |
| `MAX_BUNDLED_BLOCK0_PCT` | `20` | hard kill |
| `MAX_SNIPER_PCT` | `25` | hard kill |
| `GIGO_MAX_TOP10_HOLDER_PCT` | `25` | holder-concentration gate |
| `MAX_FIRST_HOUR_PUMP_PCT` | `140` | hard kill |
| `HOLDER_CONCENTRATION_GATE` | `1` | optional top-10 gate |
| `MEMORY_SKIP_SCORE` / `MEMORY_WATCH_SCORE` | `80` / `60` | MEMORY seat |
| `REENTRY_COOLDOWN_S` | `1800` | no re-entry after a stop |
| `LOSS_STREAK_PAUSE` / `LOSS_STREAK_PAUSE_S` | `3` / `1800` | desk pause |
| `CALLOUT_AUTOPOST` | `0` | `1` posts via Playwright + `pump_session.json` |
| `CALLOUT_*` | see `.env.example` | +20% / 15 min, 90 min cooldown, max 4/day |
| `GIGO_DASHBOARD_HOST` / `PORT` | `127.0.0.1` / `8789` | dashboard bind; off localhost the process refuses to start without a token |
| `GIGO_DASHBOARD_TOKEN` | empty | required off localhost, min 16 chars |
| `GIGO_DB_PATH` | `data/gigo/gigo.db` | SQLite |

## Endpoints

- `GET /healthz`
- `GET /` dashboard
- `GET /api/state`
- `GET /api/honesty`
- `GET /api/memory`
- `GET /api/callouts`
- `POST /api/wallets` `{address, label, tier, confirm_mega}`
- `POST /api/wallets/remove`
- `POST /api/wallets/enable`
- `POST /api/wallets/live`
- `POST /api/velocity` `{on}`
- `POST /api/blocklist` `{mint, reason}` or `{action: remove, mint}`

POST controls need cookie auth plus `X-Gigo: 1` when a token is set.

## Rules

- Followed-wallet list starts empty. No invented addresses.
- BUY: FILTER → MEMORY → AI → RISK → execute. Live records a fill only after a Jupiter swap succeeds.
- SELL: no AI, mirrors the followed wallet's sold percentage, logs `latency_ms`. A missing price does not book a fill.
- MEMORY `>=80` SKIP, `60-79` WATCH (second watch SKIP), `<60` CLEAR. Unreadable store = SKIP.
- Blocklist starts with `QVjUFxgy8tNAiKyfEGZmFy2PPiMUpJWmCpjobMGpump`.
- Callouts default to a Telegram draft. Save a session with `python scripts/save_pump_session.py`.

See also `gigobot/.env.example`.
