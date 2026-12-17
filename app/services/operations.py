"""Inventory intelligence: stock status, expiry/wastage risk, procurement."""
from __future__ import annotations

import math
from datetime import date

from app.db import rows
from app.services.forecasting import forecast

Z_95 = 1.65  # ~95% service level


def _history(conn, med_id: int) -> list[tuple[str, int]]:
    cur = conn.execute("SELECT date, quantity FROM usage_log WHERE medicine_id=? ORDER BY date", (med_id,))
    return [(r["date"], r["quantity"]) for r in cur.fetchall()]


def _batches(conn, med_id: int, today: date) -> list[dict]:
    cur = conn.execute(
        "SELECT * FROM batches WHERE medicine_id=? AND quantity>0 ORDER BY expiry_date", (med_id,)
    )
    out = []
    for b in rows(cur):
        b["days_to_expiry"] = (date.fromisoformat(b["expiry_date"]) - today).days
        out.append(b)
    return out


def medicine_status(conn, med: dict, today: date | None = None) -> dict:
    today = today or date.today()
    batches = _batches(conn, med["id"], today)
    usable = [b for b in batches if b["days_to_expiry"] > 0]
    stock = sum(b["quantity"] for b in usable)
    expired_qty = sum(b["quantity"] for b in batches if b["days_to_expiry"] <= 0)

    fc = forecast(_history(conn, med["id"]), horizon=60)
    daily = fc["avg_daily_demand"]
    days_cover = round(stock / daily, 1) if daily > 0 else None

    # Wastage simulation: consume batches FEFO (first-expiry-first-out) at forecast rate
    at_risk_qty, consumed_until = 0, 0.0
    for b in usable:
        can_use = max(0.0, daily * b["days_to_expiry"] - consumed_until)
        used = min(b["quantity"], can_use)
        consumed_until += used
        at_risk_qty += b["quantity"] - used
    at_risk_qty = int(round(at_risk_qty))

    if stock == 0:
        status = "out_of_stock"
    elif stock <= med["reorder_level"] or (days_cover is not None and days_cover < med["lead_time_days"]):
        status = "low"
    elif days_cover is not None and days_cover > 120:
        status = "overstock"
    else:
        status = "healthy"

    return {
        **med,
        "stock": stock,
        "expired_qty": expired_qty,
        "status": status,
        "days_of_cover": days_cover,
        "avg_daily_demand": daily,
        "forecast_mape_pct": fc["backtest_mape_pct"],
        "at_risk_qty": at_risk_qty,
        "at_risk_value": round(at_risk_qty * med["unit_cost"], 2),
        "expired_value": round(expired_qty * med["unit_cost"], 2),
        "next_expiry": usable[0]["expiry_date"] if usable else None,
    }


def all_status(conn, today: date | None = None) -> list[dict]:
    meds = rows(conn.execute("SELECT * FROM medicines ORDER BY name"))
    return [medicine_status(conn, m, today) for m in meds]


def expiry_alerts(conn, days: int = 90, today: date | None = None) -> list[dict]:
    today = today or date.today()
    statuses = {s["id"]: s for s in all_status(conn, today)}
    cur = conn.execute(
        """SELECT b.*, m.name, m.unit_cost FROM batches b JOIN medicines m ON m.id=b.medicine_id
           WHERE b.quantity>0 ORDER BY b.expiry_date"""
    )
    alerts = []
    for b in rows(cur):
        dte = (date.fromisoformat(b["expiry_date"]) - today).days
        if dte > days:
            continue
        s = statuses[b["medicine_id"]]
        expected_use = s["avg_daily_demand"] * max(dte, 0)
        if dte <= 0:
            severity, action = "expired", "Quarantine and dispose per biomedical waste rules; file supplier return if eligible."
        elif b["quantity"] > expected_use:
            severity = "critical" if dte <= 30 else "warning"
            action = ("Transfer surplus to a higher-demand branch or negotiate supplier return; "
                      "prioritise this batch for dispensing (FEFO).")
        else:
            severity, action = "ok", "Will be consumed before expiry at current demand. Keep FEFO."
        alerts.append({
            "batch_id": b["id"], "medicine_id": b["medicine_id"], "medicine": b["name"],
            "batch_no": b["batch_no"], "quantity": b["quantity"], "expiry_date": b["expiry_date"],
            "days_to_expiry": dte, "expected_use_before_expiry": round(expected_use),
            "value": round(b["quantity"] * b["unit_cost"], 2),
            "severity": severity, "recommended_action": action,
        })
    return alerts


