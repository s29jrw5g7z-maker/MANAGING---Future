# MemeCoin Hunter/Sniper — clean paper-first experiment

This standalone V1 is independently rebuilt (no old secrets, wallets, positions, imports or historical configuration). It only performs read-only GeckoTerminal, DexScreener, RugCheck and Jupiter order quote GET requests; no taker, signing, execute, or wallet integration. LIVE_TRADING=true is rejected. No trading occurs.

Run `python -m unittest -v` then `python app.py --once` for a single scan; `python app.py` for the worker plus private JSON status on `/` and `/healthz`. `JUPITER_API_KEY` is optional, stored only in Railway. `POLL_SECONDS=120` and `PAPER_DB_PATH=paper.sqlite3` are defaults. Local/ephemeral SQLite loses history on redeployment without a dedicated volume. No public domain is needed. Results are hypothetical quotes, include an assumed fee, exclude unpriced open positions, and do not predict live execution. 0.01 SOL notional, liquidity/age/volume risk gates and time/price exits are test assumptions, not trade recommendations. This is a conservative data pipeline experiment, not a low-latency sniper. Do not copy a live wallet into it.

Future live-readiness only after data completeness, reproducible tests, out-of-sample paper results net of actual fees/slippage, risk review, separate isolated wallet and explicit user approval. Live mode must be built and reviewed separately.
