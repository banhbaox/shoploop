"""The analysis queries. Each function takes a connection and returns plain dicts."""
from __future__ import annotations

import sqlite3

# Actual margin = quoted margin minus every variance in the bridge.
VARIANCE_SQL = "labor_var + burden_trueup + overhead_ops + material_var + osp_var + scrap"
ACTUAL_MARGIN_SQL = f"(price - quoted_cost - ({VARIANCE_SQL}))"
BRIDGE_STEPS = [
    ("labor_var", "Labor hours over or under estimate"),
    ("burden_trueup", "True burden vs flat rate"),
    ("overhead_ops", "Overhead operations"),
    ("material_var", "Material cost change"),
    ("osp_var", "Outside processing change"),
    ("scrap", "Scrap and remakes"),
]


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params)]


def _ratio(num: float | None, den: float | None) -> float | None:
    return None if not den or num is None else num / den


def summary(conn: sqlite3.Connection) -> dict:
    q = conn.execute(
        """SELECT COUNT(*) AS quotes,
                  SUM(outcome = 'won') AS won,
                  SUM(outcome = 'lost') AS lost,
                  SUM(outcome = 'no_bid') AS no_bid,
                  MIN(quote_date) AS first_date, MAX(quote_date) AS last_date
           FROM quotes WHERE approval = 'approved' AND outcome != 'open'"""
    ).fetchone()
    m = conn.execute(
        f"""SELECT COUNT(*) AS jobs, SUM(price) AS revenue,
                   SUM(price - quoted_cost) AS quoted_margin,
                   SUM({ACTUAL_MARGIN_SQL}) AS actual_margin,
                   AVG(ship_date <= promised_date) AS on_time
            FROM v_job_bridge"""
    ).fetchone()
    h = conn.execute(
        """SELECT SUM(o.act_setup_hrs + o.act_run_hrs) AS act, SUM(o.est_setup_hrs + o.est_run_hrs) AS est
           FROM job_ops o JOIN work_centers w ON w.id = o.work_center_id
           WHERE w.is_overhead = 0 AND o.act_setup_hrs + o.act_run_hrs > 0"""
    ).fetchone()
    return {
        "quotes": q["quotes"], "won": q["won"], "lost": q["lost"], "no_bid": q["no_bid"],
        "first_date": q["first_date"], "last_date": q["last_date"],
        "hit_rate": _ratio(q["won"], q["won"] + q["lost"]),
        "jobs": m["jobs"], "revenue": m["revenue"],
        "quoted_margin": m["quoted_margin"], "actual_margin": m["actual_margin"],
        "quoted_margin_pct": _ratio(m["quoted_margin"], m["revenue"]),
        "actual_margin_pct": _ratio(m["actual_margin"], m["revenue"]),
        "on_time": m["on_time"],
        "hours_ratio": _ratio(h["act"], h["est"]),
    }


def estimate_accuracy(conn: sqlite3.Connection) -> dict:
    """Actual hours divided by estimated hours. Operations nobody clocked are left out."""
    by_wc = _rows(conn,
        """SELECT w.code, w.name, COUNT(*) AS ops,
                  SUM(o.est_setup_hrs + o.est_run_hrs) AS est_hours,
                  SUM(o.act_setup_hrs + o.act_run_hrs) AS act_hours,
                  SUM(o.act_setup_hrs) / NULLIF(SUM(o.est_setup_hrs), 0) AS setup_ratio,
                  SUM(o.act_run_hrs) / NULLIF(SUM(o.est_run_hrs), 0) AS run_ratio,
                  SUM(o.act_setup_hrs + o.act_run_hrs) / NULLIF(SUM(o.est_setup_hrs + o.est_run_hrs), 0) AS ratio,
                  SUM(((o.act_setup_hrs + o.act_run_hrs) - (o.est_setup_hrs + o.est_run_hrs)) * (w.labor_rate + w.flat_burden)) AS cost_impact
           FROM job_ops o JOIN work_centers w ON w.id = o.work_center_id
           WHERE w.is_overhead = 0 AND o.act_setup_hrs + o.act_run_hrs > 0
           GROUP BY w.id ORDER BY ratio DESC""")
    by_family = _rows(conn,
        """SELECT f.name, COUNT(DISTINCT j.id) AS jobs,
                  SUM(o.est_setup_hrs + o.est_run_hrs) AS est_hours,
                  SUM(o.act_setup_hrs + o.act_run_hrs) AS act_hours,
                  SUM(o.act_setup_hrs + o.act_run_hrs) / NULLIF(SUM(o.est_setup_hrs + o.est_run_hrs), 0) AS ratio
           FROM job_ops o
           JOIN work_centers w ON w.id = o.work_center_id
           JOIN jobs j ON j.id = o.job_id
           JOIN quotes q ON q.id = j.quote_id
           JOIN part_families f ON f.id = q.family_id
           WHERE w.is_overhead = 0 AND o.act_setup_hrs + o.act_run_hrs > 0
           GROUP BY f.id ORDER BY ratio DESC""")
    return {"by_work_center": by_wc, "by_family": by_family}


