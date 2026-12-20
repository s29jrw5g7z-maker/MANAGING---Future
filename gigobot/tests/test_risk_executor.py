import asyncio
import time

from gigobot import executor, risk
from gigobot.tests.conftest import good_facts


def test_hard_stop_and_trailing():
    executor.open_position("M1", "AAA", 0.05, 1.0, "mirror", None, "paper")
    pos = risk.update_peak("M1", 0.74)
    assert risk.exit_reason(pos, 0.74) == "hard_stop"

    executor.open_position("M2", "BBB", 0.05, 1.0, "mirror", None, "paper")
    risk.update_peak("M2", 1.31)
    pos = risk.update_peak("M2", 1.31)
    assert pos["trailing_armed"]
    assert risk.exit_reason(pos, 1.31) is None
    assert risk.exit_reason(pos, 1.14) == "trailing_stop"


def test_never_average_down_and_reentry_cooldown():
    executor.open_position("M3", "CCC", 0.05, 1.0, "mirror", None, "paper")
    assert "average down" in (risk.buy_blocked("M3") or "")
    risk.record_closed_trade(-10, "M4", "hard_stop", now=1000)
    assert risk.reentry_blocked("M4", now=1000 + 60)
    assert risk.reentry_blocked("M4", now=1000 + 1801) is None


def test_three_losses_pause_desk():
    risk.record_closed_trade(-1, "A", "hard_stop", now=50)
    risk.record_closed_trade(-1, "B", "hard_stop", now=51)
    risk.record_closed_trade(-1, "C", "hard_stop", now=52)
    assert risk.is_paused(now=53)
    assert risk.buy_blocked("Z", now=53)


def test_fast_sell_skips_ai_and_logs_latency(monkeypatch):
    called = {"ai": 0}

    async def boom(*_a, **_k):
        called["ai"] += 1
        raise AssertionError("AI must not run on sell")

    monkeypatch.setattr("gigobot.ai.check", boom)
    executor.open_position("M5", "DDD", 0.10, 1.0, "mirror", None, "paper")
    result = asyncio.run(executor.fast_sell("M5", 40.0, 1.1, "mirror_sell", good_facts("M5")))
    assert called["ai"] == 0
    assert result["ok"] is True
    assert result["pct"] == 40.0
    assert result["latency_ms"] < 500
    assert result["closed"] is False
