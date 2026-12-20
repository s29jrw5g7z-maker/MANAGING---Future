"""Hard security gates. Fail closed: missing fields, API errors, blocklist hits reject."""
from __future__ import annotations

from . import blocklist, db
from .config import CONFIG
from .logutil import event


class Kill(Exception):
    def __init__(self, rule: str, detail: str):
        super().__init__(f"{rule}: {detail}")
        self.rule = rule
        self.detail = detail


def _num(facts: dict, key: str) -> float:
    if key not in facts or facts[key] in (None, "", "missing"):
        raise Kill("missing_field", key)
    try:
        return float(facts[key])
    except (TypeError, ValueError) as exc:
        raise Kill("missing_field", key) from exc


def _known_ruggers() -> set[str]:
    ruggers: set[str] = set()
    try:
        from .memory import load_records, _facts_dict

        for rec in load_records():
            facts = _facts_dict(rec.get("token_facts"))
            for item in facts.get("ruggers") or []:
                if item and item != "missing":
                    ruggers.add(str(item))
            funder = facts.get("dev_funder")
            if funder and funder != "missing":
                ruggers.add(str(funder))
            creator = facts.get("creator")
            if rec.get("pattern") == "multi_wallet_rugpull" and creator and creator != "missing":
                ruggers.add(str(creator))
    except Exception as exc:  # noqa: BLE001
        raise Kill("memory_unreadable", type(exc).__name__) from exc
    return ruggers


def check(facts: dict) -> dict:
    """Run hard kills. Returns evidence or raises Kill."""
    mint = facts.get("mint")
    if not mint or mint == "missing":
        raise Kill("missing_field", "mint")

    if blocklist.contains(mint):
        raise Kill("blocklist", mint)
    if facts.get("rugged") is True:
        raise Kill("rugged", mint)

    ruggers = _known_ruggers()
    funder = facts.get("dev_funder")
    if funder in (None, "", "missing"):
        raise Kill("missing_field", "dev_funder")
    if funder in ruggers:
        raise Kill("dev_funded_by_rugger", str(funder))

    bundled = _num(facts, "bundled_block0_pct")
    if bundled >= CONFIG.max_bundled_block0_pct:
        raise Kill("bundled_block0", f"{bundled:.1f}% >= {CONFIG.max_bundled_block0_pct:.1f}%")

    snipers = _num(facts, "sniper_pct")
    if snipers >= CONFIG.max_sniper_pct:
        raise Kill("snipers", f"{snipers:.1f}% >= {CONFIG.max_sniper_pct:.1f}%")

    if CONFIG.holder_concentration_gate:
        top10 = _num(facts, "top10_pct")
        if top10 >= CONFIG.max_top10_holder_pct:
            raise Kill("top10_concentration", f"{top10:.1f}% >= {CONFIG.max_top10_holder_pct:.1f}%")

    if facts.get("in_first_hour") is False:
        pump = 0.0
    else:
        pump = _num(facts, "first_hour_pct")
        if pump >= CONFIG.max_first_hour_pump_pct:
            raise Kill("first_hour_pump", f"{pump:.1f}% >= {CONFIG.max_first_hour_pump_pct:.1f}%")

    mint_auth = facts.get("mint_authority")
    freeze_auth = facts.get("freeze_authority")
    if mint_auth not in (None, "", "revoked"):
        raise Kill("mint_authority", str(mint_auth))
    if freeze_auth not in (None, "", "revoked"):
        raise Kill("freeze_authority", str(freeze_auth))
    if facts.get("mint_authority", "missing") == "missing" and "mint_authority" not in facts:
        raise Kill("missing_field", "mint_authority")
    if "freeze_authority" not in facts:
        raise Kill("missing_field", "freeze_authority")

    return {
        "mint": mint,
        "bundled_block0_pct": bundled,
        "sniper_pct": snipers,
        "first_hour_pct": pump,
    }


def run(facts: dict) -> dict:
    mint = str(facts.get("mint") or "missing")
    try:
        evidence = check(facts)
    except Kill as kill:
        event("KILL", mint=mint, reason=kill.rule, detail=kill.detail)
        db.log_event("kill", f"{kill.rule}: {kill.detail}", mint)
        return {"ok": False, "rule": kill.rule, "detail": kill.detail}
    except Exception as exc:  # noqa: BLE001
        event("KILL", mint=mint, reason="filter_error", detail=type(exc).__name__)
        db.log_event("kill", f"filter_error: {type(exc).__name__}", mint)
        return {"ok": False, "rule": "filter_error", "detail": type(exc).__name__}
    return {"ok": True, "evidence": evidence}
