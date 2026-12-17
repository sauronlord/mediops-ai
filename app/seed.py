"""Generate realistic demo data: 12 medicines, batches, 120 days of usage."""
import math
import random
from datetime import date, timedelta

from app.db import get_conn, init_db

MEDICINES = [
    # name, category, unit, cost(₹), reorder, lead, supplier, base daily demand
    ("Paracetamol 500mg", "Analgesic", "tablet", 1.2, 600, 5, "Cipla Distributors", 80),
    ("Amoxicillin 500mg", "Antibiotic", "capsule", 4.5, 300, 7, "Sun Pharma Supply", 35),
    ("Metformin 500mg", "Antidiabetic", "tablet", 2.0, 400, 7, "Lupin Wholesale", 50),
    ("Atorvastatin 10mg", "Cardiac", "tablet", 3.8, 250, 10, "Dr. Reddy's Logistics", 25),
    ("Amlodipine 5mg", "Cardiac", "tablet", 1.9, 300, 7, "Cipla Distributors", 30),
    ("Insulin Glargine 100IU/ml", "Antidiabetic", "vial", 780.0, 20, 14, "Biocon Direct", 2),
    ("Ceftriaxone 1g Inj", "Antibiotic", "vial", 55.0, 60, 7, "Sun Pharma Supply", 8),
    ("Omeprazole 20mg", "GI", "capsule", 2.6, 300, 5, "Lupin Wholesale", 40),
    ("Salbutamol Inhaler", "Respiratory", "inhaler", 145.0, 25, 10, "Cipla Distributors", 3),
    ("ORS Sachet", "GI", "sachet", 6.0, 200, 3, "Local Pharma Co", 20),
    ("Azithromycin 500mg", "Antibiotic", "tablet", 12.0, 150, 7, "Dr. Reddy's Logistics", 15),
    ("Normal Saline 500ml", "IV Fluid", "bottle", 28.0, 100, 4, "Baxter India", 18),
]


def seed(days: int = 120, reset: bool = True, rng_seed: int = 42) -> None:
    rnd = random.Random(rng_seed)
    init_db()
    today = date.today()
    with get_conn() as conn:
        if reset:
            for t in ("purchase_orders", "usage_log", "batches", "medicines"):
                conn.execute(f"DELETE FROM {t}")
            conn.execute("DELETE FROM sqlite_sequence")
        for i, (name, cat, unit, cost, rl, lt, sup, base) in enumerate(MEDICINES):
            cur = conn.execute(
                "INSERT INTO medicines(name,category,unit,unit_cost,reorder_level,lead_time_days,supplier)"
                " VALUES (?,?,?,?,?,?,?)", (name, cat, unit, cost, rl, lt, sup))
            mid = cur.lastrowid
            # usage: trend + weekly seasonality + monsoon bump for antibiotics/ORS + noise
            for d in range(days, 0, -1):
                day = today - timedelta(days=d)
                weekly = 1.0 + (0.15 if day.weekday() < 5 else -0.25)
                trend = 1 + 0.002 * (days - d)
                seasonal = 1 + (0.3 * math.sin((days - d) / 20) if cat in ("Antibiotic", "GI") else 0)
                q = max(0, round(rnd.gauss(base * weekly * trend * seasonal, base * 0.15)))
                conn.execute("INSERT INTO usage_log(medicine_id,date,quantity) VALUES (?,?,?)",
                             (mid, day.isoformat(), q))
            # batches — deliberately mixed scenarios: low stock, overstock, near-expiry, expired
            scenario = i % 4
            if scenario == 0:   # low stock
                batches = [(int(base * 3), 200)]
            elif scenario == 1:  # near-expiry surplus
                batches = [(int(base * 40), 25), (int(base * 20), 300)]
            elif scenario == 2:  # overstock
                batches = [(int(base * 180), 400)]
            else:               # healthy + one expired batch
                batches = [(int(base * 30), 240), (int(base * 2), -5)]
            for j, (qty, exp_in) in enumerate(batches):
                conn.execute(
                    "INSERT INTO batches(medicine_id,batch_no,quantity,expiry_date,received_date) VALUES (?,?,?,?,?)",
                    (mid, f"B{mid:03d}-{j+1}", max(qty, 1), (today + timedelta(days=exp_in)).isoformat(),
                     (today - timedelta(days=rnd.randint(10, 90))).isoformat()))


if __name__ == "__main__":
    seed()
    print("Seeded demo data into", __import__("app.db", fromlist=["DB_PATH"]).DB_PATH)
