import asyncio
import json
import time

from gigobot import db, executor, honesty, loop, memory, pipeline, risk, velocity
from gigobot.config import CONFIG
from gigobot.dashboard import bind_problem
from gigobot.filter import run as filter_run
from gigobot.helius import Listener
from gigobot.tests.conftest import good_facts


def test_live_open_without_swap_is_refused():
    result = executor.open_position("LIVE1", "L", 0.05, 1.0, "mirror", None, "live")
    assert result["ok"] is False
    assert db.one("SELECT mint FROM positions WHERE mint='LIVE1'") is None


def test_live_buy_records_only_after_swap(monkeypatch):
    called = {"n": 0}

    async def fake_buy(mint, size):
        called["n"] += 1
        return {"status": "ok"}

    monkeypatch.setattr("gigobot.swap.BUY", fake_buy)
    monkeypatch.setenv("TRADING_MODE", "live")
    monkeypatch.setenv("SOLANA_PRIVATE_KEY", "dummy")
    CONFIG.reload()
    facts = good_facts("LiveMint111111111111111111111111111111")
    result = asyncio.run(pipeline.consider_buy(facts["mint"], "velocity", facts))
    assert called["n"] == 1
    assert result["outcome"] == "bought"
    assert result["mode"] == "live"
    CONFIG.reload()


def test_live_buy_failure_does_not_record(monkeypatch):
    async def boom(mint, size):
        raise RuntimeError("nope")

    monkeypatch.setattr("gigobot.swap.BUY", boom)
    monkeypatch.setenv("TRADING_MODE", "live")
    monkeypatch.setenv("SOLANA_PRIVATE_KEY", "dummy")
    CONFIG.reload()
    facts = good_facts("FailMint111111111111111111111111111111")
    result = asyncio.run(pipeline.consider_buy(facts["mint"], "velocity", facts))
    assert result["outcome"] == "skip"
    assert db.one("SELECT mint FROM positions WHERE mint=?", (facts["mint"],)) is None
    CONFIG.reload()


def test_missing_sell_price_does_not_book_breakeven():
    executor.open_position("P1", "AAA", 0.05, 1.0, "mirror", "W1", "paper")
    result = asyncio.run(executor.fast_sell("P1", 100.0, None, "mirror_sell"))
    assert result["ok"] is False
    assert result["reason"] == "missing_price"
    assert db.one("SELECT status FROM positions WHERE mint='P1'")["status"] == "open"


def test_mirror_sell_ignores_other_wallet():
    executor.open_position("P2", "BBB", 0.05, 1.0, "mirror", "OWNER", "paper")
    result = asyncio.run(executor.fast_sell("P2", 100.0, 1.1, "mirror_sell", wallet="OTHER"))
    assert result["ok"] is False
    assert result["reason"] == "not_owner"


def test_partial_losing_sell_updates_wallet_stats(pubkey):
    from gigobot import wallets

    wallets.add(pubkey, "s", "small")
    executor.open_position("P3", "CCC", 0.10, 1.0, "mirror", pubkey, "paper")
    result = asyncio.run(executor.fast_sell("P3", 40.0, 0.5, "mirror_sell"))
    assert result["ok"] is True
    assert result["closed"] is False
    stats = db.one("SELECT trades, wins, pnl_sol FROM wallet_stats WHERE address=?", (pubkey,))
    assert stats["trades"] == 1
    assert stats["wins"] == 0
    assert stats["pnl_sol"] < 0
    recs = memory.load_records()
    assert any(str(r["result"]).startswith("loss") and "P3" in str(r["token_facts"]) for r in recs)


def test_trailing_stop_starts_reentry_cooldown():
    risk.record_closed_trade(5, "TR1", "trailing_stop", now=2000)
    assert risk.reentry_blocked("TR1", now=2060)


