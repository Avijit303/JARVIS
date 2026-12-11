"""Password hashing and JWT authentication for JARVIS."""
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from pwdlib import PasswordHash

DB_PATH = Path(__file__).resolve().parent / "jarvis.db"
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "")
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
PASSWORD_HASHER = PasswordHash.recommended()
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _connect():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_auth_db():
    with _connect() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
        """)
        con.commit()


def validate_auth_config():
    if len(JWT_SECRET_KEY) < 32 or JWT_SECRET_KEY.lower().startswith("replace-"):
        raise RuntimeError(
            "Set JWT_SECRET_KEY in the project .env file to a random secret "
            "of at least 32 characters. Generate one with: "
            "python -c \"import secrets; print(secrets.token_urlsafe(48))\""
        )


def create_user(email: str, password: str):
    normalized_email = email.strip().lower()
    if not EMAIL_RE.fullmatch(normalized_email):
        raise ValueError("Enter a valid email address.")
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters.")
    if len(password) > 128:
        raise ValueError("Password must not exceed 128 characters.")
    password_hash = PASSWORD_HASHER.hash(password)
    with _connect() as con:
        cursor = con.execute(
            "INSERT INTO users (email, password_hash) VALUES (?, ?)",
            (normalized_email, password_hash),
        )
        con.commit()
        return {"id": cursor.lastrowid, "email": normalized_email}


def authenticate_user(email: str, password: str):
    with _connect() as con:
        user = con.execute(
            "SELECT id, email, password_hash FROM users WHERE email = ? COLLATE NOCASE",
            (email.strip().lower(),),
        ).fetchone()
    if not user or not PASSWORD_HASHER.verify(password, user["password_hash"]):
        return None
    return {"id": user["id"], "email": user["email"]}


def get_user_by_id(user_id: int):
    with _connect() as con:
        user = con.execute(
            "SELECT id, email FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    return dict(user) if user else None


def create_access_token(user_id: int):
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": expires},
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )


def decode_access_token(token: str):
    payload = jwt.decode(
        token,
        JWT_SECRET_KEY,
        algorithms=[JWT_ALGORITHM],
        options={"require": ["sub", "exp", "iat"]},
    )
    subject = payload.get("sub", "")
    if not subject.isdigit():
        raise jwt.InvalidTokenError("Invalid token subject")
    return int(subject)
