import asyncio
import time

from gigobot import callout, velocity, wallets
from gigobot.config import CONFIG
from gigobot.tests.conftest import good_facts


def test_wallet_list_starts_empty():
    assert wallets.list_wallets() == []


def test_mega_requires_warning(pubkey):
    err = wallets.add(pubkey, "big", "mega", confirm_mega=False)
    assert err == wallets.MEGA_WARNING
    assert wallets.list_wallets() == []
    assert wallets.add(pubkey, "big", "mega", confirm_mega=True) is None
    listed = wallets.list_wallets()
    assert listed[0]["tier"] == "mega"
    assert listed[0]["live_enabled"] is False


def test_live_requires_global_and_wallet_flag(pubkey, monkeypatch):
    wallets.add(pubkey, "s", "small")
    w = wallets.get(pubkey)
    assert wallets.execution_mode(w) == "paper"
    monkeypatch.setenv("TRADING_MODE", "live")
    CONFIG.reload()
    assert wallets.execution_mode(wallets.get(pubkey)) == "paper"
    # still inside 48h paper window
    err = wallets.set_live(pubkey, True)
    assert err
    # pretend paper window passed
    from gigobot import db
    with db.connect() as conn:
        conn.execute("UPDATE wallets SET paper_until=? WHERE address=?", (time.time() - 1, pubkey))
    assert wallets.set_live(pubkey, True) is None
    assert wallets.execution_mode(wallets.get(pubkey)) == "live"


def _vel(**over):
    now = 1_000_000
    facts = {
        "mint": "VelMint1111111111111111111111111111111",
        "launch_ts": now - 240,
        "unique_buyers": 16,
        "buys": 40,
        "sells": 10,
        "curve_pct": 40,
        "market_cap_usd": 20_000,
        "dev_pct": 2.0,
        "creator_holds": True,
    }
    facts.update(over)
    return facts, now


def test_velocity_criteria_pass_and_fail():
    facts, now = _vel()
    assert velocity.criteria(facts, now) is None
    facts, now = _vel(unique_buyers=14)
    assert "buyers" in velocity.criteria(facts, now)
    facts, now = _vel(buys=20, sells=10)
    assert "ratio" in velocity.criteria(facts, now)
    facts, now = _vel(curve_pct=10)
    assert "curve" in velocity.criteria(facts, now)
    facts, now = _vel(market_cap_usd=50_000)
    assert "mcap" in velocity.criteria(facts, now)
    facts, now = _vel(dev_pct=9, creator_holds=False)
    assert "dump" in velocity.criteria(facts, now)
    facts, now = _vel(launch_ts=1_000_000 - 30)
    assert "age" in velocity.criteria(facts, now)


def test_velocity_toggle_persisted():
    assert velocity.enabled() is False
    velocity.set_enabled(True)
    assert velocity.enabled() is True


def test_callout_limits_and_template():
    now = 2_000_000
    facts = {"mint": "C1", "symbol": "ABC", "gain_15m_pct": 25, "liquidity_rising": True}
    assert callout.eligible(facts, now) is None
    text = callout.template(facts)
    assert len(text) <= 110
    assert "100x" not in text.lower()
    asyncio.run(callout.maybe_call(facts, now))
    assert callout.eligible(facts, now + 10) == "already called"
    facts2 = {"mint": "C2", "symbol": "DEF", "gain_15m_pct": 25, "liquidity_rising": True}
    assert "cooldown" in callout.eligible(facts2, now + 10)
    from gigobot import db
    with db.connect() as conn:
        conn.execute("DELETE FROM callouts")
        for i in range(4):
            conn.execute(
                "INSERT INTO callouts(ts, mint, text, posted) VALUES (?, ?, ?, 0)",
                (now - 10_000, f"D{i}", "t"),
            )
    facts3 = {"mint": "C9", "symbol": "ZZZ", "gain_15m_pct": 30, "liquidity_rising": True}
    assert callout.eligible(facts3, now) == "max 4 callouts today"
    assert CONFIG.callout_autopost is False
