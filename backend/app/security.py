"""Password hashing (scrypt) and signed access tokens (JWT)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import sqlite3
import time

import jwt
from fastapi import Depends, Header, HTTPException, status

from .db import get_db

TOKEN_TTL_SECONDS = 8 * 60 * 60
# Set SHOPLOOP_SECRET in any real deployment. Without it a random key is made at
# startup, so tokens stop working when the server restarts.
_SECRET = os.environ.get("SHOPLOOP_SECRET") or secrets.token_urlsafe(48)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_b64, digest_b64 = stored.split("$")
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except ValueError:
        return False
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return hmac.compare_digest(digest, expected)


def create_token(user_id: int, role: str) -> str:
    now = int(time.time())
    return jwt.encode({"sub": str(user_id), "role": role, "iat": now, "exp": now + TOKEN_TTL_SECONDS}, _SECRET, algorithm="HS256")


def current_user(
    authorization: str | None = Header(default=None),
    db: sqlite3.Connection = Depends(get_db),
) -> sqlite3.Row:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue.", {"WWW-Authenticate": "Bearer"})
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized
    try:
        payload = jwt.decode(authorization[7:], _SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise unauthorized
    user = db.execute("SELECT id, email, name, role FROM users WHERE id = ?", (payload["sub"],)).fetchone()
    if user is None:
        raise unauthorized
    return user


def require_manager(user: sqlite3.Row = Depends(current_user)) -> sqlite3.Row:
    if user["role"] != "manager":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a manager can approve or reject quotes.")
    return user