def correction_factors(conn: sqlite3.Connection) -> dict[int, float]:
    """Work center id -> actual / estimated hours, for correcting a new estimate."""
    rows = conn.execute(
        """SELECT o.work_center_id AS id,
                  SUM(o.act_setup_hrs + o.act_run_hrs) / NULLIF(SUM(o.est_setup_hrs + o.est_run_hrs), 0) AS ratio
           FROM job_ops o JOIN work_centers w ON w.id = o.work_center_id
           WHERE w.is_overhead = 0 AND o.act_setup_hrs + o.act_run_hrs > 0
           GROUP BY o.work_center_id""")
    return {r["id"]: r["ratio"] or 1.0 for r in rows}


def customers(conn: sqlite3.Connection) -> list[dict]:
    """Profit by customer, best first, with the running share of total profit (the whale curve)."""
    rows = _rows(conn,
        f"""SELECT c.id, c.name, c.source_inspection, COUNT(*) AS jobs,
                   SUM(b.price) AS revenue,
                   SUM(b.price - b.quoted_cost) AS quoted_margin,
                   SUM({ACTUAL_MARGIN_SQL}) AS actual_margin,
                   SUM(b.overhead_ops) AS cost_to_serve,
                   SUM(b.overhead_hours) AS overhead_hours,
                   AVG(b.qty) AS avg_lot,
                   AVG(b.ship_date <= b.promised_date) AS on_time
            FROM v_job_bridge b JOIN customers c ON c.id = b.customer_id
            GROUP BY c.id ORDER BY actual_margin DESC""")
    hits = {r["customer_id"]: r for r in conn.execute(
        """SELECT customer_id, SUM(outcome = 'won') AS won, SUM(outcome = 'lost') AS lost
           FROM quotes WHERE approval = 'approved' GROUP BY customer_id""")}
    total = sum(r["actual_margin"] for r in rows) or 1.0
    running = 0.0
    for r in rows:
        running += r["actual_margin"]
        r["cumulative_share"] = running / total
        r["quoted_margin_pct"] = _ratio(r["quoted_margin"], r["revenue"])
        r["actual_margin_pct"] = _ratio(r["actual_margin"], r["revenue"])
        h = hits.get(r["id"])
        r["hit_rate"] = _ratio(h["won"], h["won"] + h["lost"]) if h else None
    return rows


def families(conn: sqlite3.Connection) -> list[dict]:
    """Margin by part family, and contribution earned per hour on the bottleneck machine."""
    rows = _rows(conn,
        f"""SELECT f.id, f.name, COUNT(*) AS jobs, SUM(b.price) AS revenue,
                   SUM(b.price - b.quoted_cost) AS quoted_margin,
                   SUM({ACTUAL_MARGIN_SQL}) AS actual_margin,
                   SUM(b.price - b.actual_material - b.actual_osp) AS contribution,
                   SUM(b.bottleneck_hours) AS bottleneck_hours,
                   SUM(b.scrap) AS scrap
            FROM v_job_bridge b JOIN part_families f ON f.id = b.family_id
            GROUP BY f.id ORDER BY actual_margin DESC""")
    for r in rows:
        r["quoted_margin_pct"] = _ratio(r["quoted_margin"], r["revenue"])
        r["actual_margin_pct"] = _ratio(r["actual_margin"], r["revenue"])
        r["per_bottleneck_hour"] = _ratio(r["contribution"], r["bottleneck_hours"]) if r["bottleneck_hours"] > 1 else None
    return rows


def bridge_total(conn: sqlite3.Connection) -> dict:
    """The whole shop's margin bridge: quoted margin down to actual margin."""
    cols = ", ".join(f"SUM({k}) AS {k}" for k, _ in BRIDGE_STEPS)
    r = conn.execute(f"SELECT SUM(price) AS revenue, SUM(price - quoted_cost) AS quoted_margin, {cols} FROM v_job_bridge").fetchone()
    return _bridge(dict(r))


