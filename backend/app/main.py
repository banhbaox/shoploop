"""ShopLoop API."""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from datetime import date
import os
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import metrics, pricing
from .db import ensure_database, get_db
from .security import create_token, current_user, require_manager, verify_password

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def demo_mode() -> bool:
    """Demo mode adds one-click sign-in as a demo user. Turn it off with SHOPLOOP_DEMO_MODE=0."""
    return os.environ.get("SHOPLOOP_DEMO_MODE", "1") == "1"


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_database()
    yield


app = FastAPI(title="ShopLoop", version="1.0.0", lifespan=lifespan)


# ---------- sign-in ----------

class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


@app.get("/api/health")
def health():
    return {"status": "ok", "demo": demo_mode()}


@app.post("/api/auth/login")
def login(body: LoginIn, db: sqlite3.Connection = Depends(get_db)):
    user = db.execute("SELECT * FROM users WHERE email = ?", (body.email.strip().lower(),)).fetchone()
    if user is None or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That email and password don't match.")
    return {"token": create_token(user["id"], user["role"]),
            "user": {"id": user["id"], "email": user["email"], "name": user["name"], "role": user["role"]}}


class DemoLoginIn(BaseModel):
    role: Literal["estimator", "manager"]


@app.post("/api/auth/demo")
def demo_login(body: DemoLoginIn, db: sqlite3.Connection = Depends(get_db)):
    """One-click sign-in for people trying the demo. Does not exist when demo mode is off."""
    if not demo_mode():
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    user = db.execute("SELECT * FROM users WHERE role = ? AND email LIKE '%@shoploop.test' ORDER BY id LIMIT 1", (body.role,)).fetchone()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return {"token": create_token(user["id"], user["role"]),
            "user": {"id": user["id"], "email": user["email"], "name": user["name"], "role": user["role"]}}


@app.get("/api/auth/me")
def me(user: sqlite3.Row = Depends(current_user)):
    return dict(user)


# ---------- analysis (any signed-in user) ----------

@app.get("/api/summary")
def get_summary(db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    return {"summary": metrics.summary(db), "bridge": metrics.bridge_total(db)}


@app.get("/api/estimate-accuracy")
def get_accuracy(db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    return metrics.estimate_accuracy(db)


@app.get("/api/customers")
def get_customers(db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    return metrics.customers(db)


@app.get("/api/families")
def get_families(db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    return metrics.families(db)


@app.get("/api/jobs")
def get_jobs(db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    return metrics.jobs(db)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: int, db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    job = metrics.job_bridge(db, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No job with that id is linked to a quote.")
    return job


@app.get("/api/hit-rate")
def get_hit_rate(db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    return pricing.hit_rate_curve(db)


@app.get("/api/data-checks")
def get_data_checks(db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    return metrics.data_checks(db)


@app.get("/api/reference")
def get_reference(db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    """Lists the quote form needs."""
    factors = metrics.correction_factors(db)
    return {
        "customers": [dict(r) for r in db.execute("SELECT id, name FROM customers ORDER BY name")],
        "families": [dict(r) for r in db.execute("SELECT id, name FROM part_families ORDER BY name")],
        "work_centers": [dict(r) | {"factor": factors.get(r["id"], 1.0)} for r in db.execute(
            "SELECT id, code, name, labor_rate, flat_burden, true_burden FROM work_centers WHERE is_overhead = 0 ORDER BY id")],
    }


# ---------- pricing and approvals ----------

class OpIn(BaseModel):
    work_center_id: int
    setup_hrs: float = Field(ge=0, le=10_000)
    run_hrs: float = Field(ge=0, le=100_000)


class EstimateIn(BaseModel):
    customer_id: int
    family_id: int
    part_no: str = Field(min_length=1, max_length=40)
    qty: int = Field(gt=0, le=1_000_000)
    material: float = Field(ge=0, le=10_000_000)
    osp: float = Field(ge=0, le=10_000_000)
    ops: list[OpIn] = Field(min_length=1, max_length=30)


class QuoteIn(EstimateIn):
    price: float = Field(gt=0, le=100_000_000)
    lead_days: int = Field(default=35, gt=0, le=730)
    note: str = Field(default="", max_length=500)


class DecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=500)


def _price(db: sqlite3.Connection, body: EstimateIn) -> dict:
    for table, key in (("customers", body.customer_id), ("part_families", body.family_id)):
        if db.execute(f"SELECT 1 FROM {table} WHERE id = ?", (key,)).fetchone() is None:
            raise HTTPException(422, "Pick a customer and a part family from the lists.")
    try:
        cost = pricing.cost_quote(db, body.customer_id, body.family_id, body.material, body.osp, [o.model_dump() for o in body.ops])
    except ValueError as e:
        raise HTTPException(422, str(e))
    if cost["std_cost"] <= 0:
        raise HTTPException(422, "Enter hours or material so the estimate has a cost.")
    return cost | pricing.price_options(db, body.customer_id, cost["std_cost"], cost["true_cost"])


@app.post("/api/pricing/evaluate")
def evaluate(body: EstimateIn, db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    return _price(db, body)


@app.post("/api/quotes", status_code=status.HTTP_201_CREATED)
def create_quote(body: QuoteIn, db: sqlite3.Connection = Depends(get_db), user: sqlite3.Row = Depends(current_user)):
    """Save an estimate and send it for a manager's approval."""
    _price(db, body)  # validates the inputs
    n = db.execute("SELECT COUNT(*) FROM quotes").fetchone()[0]
    cur = db.execute(
        """INSERT INTO quotes (number, customer_id, family_id, part_no, qty, quoted_price, est_material, est_osp, quote_date,
                               lead_days, estimator, outcome, approval, approval_note, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', 'requested', ?, ?)""",
        (f"Q-{10001 + n}", body.customer_id, body.family_id, body.part_no.strip(), body.qty, round(body.price, 2), body.material, body.osp,
         date.today().isoformat(), body.lead_days, user["name"], body.note.strip() or None, user["id"]),
    )
    for i, op in enumerate(body.ops, start=1):
        db.execute("INSERT INTO quote_ops (quote_id, seq, work_center_id, est_setup_hrs, est_run_hrs) VALUES (?, ?, ?, ?, ?)",
                   (cur.lastrowid, i * 10, op.work_center_id, op.setup_hrs, op.run_hrs))
    db.commit()
    return {"id": cur.lastrowid}


@app.get("/api/approvals")
def list_approvals(db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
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


@app.post("/api/approvals/{quote_id}")
def decide(quote_id: int, body: DecisionIn, db: sqlite3.Connection = Depends(get_db), manager: sqlite3.Row = Depends(require_manager)):
    cur = db.execute(
        "UPDATE quotes SET approval = ?, approval_note = COALESCE(NULLIF(?, ''), approval_note), decided_by = ? WHERE id = ? AND approval = 'requested'",
        (body.decision, body.note.strip(), manager["id"], quote_id),
    )
    if cur.rowcount == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "That quote isn't waiting for approval.")
    db.commit()
    return {"id": quote_id, "approval": body.decision}


# ---------- the built web app ----------

if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(status.HTTP_404_NOT_FOUND)
        file = (FRONTEND_DIST / path).resolve()
        if path and file.is_file() and FRONTEND_DIST.resolve() in file.parents:
            return FileResponse(file)
        return FileResponse(FRONTEND_DIST / "index.html")
