"""ShopLoop API."""
from __future__ import annotations

import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Body, Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import metrics, pricing, quotes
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


@app.exception_handler(quotes.ServiceError)
async def service_error(_: Request, e: quotes.ServiceError):
    return JSONResponse({"detail": e.message}, status_code=e.status)


# ---------- sign-in ----------

class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class DemoLoginIn(BaseModel):
    role: Literal["estimator", "manager"]


def _session(user: sqlite3.Row) -> dict:
    return {"token": create_token(user["id"], user["role"]),
            "user": {"id": user["id"], "email": user["email"], "name": user["name"], "role": user["role"]}}


@app.get("/api/health")
def health():
    return {"status": "ok", "demo": demo_mode()}


@app.post("/api/auth/login")
def login(body: LoginIn, db: sqlite3.Connection = Depends(get_db)):
    user = db.execute("SELECT * FROM users WHERE email = ?", (body.email.strip().lower(),)).fetchone()
    if user is None or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That email and password don't match.")
    return _session(user)


@app.post("/api/auth/demo")
def demo_login(body: DemoLoginIn, db: sqlite3.Connection = Depends(get_db)):
    """One-click sign-in for people trying the demo. Does not exist when demo mode is off."""
    if not demo_mode():
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    user = db.execute("SELECT * FROM users WHERE role = ? AND email LIKE '%@shoploop.test' ORDER BY id LIMIT 1", (body.role,)).fetchone()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return _session(user)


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
    return quotes.reference(db)


# ---------- pricing and approvals ----------
# The request bodies are checked in quotes.py, which the browser demo shares.

@app.post("/api/pricing/evaluate")
def evaluate(body: Any = Body(...), db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    return quotes.evaluate(db, body)


@app.post("/api/quotes", status_code=status.HTTP_201_CREATED)
def create_quote(body: Any = Body(...), db: sqlite3.Connection = Depends(get_db), user: sqlite3.Row = Depends(current_user)):
    return quotes.create(db, dict(user), body)


@app.get("/api/approvals")
def list_approvals(db: sqlite3.Connection = Depends(get_db), _: sqlite3.Row = Depends(current_user)):
    return quotes.approvals(db)


@app.post("/api/approvals/{quote_id}")
def decide(quote_id: int, body: Any = Body(...), db: sqlite3.Connection = Depends(get_db), manager: sqlite3.Row = Depends(require_manager)):
    return quotes.decide(db, dict(manager), quote_id, body)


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
