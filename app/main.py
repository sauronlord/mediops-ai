"""MediOps AI — FastAPI application."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import date, datetime
from datetime import date as _Date
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.db import get_conn, init_db, rows
from app.services import operations as ops
from app.services.forecasting import forecast
from app.services.research import research

STATIC = os.path.join(os.path.dirname(__file__), "static")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with get_conn() as conn:
        empty = conn.execute("SELECT COUNT(*) FROM medicines").fetchone()[0] == 0
    if empty and os.getenv("MEDIOPS_AUTOSEED", "1") == "1":
        from app.seed import seed
        seed()
    yield


app = FastAPI(title="MediOps AI", version="1.0.0",
              description="AI-powered healthcare operations & intelligence platform", lifespan=lifespan)


# ---------- schemas ----------
class MedicineIn(BaseModel):
    name: str = Field(min_length=1)
    category: str = "General"
    unit: str = "unit"
    unit_cost: float = Field(ge=0, default=0)
    reorder_level: int = Field(ge=0, default=0)
    lead_time_days: int = Field(ge=1, default=7)
    supplier: str = "Default Supplier"


class BatchIn(BaseModel):
    batch_no: str
    quantity: int = Field(gt=0)
    expiry_date: date
    received_date: date | None = None


class DispenseIn(BaseModel):
    quantity: int = Field(gt=0)
    date: Optional[_Date] = None


def _get_med(conn, med_id: int) -> dict:
    r = conn.execute("SELECT * FROM medicines WHERE id=?", (med_id,)).fetchone()
    if not r:
        raise HTTPException(404, "Medicine not found")
    return dict(r)


# ---------- inventory ----------
@app.get("/api/medicines")
def list_medicines():
    with get_conn() as conn:
        return ops.all_status(conn)


@app.post("/api/medicines", status_code=201)
def create_medicine(m: MedicineIn):
    with get_conn() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO medicines(name,category,unit,unit_cost,reorder_level,lead_time_days,supplier)"
                " VALUES (?,?,?,?,?,?,?)", tuple(m.model_dump().values()))
        except Exception as e:  # unique name
            raise HTTPException(409, f"Could not create medicine: {e}")
        return _get_med(conn, cur.lastrowid)


@app.get("/api/medicines/{med_id}")
def get_medicine(med_id: int):
    with get_conn() as conn:
        med = _get_med(conn, med_id)
        status = ops.medicine_status(conn, med)
        status["batches"] = rows(conn.execute(
            "SELECT * FROM batches WHERE medicine_id=? ORDER BY expiry_date", (med_id,)))
        return status


@app.delete("/api/medicines/{med_id}", status_code=204)
def delete_medicine(med_id: int):
    with get_conn() as conn:
        _get_med(conn, med_id)
        conn.execute("DELETE FROM medicines WHERE id=?", (med_id,))


@app.post("/api/medicines/{med_id}/batches", status_code=201)
def add_batch(med_id: int, b: BatchIn):
    with get_conn() as conn:
        _get_med(conn, med_id)
        cur = conn.execute(
            "INSERT INTO batches(medicine_id,batch_no,quantity,expiry_date,received_date) VALUES (?,?,?,?,?)",
            (med_id, b.batch_no, b.quantity, b.expiry_date.isoformat(),
             (b.received_date or date.today()).isoformat()))
        return dict(conn.execute("SELECT * FROM batches WHERE id=?", (cur.lastrowid,)).fetchone())


@app.post("/api/medicines/{med_id}/dispense")
def dispense(med_id: int, d: DispenseIn):
    """Dispense stock FEFO (first-expiry-first-out), skipping expired batches, and log usage."""
    day = d.date or date.today()
    with get_conn() as conn:
        _get_med(conn, med_id)
        batches = rows(conn.execute(
            "SELECT * FROM batches WHERE medicine_id=? AND quantity>0 AND expiry_date>? ORDER BY expiry_date",
            (med_id, day.isoformat())))
        available = sum(b["quantity"] for b in batches)
        if available < d.quantity:
            raise HTTPException(400, f"Insufficient non-expired stock: {available} available")
        remaining, used = d.quantity, []
        for b in batches:
            take = min(remaining, b["quantity"])
            conn.execute("UPDATE batches SET quantity=quantity-? WHERE id=?", (take, b["id"]))
            used.append({"batch_no": b["batch_no"], "quantity": take})
            remaining -= take
            if remaining == 0:
                break
        conn.execute("INSERT INTO usage_log(medicine_id,date,quantity) VALUES (?,?,?)",
                     (med_id, day.isoformat(), d.quantity))
        return {"dispensed": d.quantity, "from_batches": used}


# ---------- intelligence ----------
@app.get("/api/forecast/{med_id}")
def get_forecast(med_id: int, horizon: int = Query(30, ge=1, le=180)):
    with get_conn() as conn:
        med = _get_med(conn, med_id)
        hist = [(r["date"], r["quantity"]) for r in conn.execute(
            "SELECT date, SUM(quantity) quantity FROM usage_log WHERE medicine_id=? GROUP BY date ORDER BY date",
            (med_id,)).fetchall()]
    result = forecast(hist, horizon)
    result["medicine"] = med["name"]
    result["history"] = [{"date": d, "quantity": q} for d, q in hist[-60:]]
    return result


@app.get("/api/alerts/expiry")
def get_expiry_alerts(days: int = Query(90, ge=1, le=730)):
    with get_conn() as conn:
        return ops.expiry_alerts(conn, days)


@app.get("/api/procurement/recommendations")
def get_procurement():
    with get_conn() as conn:
        return ops.procurement_plan(conn)


@app.post("/api/procurement/orders", status_code=201)
def create_orders():
    """Turn current recommendations into draft purchase orders."""
    now = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        plan = ops.procurement_plan(conn)
        for p in plan:
            conn.execute("INSERT INTO purchase_orders(medicine_id,quantity,estimated_cost,status,created_at)"
                         " VALUES (?,?,?,?,?)", (p["medicine_id"], p["recommended_qty"], p["estimated_cost"],
                                                 "draft", now))
        return {"created": len(plan)}


@app.get("/api/procurement/orders")
def list_orders():
    with get_conn() as conn:
        return rows(conn.execute(
            "SELECT po.*, m.name medicine, m.supplier FROM purchase_orders po "
            "JOIN medicines m ON m.id=po.medicine_id ORDER BY po.id DESC"))


@app.get("/api/insights")
def get_insights():
    with get_conn() as conn:
        return ops.insights(conn)


@app.get("/api/research")
async def get_research(q: str = Query(..., min_length=2), limit: int = Query(5, ge=1, le=20)):
    try:
        return await research(q, limit)
    except Exception as e:
        raise HTTPException(502, f"Research service unavailable: {e}")


@app.post("/api/admin/reseed")
def reseed():
    from app.seed import seed
    seed()
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"status": "ok"}


# ---------- frontend ----------
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))
