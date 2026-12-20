import asyncio
import time

from gigobot import honesty, pipeline
from gigobot.tests.conftest import good_facts


def test_honesty_flags_when_skips_ran():
    from gigobot import db

    now = time.time()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO skips(ts, mint, price, record_id, match_score, evaluated, outcome, later_price) "
            "VALUES (?, 'A', 1.0, 'r', 90, 1, 'went up 2x+', 2.5)",
            (now - 4000,),
        )
        conn.execute(
            "INSERT INTO skips(ts, mint, price, record_id, match_score, evaluated, outcome, later_price) "
            "VALUES (?, 'B', 1.0, 'r', 90, 1, 'flat', 1.0)",
            (now - 4000,),
        )
    report = asyncio.run(honesty.evaluate(now))
    assert report["flag"] is True
    assert "20%" in report["message"]


def test_pipeline_buy_and_memory_skip(monkeypatch):
    async def facts(mint):
        return good_facts(mint)

    monkeypatch.setattr("gigobot.pipeline.PROVIDERS.token_facts", facts)
    bought = asyncio.run(pipeline.consider_buy("GoodMint1111111111111111111111111111", "velocity", good_facts("GoodMint1111111111111111111111111111")))
    assert bought["outcome"] == "bought"
    from gigobot.config import KNOWN_RUG_MINT
    skipped = asyncio.run(pipeline.consider_buy(KNOWN_RUG_MINT, "mirror", good_facts(KNOWN_RUG_MINT)))
    assert skipped["outcome"] in ("kill", "skip")
