import os
import tempfile
from datetime import date, timedelta

os.environ["MEDIOPS_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.forecasting import forecast
from app.services.research import extractive_summary, parse_pubmed_xml


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        c.post("/api/admin/reseed")
        yield c


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_seeded_inventory_has_all_statuses(client):
    meds = client.get("/api/medicines").json()
    assert len(meds) == 12
    statuses = {m["status"] for m in meds}
    assert {"low", "overstock"} <= statuses


def test_create_medicine_and_dispense_fefo(client):
    r = client.post("/api/medicines", json={"name": "Test Drug", "unit_cost": 10, "reorder_level": 5})
    assert r.status_code == 201
    mid = r.json()["id"]
    today = date.today()
    client.post(f"/api/medicines/{mid}/batches", json={"batch_no": "LATE", "quantity": 10,
                "expiry_date": (today + timedelta(days=200)).isoformat()})
    client.post(f"/api/medicines/{mid}/batches", json={"batch_no": "SOON", "quantity": 5,
                "expiry_date": (today + timedelta(days=20)).isoformat()})
    client.post(f"/api/medicines/{mid}/batches", json={"batch_no": "DEAD", "quantity": 50,
                "expiry_date": (today - timedelta(days=1)).isoformat()})
    r = client.post(f"/api/medicines/{mid}/dispense", json={"quantity": 7})
    assert r.status_code == 200
    assert r.json()["from_batches"] == [{"batch_no": "SOON", "quantity": 5}, {"batch_no": "LATE", "quantity": 2}]
    # expired stock must not be dispensable
    r = client.post(f"/api/medicines/{mid}/dispense", json={"quantity": 20})
    assert r.status_code == 400
    detail = client.get(f"/api/medicines/{mid}").json()
    assert detail["stock"] == 8 and detail["expired_qty"] == 50


def test_duplicate_medicine_rejected(client):
    assert client.post("/api/medicines", json={"name": "Paracetamol 500mg"}).status_code == 409


def test_forecast_endpoint(client):
    f = client.get("/api/forecast/1?horizon=30").json()
    assert len(f["points"]) == 30
    assert f["method"] == "holt-dow"
    assert all(p["forecast"] >= 0 for p in f["points"])
    assert f["backtest_mape_pct"] is not None and f["backtest_mape_pct"] < 50


def test_forecast_tracks_constant_series():
    start = date(2026, 1, 1)
    hist = [((start + timedelta(days=i)).isoformat(), 20) for i in range(60)]
    f = forecast(hist, 10)
    assert all(abs(p["forecast"] - 20) < 1 for p in f["points"])


def test_forecast_short_history_falls_back():
    f = forecast([("2026-01-01", 5), ("2026-01-02", 7)], 5)
    assert f["method"] == "naive-average" and len(f["points"]) == 5


def test_expiry_alerts(client):
    alerts = client.get("/api/alerts/expiry?days=90").json()
    sev = {a["severity"] for a in alerts}
    assert "expired" in sev and ("critical" in sev or "warning" in sev)


def test_procurement_and_orders(client):
    plan = client.get("/api/procurement/recommendations").json()
    assert plan and all(p["recommended_qty"] > 0 for p in plan)
    created = client.post("/api/procurement/orders").json()["created"]
    assert created == len(plan)
    assert len(client.get("/api/procurement/orders").json()) >= created


def test_insights(client):
    r = client.get("/api/insights").json()
    assert r["kpis"]["total_medicines"] >= 12
    assert r["insights"]


def test_frontend_served(client):
    assert "MediOps" in client.get("/").text


def test_pubmed_parser_and_summary():
    xml = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID><Article>
    <Journal><Title>Test Journal</Title><JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue></Journal>
    <ArticleTitle>Metformin and outcomes</ArticleTitle><Abstract>
    <AbstractText>Background text here. Metformin reduced events significantly in patients. Other filler sentence.</AbstractText>
    </Abstract></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""
    papers = parse_pubmed_xml(xml)
    assert papers[0]["pmid"] == "123" and papers[0]["year"] == "2024"
    s = extractive_summary(papers[0]["abstract"], n=1)
    assert "Metformin reduced" in s
