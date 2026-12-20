from fastapi.testclient import TestClient

from gigobot.dashboard import app
from gigobot.tests.conftest import good_facts


def test_dashboard_and_endpoints():
    with TestClient(app) as client:
        assert client.get("/healthz").json()["mode"] == "paper"
        home = client.get("/")
        assert home.status_code == 200
        assert "GIGO BOT v2" in home.text
        state = client.get("/api/state").json()
        assert state["wallet_list_empty"] is True
        assert state["velocity_enabled"] is False
        r = client.post("/api/velocity", json={"on": True}, headers={"X-Gigo": "1"})
        assert r.json()["velocity_enabled"] is True
        honesty = client.get("/api/honesty").json()
        assert "flag" in honesty
        mem = client.get("/api/memory").json()
        assert mem["ok"] is True
        assert any(rec["pattern"] == "multi_wallet_rugpull" for rec in mem["records"])
