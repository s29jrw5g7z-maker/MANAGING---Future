"""Trade Memory gate. Compatible with tradememory-protocol field names used here:
record_id, pattern, token_facts, entry_reason, result, lesson, timestamp.
Missing values are stored as the literal string "missing". Fail-closed on read errors.
Memory decides only whether to trade, never the size.
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import db
from .config import CONFIG, KNOWN_RUG_MINT
from .logutil import event

FIELDS = ("record_id", "pattern", "token_facts", "entry_reason", "result", "lesson", "timestamp")


class MemoryReadError(RuntimeError):
    pass


def _missing(value: Any) -> Any:
    if value is None or value == "":
        return "missing"
    return value


def normalize(record: dict) -> dict:
    facts = record.get("token_facts")
    if facts in (None, ""):
        facts = "missing"
    elif isinstance(facts, str):
        try:
            parsed = json.loads(facts)
            facts = parsed if parsed not in (None, "") else "missing"
        except json.JSONDecodeError:
            pass
    return {
        "record_id": str(_missing(record.get("record_id"))),
        "pattern": str(_missing(record.get("pattern"))),
        "token_facts": facts,
        "entry_reason": str(_missing(record.get("entry_reason"))),
        "result": str(_missing(record.get("result"))),
        "lesson": str(_missing(record.get("lesson"))),
        "timestamp": str(_missing(record.get("timestamp"))),
    }


def _facts_dict(facts: Any) -> dict:
    if isinstance(facts, dict):
        return facts
    if isinstance(facts, str) and facts != "missing":
        try:
            parsed = json.loads(facts)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def seed_record() -> dict:
    return normalize(
        {
            "record_id": f"seed-{KNOWN_RUG_MINT}",
            "pattern": "multi_wallet_rugpull",
            "token_facts": {
                "mint": KNOWN_RUG_MINT,
                "note": "known multi-wallet rugpull",
            },
            "entry_reason": "missing",
            "result": "loss",
            "lesson": "never buy this mint; multi-wallet rugpull",
            "timestamp": "2026-12-20T00:00:00Z",
        }
    )


def _write_json(records: list[dict]) -> None:
    path = Path(CONFIG.memory_json_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def load_records() -> list[dict]:
    """Read every loss record. Any failure raises MemoryReadError (caller fail-closes)."""
    try:
        rows = db.rows("SELECT * FROM memory ORDER BY timestamp ASC")
    except Exception as exc:  # noqa: BLE001
        raise MemoryReadError(f"memory store unreadable: {type(exc).__name__}") from exc
    records = [normalize(row) for row in rows]
    json_path = Path(CONFIG.memory_json_path)
    if json_path.exists():
        try:
            extra = json.loads(json_path.read_text())
        except Exception as exc:  # noqa: BLE001
            raise MemoryReadError(f"memory json unreadable: {type(exc).__name__}") from exc
        if not isinstance(extra, list):
            raise MemoryReadError("memory json is not a list")
        seen = {r["record_id"] for r in records}
        for item in extra:
            if isinstance(item, dict):
                rec = normalize(item)
                if rec["record_id"] not in seen:
                    records.append(rec)
                    seen.add(rec["record_id"])
    return records


def save_record(record: dict) -> dict:
    rec = normalize(record)
    facts = rec["token_facts"]
    facts_sql = json.dumps(facts) if isinstance(facts, dict) else str(facts)
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO memory(record_id, pattern, token_facts, entry_reason, result, lesson, timestamp) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                rec["record_id"],
                rec["pattern"],
                facts_sql,
                rec["entry_reason"],
                rec["result"],
                rec["lesson"],
                rec["timestamp"],
            ),
        )
    try:
        _write_json(load_records())
    except MemoryReadError:
        # Keep the previous JSON mirror. Rewriting it with only this record would drop imported rows.
        pass
    return rec


def init_memory() -> None:
    existing = db.one("SELECT record_id FROM memory WHERE record_id=?", (f"seed-{KNOWN_RUG_MINT}",))
    if not existing:
        save_record(seed_record())
    else:
        try:
            _write_json(load_records())
        except MemoryReadError:
            pass


def score_against(coin_facts: dict, record: dict) -> tuple[int, list[str]]:
    matched: list[str] = []
    rec_facts = _facts_dict(record.get("token_facts"))
    mint = coin_facts.get("mint")
    rec_mint = rec_facts.get("mint")
    if mint and rec_mint and mint == rec_mint:
        return 100, ["mint"]

    score = 0
    if record.get("pattern") and record.get("pattern") != "missing":
        if coin_facts.get("pattern") == record.get("pattern"):
            score += 40
            matched.append("pattern")

    creator = coin_facts.get("creator")
    ruggers = rec_facts.get("ruggers") or []
    if creator and creator != "missing" and creator in ruggers:
        score += 50
        matched.append("creator")
    funder = coin_facts.get("dev_funder")
    if funder and funder != "missing" and (funder in ruggers or funder == rec_facts.get("dev_funder")):
        score += 40
        matched.append("dev_funder")

    for key in ("bundled_block0_pct", "sniper_pct", "top10_pct", "dev_pct"):
        left, right = coin_facts.get(key), rec_facts.get(key)
        if left in (None, "missing") or right in (None, "missing"):
            continue
        try:
            if abs(float(left) - float(right)) <= 5:
                score += 10
                matched.append(key)
        except (TypeError, ValueError):
            continue

    if record.get("pattern") == "multi_wallet_rugpull":
        bundled = coin_facts.get("bundled_block0_pct")
        snipers = coin_facts.get("sniper_pct")
        try:
            if bundled not in (None, "missing") and float(bundled) >= 20:
                score += 25
                matched.append("bundled_block0_pct")
            if snipers not in (None, "missing") and float(snipers) >= 25:
                score += 20
                matched.append("sniper_pct")
        except (TypeError, ValueError):
            pass

    return min(int(score), 100), matched


def evaluate(coin_facts: dict, now: float | None = None) -> dict:
    """MEMORY seat: CLEAR / WATCH / SKIP. Fail-closed SKIP if the store cannot be read."""
    now = time.time() if now is None else now
    mint = str(coin_facts.get("mint") or "missing")
    try:
        records = load_records()
    except MemoryReadError as exc:
        event("SKIP", mint=mint, reason="memory_unreadable", detail=str(exc))
        db.log_event("skip", "memory_unreadable", mint)
        return {
            "decision": "SKIP",
            "closest_record": "missing",
            "pattern": "missing",
            "match_score": 100,
            "matched_facts": ["memory_unreadable"],
            "reason": "memory store cannot be read",
        }

    best = None
    best_score = -1
    best_matched: list[str] = []
    for rec in records:
        score, matched = score_against(coin_facts, rec)
        if score > best_score:
            best_score = score
            best = rec
            best_matched = matched

    closest = best["record_id"] if best else "missing"
    pattern = best["pattern"] if best else "missing"
    match_score = max(best_score, 0)

    if match_score >= CONFIG.memory_skip_score:
        decision = "SKIP"
        reason = f"memory match_score={match_score} record={closest}"
        event("SKIP", mint=mint, reason=reason, match_score=match_score, record_id=closest)
        db.log_event("skip", reason, mint, {"record_id": closest, "match_score": match_score})
        _record_skip(mint, coin_facts.get("price"), closest, match_score, now)
        _clear_watch(mint)
    elif match_score >= CONFIG.memory_watch_score:
        prior = db.one("SELECT * FROM watches WHERE mint=?", (mint,))
        if prior and now - float(prior["first_ts"]) >= CONFIG.memory_watch_recheck_s:
            decision = "SKIP"
            reason = f"second watch match_score={match_score} record={closest}"
            event("SKIP", mint=mint, reason=reason, match_score=match_score, record_id=closest)
            db.log_event("skip", reason, mint, {"record_id": closest, "match_score": match_score})
            _record_skip(mint, coin_facts.get("price"), closest, match_score, now)
            _clear_watch(mint)
        elif prior:
            decision = "WATCH"
            reason = f"watch pending recheck match_score={match_score}"
            event("WATCH", mint=mint, reason=reason, match_score=match_score)
        else:
            with db.connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO watches(mint, first_ts, score, record_id) VALUES (?, ?, ?, ?)",
                    (mint, now, match_score, closest),
                )
            decision = "WATCH"
            reason = f"watch match_score={match_score} recheck in {CONFIG.memory_watch_recheck_s}s"
            event("WATCH", mint=mint, reason=reason, match_score=match_score, record_id=closest)
            db.log_event("watch", reason, mint)
    else:
        decision = "CLEAR"
        reason = f"memory clear match_score={match_score}"
        _clear_watch(mint)

    return {
        "decision": decision,
        "closest_record": closest,
        "pattern": pattern,
        "match_score": match_score,
        "matched_facts": best_matched,
        "reason": reason,
    }


def _record_skip(mint: str, price: Any, record_id: str, match_score: int, now: float) -> None:
    try:
        px = float(price) if price not in (None, "", "missing") else None
    except (TypeError, ValueError):
        px = None
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO skips(ts, mint, price, record_id, match_score) VALUES (?, ?, ?, ?, ?)",
            (now, mint, px, record_id, match_score),
        )


def _clear_watch(mint: str) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM watches WHERE mint=?", (mint,))


def record_loss(mint: str, facts: dict | None, entry_reason: str | None, pnl_pct: float | None, lesson: str | None) -> dict:
    facts = dict(facts or {})
    if mint:
        facts.setdefault("mint", mint)
    rec = {
        "record_id": f"loss-{uuid.uuid4().hex[:12]}",
        "pattern": facts.get("pattern") or "losing_trade",
        "token_facts": facts or "missing",
        "entry_reason": entry_reason,
        "result": f"loss {pnl_pct:.2f}%" if pnl_pct is not None else "missing",
        "lesson": lesson,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    saved = save_record(rec)
    event("MEMORY", mint=mint, reason="loss_recorded", record_id=saved["record_id"])
    return saved
