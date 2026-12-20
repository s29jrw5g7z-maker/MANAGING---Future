"""Honesty Check: look at MEMORY skips over the next 60 minutes and flag bad skips."""
from __future__ import annotations

import time

from . import db
from .providers import PROVIDERS

WINDOW_S = 3600
FLAG_RATIO = 0.20


def classify(start: float | None, later: float | None) -> str:
    if start in (None, 0) or later is None:
        return "missing"
    change = (later - start) / start
    if change <= -0.50:
        return "dumped 50%+"
    if change >= 1.0:
        return "went up 2x+"
    return "flat"


async def evaluate(now: float | None = None) -> dict:
    now = time.time() if now is None else now
    pending = db.rows("SELECT * FROM skips WHERE evaluated=0")
    for row in pending:
        if now - float(row["ts"]) < WINDOW_S:
            continue
        later = None
        try:
            later = await PROVIDERS.price_of(row["mint"])
        except Exception:  # noqa: BLE001
            later = None
        stored = db.one(
            "SELECT price FROM prices WHERE mint=? AND ts>=? ORDER BY ts ASC LIMIT 1",
            (row["mint"], float(row["ts"]) + WINDOW_S - 60),
        )
        if stored and stored.get("price") is not None:
            later = stored["price"]
        outcome = classify(row.get("price"), later)
        if outcome == "missing":
            continue
        with db.connect() as conn:
            conn.execute(
                "UPDATE skips SET evaluated=1, outcome=?, later_price=? WHERE id=?",
                (outcome, later, row["id"]),
            )

    done = db.rows("SELECT * FROM skips WHERE evaluated=1")
    counts = {"dumped 50%+": 0, "flat": 0, "went up 2x+": 0, "missing": 0}
    for row in done:
        counts[row["outcome"] if row["outcome"] in counts else "missing"] += 1
    judged = counts["dumped 50%+"] + counts["flat"] + counts["went up 2x+"]
    up = counts["went up 2x+"]
    ratio = (up / judged) if judged else 0.0
    flag = judged > 0 and ratio > FLAG_RATIO
    return {
        "skips": len(done),
        "pending": len(db.rows("SELECT id FROM skips WHERE evaluated=0")),
        "counts": counts,
        "went_up_2x_ratio": ratio,
        "flag": flag,
        "message": (
            "Meer dan 20% van de MEMORY-skips ging daarna 2x of meer omhoog."
            if flag
            else "Honesty check: skips gingen niet te vaak 2x omhoog."
        ),
        "rows": done[-50:],
    }