def _bridge(r: dict) -> dict:
    steps = [{"key": k, "label": label, "amount": -(r[k] or 0.0)} for k, label in BRIDGE_STEPS]
    quoted = r["quoted_margin"] or 0.0
    return {"revenue": r.get("revenue"), "quoted_margin": quoted, "steps": steps, "actual_margin": quoted + sum(s["amount"] for s in steps)}


def jobs(conn: sqlite3.Connection, limit: int = 60) -> list[dict]:
    """Jobs with the largest gap between quoted and actual margin."""
    return _rows(conn,
        f"""SELECT b.job_id, b.number, c.name AS customer, f.name AS family, b.part_no, b.qty, b.price,
                   b.price - b.quoted_cost AS quoted_margin,
                   {ACTUAL_MARGIN_SQL} AS actual_margin,
                   ({VARIANCE_SQL}) AS erosion
            FROM v_job_bridge b
            JOIN customers c ON c.id = b.customer_id
            JOIN part_families f ON f.id = b.family_id
            ORDER BY erosion DESC LIMIT ?""", (limit,))


def job_bridge(conn: sqlite3.Connection, job_id: int) -> dict | None:
    r = conn.execute(
        """SELECT b.*, b.price AS revenue, b.price - b.quoted_cost AS quoted_margin, c.name AS customer, f.name AS family
           FROM v_job_bridge b JOIN customers c ON c.id = b.customer_id JOIN part_families f ON f.id = b.family_id
           WHERE b.job_id = ?""", (job_id,)).fetchone()
    if r is None:
        return None
    r = dict(r)
    out = _bridge(r)
    out.update(job_id=job_id, number=r["number"], customer=r["customer"], family=r["family"], part_no=r["part_no"], qty=r["qty"])
    out["ops"] = _rows(conn,
        """SELECT o.seq, w.code, w.name, w.is_overhead,
                  o.est_setup_hrs + o.est_run_hrs AS est_hours, o.act_setup_hrs + o.act_run_hrs AS act_hours
           FROM job_ops o JOIN work_centers w ON w.id = o.work_center_id WHERE o.job_id = ? ORDER BY o.seq""", (job_id,))
    return out


def data_checks(conn: sqlite3.Connection) -> list[dict]:
    """Checks on whether the records can be trusted. Each returns how many rows fail."""
    def one(sql: str) -> tuple[int, int]:
        r = conn.execute(sql).fetchone()
        return (r[0] or 0, r[1] or 0)

    specs = [
        ("Every job links back to its quote",
         "Without the link there is no estimate to compare the job against, so it is left out of every margin number.",
         "SELECT SUM(quote_id IS NULL), COUNT(*) FROM jobs"),
        ("Every operation has clocked hours",
         "An operation with an estimate and no clocked time looks like a saving. It is left out of estimate accuracy.",
         """SELECT SUM(o.act_setup_hrs + o.act_run_hrs = 0), COUNT(*) FROM job_ops o
            JOIN work_centers w ON w.id = o.work_center_id WHERE w.is_overhead = 0"""),
        ("Setup is clocked separately from run time",
         "When setup is lumped into run time, setup cost by lot size cannot be measured.",
         """SELECT SUM(o.act_setup_hrs = 0 AND o.act_run_hrs > 0 AND o.est_setup_hrs > 0), COUNT(*) FROM job_ops o
            JOIN work_centers w ON w.id = o.work_center_id WHERE w.is_overhead = 0"""),
        ("Lost quotes record a reason",
         "The reason separates price losses from lead-time losses, which need different fixes.",
         "SELECT SUM(lost_reason IS NULL), COUNT(*) FROM quotes WHERE outcome = 'lost'"),
        ("Every job has a stock-pull record",
         "Overhead operations are how cost to serve is measured per customer.",
         """SELECT SUM(n = 0), COUNT(*) FROM (
              SELECT j.id, SUM(w.code = 'STOCK') AS n FROM jobs j
              JOIN job_ops o ON o.job_id = j.id JOIN work_centers w ON w.id = o.work_center_id GROUP BY j.id)"""),
    ]
    out = []
    for title, why, sql in specs:
        failing, total = one(sql)
        share = failing / total if total else 0.0
        out.append({"title": title, "why": why, "failing": failing, "total": total, "share": share,
                    "status": "pass" if failing == 0 else ("warn" if share < 0.1 else "fail")})
    return out