def test_zero_price_is_hard_stop():
    executor.open_position("Z1", "ZZZ", 0.05, 1.0, "mirror", None, "paper")
    pos = risk.update_peak("Z1", 0.0)
    assert risk.exit_reason(pos, 0.0) == "hard_stop"


def test_rugged_is_killed():
    facts = good_facts()
    facts["rugged"] = True
    result = filter_run(facts)
    assert result["ok"] is False
    assert result["rule"] == "rugged"


def test_first_hour_gate_skipped_after_first_hour():
    facts = good_facts()
    facts["in_first_hour"] = False
    facts["first_hour_pct"] = 400
    assert filter_run(facts)["ok"] is True


def test_honesty_retries_when_later_price_missing(monkeypatch):
    now = time.time()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO skips(ts, mint, price, record_id, match_score, evaluated) VALUES (?, 'H1', 1.0, 'r', 90, 0)",
            (now - 4000,),
        )

    async def missing(_mint):
        return None

    monkeypatch.setattr("gigobot.honesty.PROVIDERS.price_of", missing)
    report = asyncio.run(honesty.evaluate(now))
    row = db.one("SELECT evaluated, outcome FROM skips WHERE mint='H1'")
    assert row["evaluated"] == 0
    assert report["pending"] == 1


def test_memory_json_rewrite_keeps_imported_rows():
    imported = {
        "record_id": "json-only",
        "pattern": "imported",
        "token_facts": {"mint": "J1"},
        "entry_reason": "x",
        "result": "loss",
        "lesson": "y",
        "timestamp": "2026-12-20T00:00:00Z",
    }
    with open(CONFIG.memory_json_path, "w") as fh:
        json.dump([imported], fh)
    with open(CONFIG.memory_json_path, "w") as fh:
        fh.write("{bad")
    memory.save_record({"record_id": "sql-new", "pattern": "p", "token_facts": {"mint": "S"}, "entry_reason": "e", "result": "loss", "lesson": "l", "timestamp": "t"})
    raw = open(CONFIG.memory_json_path).read()
    assert raw == "{bad"


def test_dashboard_refuses_public_bind_without_token():
    class Cfg:
        dashboard_host = "0.0.0.0"
        dashboard_token = ""

    assert bind_problem(Cfg())
    Cfg.dashboard_token = "x" * 16
    assert bind_problem(Cfg()) is None


def test_poll_baselines_without_replaying(monkeypatch):
    seen = []

    async def fake_sigs(address, limit=15, before=None):
        return [{"signature": "old1"}, {"signature": "old2"}]

    async def fake_tx(sig):
        seen.append(sig)
        return {"meta": {"err": None, "logMessages": [], "postTokenBalances": []}, "blockTime": 1}

    monkeypatch.setattr("gigobot.helius.signatures_for", fake_sigs)
    monkeypatch.setattr("gigobot.helius.transaction", fake_tx)
    listener = Listener()
    first = asyncio.run(listener._new_signatures("Prog"))
    assert first == []
    assert seen == []
    second = asyncio.run(listener._new_signatures("Prog"))
    assert second == []


def test_velocity_queue_scans_inside_window(monkeypatch):
    velocity.set_enabled(True)
    now = 1_000_000
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO launches(mint, launch_ts, scanned) VALUES ('VelMint1111111111111111111111111111111', ?, 0)",
            (now - 240,),
        )
    called = {}

    async def fake_scan(mint, extra=None):
        called["mint"] = mint
        called["extra"] = extra
        return {"outcome": "skip"}

    monkeypatch.setattr(velocity, "scan_mint", fake_scan)
    asyncio.run(loop.scan_due_launches(now))
    assert called["mint"].startswith("VelMint")
    assert db.one("SELECT scanned FROM launches")["scanned"] == 1


def test_listener_seen_set_is_capped():
    listener = Listener()
    for i in range(4100):
        listener._mark(f"s{i}")
    assert len(listener._seen) == 4000
    assert "s0" not in listener._seen
