"""Runs ShopLoop's backend inside a web page, with no server.

The live demo loads Python into the browser (Pyodide) and calls `handle` in
place of sending requests over the network. It uses the same schema, the same
seed data and the same analysis code as the API in main.py.

There is no real sign-in here. Anyone can open a static site, so the demo
only offers the two demo users. The password, token and role checks that
matter live in the server version (main.py and security.py).
"""
from __future__ import annotations

import json
import sqlite3

from . import metrics, pricing, quotes
from .db import connect, create_schema
from .seed import seed

_db: sqlite3.Connection | None = None


def boot() -> None:
    """Create the in-memory database and fill it with the synthetic shop."""
    global _db
    _db = connect(":memory:")
    create_schema(_db)
    seed(_db, hasher=lambda _password: "no-password-in-the-browser-demo")
    _db.commit()


def _user(token: str | None) -> dict | None:
    if token not in ("demo:estimator", "demo:manager"):
        return None
    row = _db.execute("SELECT id, email, name, role FROM users WHERE role = ? ORDER BY id LIMIT 1", (token.split(":")[1],)).fetchone()
    return dict(row) if row else None


GETS = {
    "/summary": lambda db: {"summary": metrics.summary(db), "bridge": metrics.bridge_total(db)},
    "/estimate-accuracy": metrics.estimate_accuracy,
    "/customers": metrics.customers,
    "/families": metrics.families,
    "/jobs": metrics.jobs,
    "/hit-rate": pricing.hit_rate_curve,
    "/data-checks": metrics.data_checks,
    "/reference": quotes.reference,
    "/approvals": quotes.approvals,
}


def _route(method: str, path: str, body, token: str | None):
    if path == "/health":
        return 200, {"status": "ok", "demo": True, "static": True}
    if path == "/auth/demo" and method == "POST":
        role = body.get("role") if isinstance(body, dict) else None
        user = _user(f"demo:{role}")
        if user is None:
            raise quotes.ServiceError(422, "Choose estimator or manager.")
        return 200, {"token": f"demo:{role}", "user": user}
    if path == "/auth/login":
        raise quotes.ServiceError(401, "Password sign-in needs the server version. Use a demo button here.")

    user = _user(token)
    if user is None:
        raise quotes.ServiceError(401, "Sign in to continue.")
    if path == "/auth/me":
        return 200, user
    if method == "GET" and path in GETS:
        return 200, GETS[path](_db)
    if method == "GET" and path.startswith("/jobs/") and path[6:].isdigit():
        job = metrics.job_bridge(_db, int(path[6:]))
        if job is None:
            raise quotes.ServiceError(404, "No job with that id is linked to a quote.")
        return 200, job
    if method == "POST" and path == "/pricing/evaluate":
        return 200, quotes.evaluate(_db, body)
    if method == "POST" and path == "/quotes":
        return 201, quotes.create(_db, user, body)
    if method == "POST" and path.startswith("/approvals/") and path[11:].isdigit():
        return 200, quotes.decide(_db, user, int(path[11:]), body)
    raise quotes.ServiceError(404, "Not found.")


def handle(method: str, path: str, body_json: str | None, token: str | None) -> str:
    """Answer one request. Returns JSON text: {"status": 200, "data": ...}."""
    if _db is None:
        boot()
    try:
        status, data = _route(method, path, json.loads(body_json) if body_json else None, token)
    except quotes.ServiceError as e:
        status, data = e.status, {"detail": e.message}
    return json.dumps({"status": status, "data": data})
