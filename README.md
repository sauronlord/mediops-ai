# MediOps AI ✚

**AI-powered healthcare operations & intelligence platform** that helps hospitals and pharmacies manage medical inventory, forecast demand, reduce medicine wastage, streamline procurement, and search medical research.

![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688) ![License](https://img.shields.io/badge/license-MIT-green)

## Features

| Module | What it does |
|---|---|
| **Inventory** | Medicines with batch-level tracking (quantity, expiry). Receive batches, dispense stock **FEFO** (first-expiry-first-out), expired batches are blocked from dispensing. |
| **Demand forecasting** | Holt's linear exponential smoothing with damped trend + day-of-week seasonality. Reports a **backtest MAPE** so you can judge accuracy. |
| **Expiry & wastage** | Simulates FEFO consumption at forecast demand to estimate **stock (and ₹ value) that will expire unused**, with severity levels and recommended actions. |
| **Procurement** | Reorder point = lead-time demand + safety stock (95% service level). Recommends order quantities for 30 days of cover and generates draft purchase orders. |
| **AI insights** | Dashboard KPIs + prioritised, plain-language action items (stock-out risk, overstock, value at risk). |
| **Research assistant** | Live **PubMed** search with key-finding extraction per paper. Add an Anthropic or OpenAI key to get an LLM-written evidence summary with citations. |

## Quick start

```bash
git clone https://github.com/sauronlord/mediops-ai.git
cd mediops-ai
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open **http://localhost:8000** — the database is auto-seeded with 12 medicines and 120 days of realistic usage data (low stock, overstock, near-expiry and expired scenarios included).
Interactive API docs: **http://localhost:8000/docs**

### Docker

```bash
docker build -t mediops-ai .
docker run -p 8000:8000 mediops-ai
```

### Optional: LLM research summaries

```bash
cp .env.example .env   # then set ANTHROPIC_API_KEY or OPENAI_API_KEY
export $(grep -v '^#' .env | xargs)
```

## API overview

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/medicines` | All medicines with stock status, days of cover, expiry risk |
| POST | `/api/medicines` | Add a medicine |
| GET | `/api/medicines/{id}` | Medicine detail + batches |
| POST | `/api/medicines/{id}/batches` | Receive a batch |
| POST | `/api/medicines/{id}/dispense` | Dispense FEFO and log usage |
| GET | `/api/forecast/{id}?horizon=30` | Demand forecast + history |
| GET | `/api/alerts/expiry?days=90` | Expiry alerts with recommended actions |
| GET | `/api/procurement/recommendations` | Reorder recommendations |
| POST | `/api/procurement/orders` | Create draft POs from recommendations |
| GET | `/api/insights` | KPIs + AI insights |
| GET | `/api/research?q=...` | PubMed research search |

## Project structure

```
app/
  main.py               FastAPI routes
  db.py                 SQLite schema & helpers
  seed.py               Demo data generator
  services/
    forecasting.py      Holt + seasonality forecasting, backtesting
    operations.py       Stock status, wastage simulation, procurement logic
    research.py         PubMed client + summarisation
  static/               Dashboard (HTML/CSS/JS + Chart.js)
tests/                  pytest suite
```

## Tests

```bash
pytest -q
```

## Roadmap

- Multi-branch inventory with automatic surplus transfer suggestions
- ML models (Prophet / LightGBM) for demand with external signals (seasonal disease trends)
- Supplier lead-time learning from PO history
- Auth & role-based access (pharmacist, procurement, admin)

> ⚠️ Research summaries are for information only and are not medical advice.

## License

MIT
