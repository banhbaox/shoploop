"""Win-probability model and expected-value pricing.

The chance of winning is a logistic curve fitted to the shop's own quote history:
won or lost against the price ratio (quoted price / standard cost).
"""
from __future__ import annotations

import math
import sqlite3

from . import metrics

CENTER = 1.3  # ratios are centered here to keep the fit well conditioned
MIN_QUOTES_FOR_CUSTOMER_CURVE = 40


def fit_logistic(points: list[tuple[float, int]], iterations: int = 30) -> tuple[float, float]:
    """Fit P(win) = 1 / (1 + exp(-(a + b * (ratio - CENTER)))) by Newton's method."""
    a, b = 0.0, 0.0
    for _ in range(iterations):
        g0 = g1 = h00 = h01 = h11 = 0.0
        for ratio, won in points:
            x = ratio - CENTER
            p = 1 / (1 + math.exp(-(a + b * x)))
            g0 += won - p
            g1 += (won - p) * x
            w = p * (1 - p)
            h00 += w
            h01 += w * x
            h11 += w * x * x
        h00 += 1e-6  # small ridge so a tiny or one-sided sample cannot blow up
        h11 += 1e-6
        det = h00 * h11 - h01 * h01
        if abs(det) < 1e-12:
            break
        a += (h11 * g0 - h01 * g1) / det
        b += (h00 * g1 - h01 * g0) / det
    return a, b


def win_probability(model: tuple[float, float], ratio: float) -> float:
    a, b = model
    return 1 / (1 + math.exp(-(a + b * (ratio - CENTER))))


def history(conn: sqlite3.Connection, customer_id: int | None = None) -> list[tuple[float, int]]:
    sql = """SELECT q.quoted_price / c.std_cost AS ratio, q.outcome = 'won' AS won
             FROM quotes q JOIN v_quote_cost c ON c.quote_id = q.id
             WHERE q.outcome IN ('won', 'lost') AND c.std_cost > 0"""
    params: tuple = ()
    if customer_id is not None:
        sql += " AND q.customer_id = ?"
        params = (customer_id,)
    return [(r["ratio"], r["won"]) for r in conn.execute(sql, params)]


def model_for(conn: sqlite3.Connection, customer_id: int | None) -> tuple[tuple[float, float], str, int]:
    """Use the customer's own curve when there is enough history, else the whole shop's."""
    if customer_id is not None:
        pts = history(conn, customer_id)
        if len(pts) >= MIN_QUOTES_FOR_CUSTOMER_CURVE:
            return fit_logistic(pts), "customer", len(pts)
    pts = history(conn)
    return fit_logistic(pts), "shop", len(pts)


def hit_rate_curve(conn: sqlite3.Connection) -> dict:
    """Observed hit rate in price-ratio buckets, next to the fitted curve."""
    pts = history(conn)
    model = fit_logistic(pts)
    edges = [1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.7]
    buckets = []
    for lo, hi in zip(edges, edges[1:]):
        inside = [w for r, w in pts if lo <= r < hi]
        mid = (lo + hi) / 2
        buckets.append({
            "label": f"{lo:.1f}–{hi:.1f}", "mid": mid, "quotes": len(inside),
            "hit_rate": sum(inside) / len(inside) if inside else None,
            "fitted": win_probability(model, mid),
        })
    return {"buckets": buckets, "quotes": len(pts)}


def cost_quote(conn: sqlite3.Connection, customer_id: int, family_id: int, material: float, osp: float, ops: list[dict]) -> dict:
    """Cost a new estimate two ways: as quoted today, and corrected with what past jobs show."""
    wcs = {r["id"]: r for r in conn.execute("SELECT * FROM work_centers WHERE is_overhead = 0")}
    factors = metrics.correction_factors(conn)
    std_conv = true_conv = 0.0
    lines = []
    for op in ops:
        wc = wcs.get(op["work_center_id"])
        if wc is None:
            raise ValueError(f"Unknown work center {op['work_center_id']}")
        hours = op["setup_hrs"] + op["run_hrs"]
        factor = factors.get(wc["id"], 1.0)
        std = hours * (wc["labor_rate"] + wc["flat_burden"])
        true = hours * factor * (wc["labor_rate"] + wc["true_burden"])
        std_conv += std
        true_conv += true
        lines.append({"code": wc["code"], "name": wc["name"], "hours": hours, "factor": factor,
                      "corrected_hours": hours * factor, "std_cost": std, "true_cost": true})

    std_cost = material + osp + std_conv

    # What this customer's jobs usually add in unquoted overhead operations.
    r = conn.execute("SELECT AVG(overhead_ops) AS v FROM v_job_bridge WHERE customer_id = ?", (customer_id,)).fetchone()
    if r["v"] is None:
        r = conn.execute("SELECT AVG(overhead_ops) AS v FROM v_job_bridge").fetchone()
    overhead = r["v"] or 0.0

    # Scrap this part family usually costs, as a share of standard cost.
    r = conn.execute("SELECT SUM(scrap) / NULLIF(SUM(quoted_cost), 0) AS v FROM v_job_bridge WHERE family_id = ?", (family_id,)).fetchone()
    scrap = (r["v"] or 0.0) * std_cost

    true_cost = material + osp + true_conv + overhead + scrap
    return {"std_cost": std_cost, "true_cost": true_cost, "overhead_ops": overhead, "expected_scrap": scrap, "lines": lines}


def price_options(conn: sqlite3.Connection, customer_id: int | None, std_cost: float, true_cost: float) -> dict:
    """Expected value at a range of prices: P(win at price) x (price - true cost)."""
    model, basis, n = model_for(conn, customer_id)
    options = []
    for i in range(0, 14):
        ratio = 1.05 + 0.05 * i
        price = std_cost * ratio
        p = win_probability(model, ratio)
        options.append({"ratio": ratio, "price": price, "p_win": p, "profit_if_won": price - true_cost, "expected_value": p * (price - true_cost)})
    best = max(options, key=lambda o: o["expected_value"])
    for o in options:
        o["best"] = o is best
    return {"options": options, "best_price": best["price"], "basis": basis, "history": n}
