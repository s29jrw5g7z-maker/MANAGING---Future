from gigobot import blocklist, filter as hard_filter
from gigobot.config import KNOWN_RUG_MINT
from gigobot.tests.conftest import good_facts


def test_blocklist_seeded_and_kills():
    assert blocklist.contains(KNOWN_RUG_MINT)
    facts = good_facts(KNOWN_RUG_MINT)
    result = hard_filter.run(facts)
    assert result["ok"] is False
    assert result["rule"] == "blocklist"


def test_missing_field_fails_closed():
    facts = good_facts()
    del facts["sniper_pct"]
    result = hard_filter.run(facts)
    assert result["ok"] is False
    assert result["rule"] == "missing_field"


def test_bundled_snipers_top10_and_pump_kill():
    for key, value, rule in (
        ("bundled_block0_pct", 20, "bundled_block0"),
        ("sniper_pct", 25, "snipers"),
        ("top10_pct", 25, "top10_concentration"),
        ("first_hour_pct", 140, "first_hour_pump"),
    ):
        facts = good_facts()
        facts[key] = value
        result = hard_filter.run(facts)
        assert result["ok"] is False, key
        assert result["rule"] == rule


def test_clean_facts_pass():
    assert hard_filter.run(good_facts())["ok"] is True


def test_dev_funded_by_rugger_kills():
    from gigobot import memory

    memory.save_record({
        "record_id": "rugger-1",
        "pattern": "multi_wallet_rugpull",
        "token_facts": {"mint": "OtherMint111111111111111111111111111111", "ruggers": ["Rugger1111111111111111111111111111111"]},
        "entry_reason": "missing",
        "result": "loss",
        "lesson": "avoid",
        "timestamp": "2026-12-20T00:00:00Z",
    })
    facts = good_facts()
    facts["dev_funder"] = "Rugger1111111111111111111111111111111"
    result = hard_filter.run(facts)
    assert result["ok"] is False
    assert result["rule"] == "dev_funded_by_rugger"
