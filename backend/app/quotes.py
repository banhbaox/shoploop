"""Pricing a new estimate, saving it as a quote, and the approval queue.

These functions take a database connection and plain dicts, so the same code
runs behind the API (main.py) and inside the browser demo (browser.py).
"""
from __future__ import annotations

import sqlite3
from datetime import date

from . import pricing


class ServiceError(Exception):
    """A request that cannot be carried out. `status` is the HTTP status to report."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _number(d: dict, key: str, lo: float, hi: float, whole: bool = False) -> float:
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not lo <= v <= hi or (whole and v != int(v)):
        raise ServiceError(422, f"Check the numbers in the form: {key.replace('_', ' ')} is missing or out of range.")
    return int(v) if whole else float(v)


def clean_estimate(d: dict) -> dict:
    """Check an estimate's fields and return them in a known shape."""
    if not isinstance(d, dict):
        raise ServiceError(422, "Send the estimate as an object.")
    part_no = d.get("part_no")
    if not isinstance(part_no, str) or not 1 <= len(part_no.strip()) <= 40:
        raise ServiceError(422, "Enter a part number of 1 to 40 characters.")
    ops = d.get("ops")
    if not isinstance(ops, list) or not 1 <= len(ops) <= 30 or not all(isinstance(o, dict) for o in ops):
        raise ServiceError(422, "Enter hours for at least one operation.")
    return {
        "customer_id": _number(d, "customer_id", 1, 10**9, whole=True),
        "family_id": _number(d, "family_id", 1, 10**9, whole=True),
        "part_no": part_no.strip(),
        "qty": _number(d, "qty", 1, 1_000_000, whole=True),
        "material": _number(d, "material", 0, 10_000_000),
        "osp": _number(d, "osp", 0, 10_000_000),
        "ops": [{"work_center_id": _number(o, "work_center_id", 1, 10**9, whole=True),
                 "setup_hrs": _number(o, "setup_hrs", 0, 10_000),
                 "run_hrs": _number(o, "run_hrs", 0, 100_000)} for o in ops],
    }


def evaluate(db: sqlite3.Connection, d: dict) -> dict:
    """Cost an estimate and rank prices by expected value."""
    est = clean_estimate(d)
    for table, key in (("customers", est["customer_id"]), ("part_families", est["family_id"])):
        if db.execute(f"SELECT 1 FROM {table} WHERE id = ?", (key,)).fetchone() is None:
            raise ServiceError(422, "Pick a customer and a part family from the lists.")
    try:
        cost = pricing.cost_quote(db, est["customer_id"], est["family_id"], est["material"], est["osp"], est["ops"])
    except ValueError as e:
        raise ServiceError(422, str(e))
    if cost["std_cost"] <= 0:
        raise ServiceError(422, "Enter hours or material so the estimate has a cost.")
    return cost | pricing.price_options(db, est["customer_id"], cost["std_cost"], cost["true_cost"])


def create(db: sqlite3.Connection, user: dict, d: dict) -> dict:
    """Save an estimate as a quote and send it for a manager's approval."""
    evaluate(db, d)  # checks the estimate
    est = clean_estimate(d)
    price = _number(d, "price", 0.01, 100_000_000)
    lead_days = _number(d | {"lead_days": d.get("lead_days", 35)}, "lead_days", 1, 730, whole=True)
    note = d.get("note") or ""
    if not isinstance(note, str) or len(note) > 500:
        raise ServiceError(422, "Keep the note under 500 characters.")
    n = db.execute("SELECT COUNT(*) FROM quotes").fetchone()[0]
    cur = db.execute(
        """INSERT INTO quotes (number, customer_id, family_id, part_no, qty, quoted_price, est_material, est_osp, quote_date,
                               lead_days, estimator, outcome, approval, approval_note, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', 'requested', ?, ?)""",
        (f"Q-{10001 + n}", est["customer_id"], est["family_id"], est["part_no"], est["qty"], round(price, 2), est["material"], est["osp"],
         date.today().isoformat(), lead_days, user["name"], note.strip() or None, user["id"]),
    )
    for i, op in enumerate(est["ops"], start=1):
        db.execute("INSERT INTO quote_ops (quote_id, seq, work_center_id, est_setup_hrs, est_run_hrs) VALUES (?, ?, ?, ?, ?)",
                   (cur.lastrowid, i * 10, op["work_center_id"], op["setup_hrs"], op["run_hrs"]))
    db.commit()
    return {"id": cur.lastrowid}


def approvals(db: sqlite3.Connection) -> list[dict]:
    """Quotes sent for approval, waiting ones first."""
    rows = db.execute(
        """SELECT q.id, q.number, q.part_no, q.qty, q.quoted_price, q.quote_date, q.estimator, q.approval, q.approval_note,
                  c.name AS customer, c.id AS customer_id, f.name AS family, k.std_cost, u.name AS decided_by
           FROM quotes q
           JOIN customers c ON c.id = q.customer_id
           JOIN part_families f ON f.id = q.family_id
           JOIN v_quote_cost k ON k.quote_id = q.id
           LEFT JOIN users u ON u.id = q.decided_by
           WHERE q.created_by IS NOT NULL
           ORDER BY q.approval = 'requested' DESC, q.id DESC LIMIT 50""").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        model, _, _ = pricing.model_for(db, r["customer_id"])
        d["ratio"] = r["quoted_price"] / r["std_cost"] if r["std_cost"] else None
        d["p_win"] = pricing.win_probability(model, d["ratio"]) if d["ratio"] else None
        out.append(d)
    return out


def decide(db: sqlite3.Connection, user: dict, quote_id: int, d: dict) -> dict:
    """Approve or reject a waiting quote. Managers only."""
    if user["role"] != "manager":
        raise ServiceError(403, "Only a manager can approve or reject quotes.")
    decision = d.get("decision") if isinstance(d, dict) else None
    if decision not in ("approved", "rejected"):
        raise ServiceError(422, "The decision must be approved or rejected.")
    note = d.get("note") or ""
    if not isinstance(note, str) or len(note) > 500:
        raise ServiceError(422, "Keep the note under 500 characters.")
    cur = db.execute(
        "UPDATE quotes SET approval = ?, approval_note = COALESCE(NULLIF(?, ''), approval_note), decided_by = ? WHERE id = ? AND approval = 'requested'",
        (decision, note.strip(), user["id"], quote_id),
    )
    if cur.rowcount == 0:
        raise ServiceError(409, "That quote isn't waiting for approval.")
    db.commit()
    return {"id": quote_id, "approval": decision}


def reference(db: sqlite3.Connection) -> dict:
    """The lists the quote form needs."""
    from . import metrics

    factors = metrics.correction_factors(db)
    return {
        "customers": [dict(r) for r in db.execute("SELECT id, name FROM customers ORDER BY name")],
        "families": [dict(r) for r in db.execute("SELECT id, name FROM part_families ORDER BY name")],
        "work_centers": [dict(r) | {"factor": factors.get(r["id"], 1.0)} for r in db.execute(
            "SELECT id, code, name, labor_rate, flat_burden, true_burden FROM work_centers WHERE is_overhead = 0 ORDER BY id")],
    }
