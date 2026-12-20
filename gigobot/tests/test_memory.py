import os

from gigobot import memory
from gigobot.config import CONFIG, KNOWN_RUG_MINT
from gigobot.tests.conftest import good_facts


def test_seed_record_fields_and_missing_literal():
    recs = memory.load_records()
    seed = next(r for r in recs if r["pattern"] == "multi_wallet_rugpull")
    for field in memory.FIELDS:
        assert field in seed
    assert seed["entry_reason"] == "missing"
    saved = memory.save_record({"record_id": "x1"})
    assert saved["pattern"] == "missing"
    assert saved["token_facts"] == "missing"
    assert saved["lesson"] == "missing"


def test_exact_mint_skip():
    facts = good_facts(KNOWN_RUG_MINT)
    result = memory.evaluate(facts)
    assert result["decision"] == "SKIP"
    assert result["match_score"] >= 80
    assert result["closest_record"].startswith("seed-")


def test_clear_when_score_low():
    result = memory.evaluate(good_facts("ClearMint11111111111111111111111111111"))
    assert result["decision"] == "CLEAR"
    assert result["match_score"] < 60


def test_watch_then_second_watch_skips():
    memory.save_record({
        "record_id": "watch-1",
        "pattern": "other",
        "token_facts": {"mint": "zzz", "bundled_block0_pct": 18, "sniper_pct": 10, "top10_pct": 12, "dev_pct": 2},
    })
    memory.save_record({
        "record_id": "watch-pattern",
        "pattern": "watch_pattern",
        "token_facts": {"mint": "zzz2", "bundled_block0_pct": 18, "sniper_pct": 10},
        "entry_reason": "x",
        "result": "loss",
        "lesson": "y",
        "timestamp": "2026-12-20T00:00:00Z",
    })
    facts = good_facts("WatchMint1111111111111111111111111111")
    facts["pattern"] = "watch_pattern"
    facts["bundled_block0_pct"] = 18
    facts["sniper_pct"] = 10
    facts["top10_pct"] = 12
    facts["dev_pct"] = 2
    first = memory.evaluate(facts, now=1000)
    assert first["decision"] == "WATCH"
    assert 60 <= first["match_score"] < 80
    second = memory.evaluate(facts, now=1000 + 600)
    assert second["decision"] == "SKIP"


def test_fail_closed_when_store_unreadable(monkeypatch):
    def boom():
        raise memory.MemoryReadError("nope")

    monkeypatch.setattr(memory, "load_records", boom)
    result = memory.evaluate(good_facts())
    assert result["decision"] == "SKIP"
    assert "memory_unreadable" in result["matched_facts"]


def test_json_unreadable_fail_closed():
    with open(CONFIG.memory_json_path, "w") as fh:
        fh.write("{not json")
    try:
        memory.load_records()
        raised = False
    except memory.MemoryReadError:
        raised = True
    assert raised
    result = memory.evaluate(good_facts())
    assert result["decision"] == "SKIP"