def procurement_plan(conn, today: date | None = None) -> list[dict]:
    """Reorder point = demand over lead time + safety stock. Order up to 30 days of cover."""
    plan = []
    for s in all_status(conn, today):
        lt = s["lead_time_days"]
        meds_hist = _history(conn, s["id"])
        fc = forecast(meds_hist, horizon=lt + 30)
        lt_demand = sum(p["forecast"] for p in fc["points"][:lt])
        cycle_demand = sum(p["forecast"] for p in fc["points"])
        safety = Z_95 * fc["std_daily_demand"] * math.sqrt(lt)
        reorder_point = max(lt_demand + safety, s["reorder_level"])
        if s["stock"] <= reorder_point:
            qty = max(0, math.ceil(cycle_demand + safety - s["stock"]))
            if qty == 0:
                continue
            plan.append({
                "medicine_id": s["id"], "medicine": s["name"], "supplier": s["supplier"],
                "current_stock": s["stock"], "reorder_point": round(reorder_point),
                "safety_stock": round(safety), "recommended_qty": qty,
                "estimated_cost": round(qty * s["unit_cost"], 2),
                "urgency": "urgent" if s["stock"] < lt_demand else "normal",
                "reason": f"Stock {s['stock']} ≤ reorder point {round(reorder_point)} "
                          f"(lead time {lt}d, ~{s['avg_daily_demand']}/day).",
            })
    plan.sort(key=lambda p: (p["urgency"] != "urgent", -p["estimated_cost"]))
    return plan


def insights(conn, today: date | None = None) -> dict:
    statuses = all_status(conn, today)
    alerts = expiry_alerts(conn, 90, today)
    plan = procurement_plan(conn, today)
    kpis = {
        "total_medicines": len(statuses),
        "inventory_value": round(sum(s["stock"] * s["unit_cost"] for s in statuses), 2),
        "low_or_out": sum(s["status"] in ("low", "out_of_stock") for s in statuses),
        "overstock": sum(s["status"] == "overstock" for s in statuses),
        "value_at_risk_of_expiry": round(sum(s["at_risk_value"] for s in statuses), 2),
        "expired_value": round(sum(s["expired_value"] for s in statuses), 2),
        "reorder_items": len(plan),
        "reorder_cost": round(sum(p["estimated_cost"] for p in plan), 2),
    }
    notes = []
    for s in sorted(statuses, key=lambda x: -x["at_risk_value"])[:3]:
        if s["at_risk_value"] > 0:
            notes.append(f"{s['name']}: ₹{s['at_risk_value']:,.0f} likely to expire unused "
                         f"({s['at_risk_qty']} {s['unit']}). Consider redistribution or smaller orders.")
    for p in plan:
        if p["urgency"] == "urgent":
            notes.append(f"{p['medicine']} may stock out before the next delivery — order {p['recommended_qty']} now.")
    for s in statuses:
        if s["status"] == "overstock":
            notes.append(f"{s['name']} has {s['days_of_cover']} days of cover — pause reorders.")
    if any(a["severity"] == "expired" for a in alerts):
        notes.append("Expired batches present in stock — remove from dispensing immediately.")
    return {"kpis": kpis, "insights": notes or ["All inventory is healthy."]}
