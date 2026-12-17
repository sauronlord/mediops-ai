"""Demand forecasting.

Uses Holt's linear exponential smoothing (level + trend) with a day-of-week
seasonal adjustment. Pure Python so it runs anywhere with zero heavy deps.
Also reports a backtest MAPE so users can judge forecast quality.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import mean, pstdev


def fill_daily(history: list[tuple[str, int]], end: date | None = None) -> list[tuple[date, float]]:
    """Turn sparse (date, qty) rows into a continuous daily series (missing days = 0)."""
    if not history:
        return []
    agg: dict[date, float] = {}
    for d, q in history:
        dd = date.fromisoformat(d)
        agg[dd] = agg.get(dd, 0) + q
    start = min(agg)
    stop = end or max(agg)
    out, cur = [], start
    while cur <= stop:
        out.append((cur, agg.get(cur, 0.0)))
        cur += timedelta(days=1)
    return out


def _dow_factors(series: list[tuple[date, float]]) -> list[float]:
    overall = mean(q for _, q in series) or 1.0
    buckets: dict[int, list[float]] = {i: [] for i in range(7)}
    for d, q in series:
        buckets[d.weekday()].append(q)
    factors = []
    for i in range(7):
        f = (mean(buckets[i]) / overall) if buckets[i] and overall else 1.0
        factors.append(f if f > 0 else 1.0)
    return factors


def holt(values: list[float], alpha: float = 0.3, beta: float = 0.1) -> tuple[float, float]:
    level, trend = values[0], (values[1] - values[0]) if len(values) > 1 else 0.0
    for v in values[1:]:
        prev_level = level
        level = alpha * v + (1 - alpha) * (level + trend)
        trend = beta * (level - prev_level) + (1 - beta) * trend
    return level, trend


def _predict(series: list[tuple[date, float]], horizon: int) -> list[tuple[date, float]]:
    use_seasonal = len(series) >= 28
    factors = _dow_factors(series) if use_seasonal else [1.0] * 7
    deseason = [q / factors[d.weekday()] for d, q in series]
    level, trend = holt(deseason)
    # damp the trend so long horizons don't explode
    last = series[-1][0]
    out, damp, cum = [], 0.9, 0.0
    for h in range(1, horizon + 1):
        cum += damp ** h
        d = last + timedelta(days=h)
        val = max(0.0, (level + cum * trend) * factors[d.weekday()])
        out.append((d, val))
    return out


def forecast(history: list[tuple[str, int]], horizon: int = 30) -> dict:
    series = fill_daily(history)
    if len(series) < 7:
        avg = mean(q for _, q in series) if series else 0.0
        last = series[-1][0] if series else date.today()
        preds = [(last + timedelta(days=h), avg) for h in range(1, horizon + 1)]
        return _pack(preds, avg, 0.0, None, "naive-average")

    preds = _predict(series, horizon)

    # backtest on the last 14 days (or 20% of data)
    k = min(14, max(3, len(series) // 5))
    mape = None
    if len(series) - k >= 7:
        bt = _predict(series[:-k], k)
        actual = [q for _, q in series[-k:]]
        errs = [abs(a - p) / a for a, (_, p) in zip(actual, bt) if a > 0]
        mape = round(100 * mean(errs), 1) if errs else None

    recent = [q for _, q in series[-28:]]
    return _pack(preds, mean(recent), pstdev(recent) if len(recent) > 1 else 0.0, mape, "holt-dow")


def _pack(preds, avg_daily, std_daily, mape, method) -> dict:
    return {
        "method": method,
        "avg_daily_demand": round(avg_daily, 2),
        "std_daily_demand": round(std_daily, 2),
        "backtest_mape_pct": mape,
        "total_forecast": round(sum(p for _, p in preds), 1),
        "points": [{"date": d.isoformat(), "forecast": round(p, 2)} for d, p in preds],
    }
