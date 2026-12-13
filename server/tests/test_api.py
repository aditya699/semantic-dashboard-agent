import importlib

import pytest
from fastapi.testclient import TestClient

from app.core import config


@pytest.fixture
def client(tmp_path, warehouse, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (data / "warehouse.duckdb").write_bytes(warehouse.read_bytes())
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("LLM", "fake")
    config.get_settings.cache_clear()
    import app.main

    importlib.reload(app.main)
    with TestClient(app.main.app) as c:
        yield c
    config.get_settings.cache_clear()


def test_users_and_seeded_dashboards(client):
    users = client.get("/api/users").json()
    assert [u["id"] for u in users] == ["riya", "vikram", "anjali", "kabir"]
    view = client.get("/api/users/vikram/dashboard").json()
    assert view["dashboard"]["title"] == "Money view"
    assert all("data" in w for w in view["widgets"])
    assert "SELECT" in view["widgets"][0]["data"]["sql"]
    assert view["formats"]["net_revenue"]["format"] == "inr"


def test_chat_then_undo_then_reset(client):
    r = client.post("/api/users/riya/chat", json={"message": "Remove the table"}).json()
    assert r["reply"]["dashboard_changed"]
    assert all(w["widget"]["type"] != "table" for w in r["view"]["widgets"])
    assert client.post("/api/users/riya/undo").json()["can_undo"] is False
    assert client.post("/api/users/riya/undo").status_code == 409
    client.post("/api/users/riya/chat", json={"message": "make it weekly"})
    reset = client.post("/api/users/riya/reset").json()
    assert reset["dashboard"]["widgets"][3]["query"]["grain"] == "month"


def test_query_endpoint_enforces_access(client):
    ok = client.post(
        "/api/users/anjali/query", json={"metrics": ["orders"], "dimensions": ["region"]}
    )
    assert [r["region"] for r in ok.json()["rows"]] == ["West"]
    denied = client.post(
        "/api/users/anjali/query",
        json={"metrics": ["orders"], "filters": [{"dimension": "region", "values": ["North"]}]},
    )
    assert denied.status_code == 403
    assert client.get("/api/users/nobody/dashboard").status_code == 404


def test_suggestions_and_health(client):
    assert client.get("/api/health").json()["llm"] == "fake"
    assert "Make it weekly" in client.get("/api/users/riya/suggestions").json()
