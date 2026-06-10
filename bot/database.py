"""
SQLite база данных.

Схема:
  users (
      chat_id  INTEGER PRIMARY KEY,
      login    TEXT NOT NULL,
      password TEXT NOT NULL,   -- зашифровано Fernet
      active   INTEGER DEFAULT 1,
      last_uid INTEGER DEFAULT 0
  )
"""

import sqlite3
from pathlib import Path
from cryptography.fernet import Fernet
import config

DB_PATH = Path("bmstu_mail_bot.db")
_fernet = Fernet(config.FERNET_KEY.encode())


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                chat_id  INTEGER PRIMARY KEY,
                login    TEXT    NOT NULL,
                password TEXT    NOT NULL,
                active   INTEGER NOT NULL DEFAULT 1,
                last_uid INTEGER NOT NULL DEFAULT 0
            );
        """)


def save_user(chat_id: int, login: str, password: str) -> None:
    encrypted = _fernet.encrypt(password.encode()).decode()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO users (chat_id, login, password, active, last_uid)
            VALUES (?, ?, ?, 1, 0)
            ON CONFLICT(chat_id) DO UPDATE SET
                login    = excluded.login,
                password = excluded.password,
                active   = 1,
                last_uid = 0
            """,
            (chat_id, login, encrypted),
        )


def get_user(chat_id: int) -> sqlite3.Row | None:
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE chat_id = ?", (chat_id,)
        ).fetchone()


def get_password(chat_id: int) -> str | None:
    row = get_user(chat_id)
    if row is None:
        return None
    return _fernet.decrypt(row["password"].encode()).decode()


def delete_user(chat_id: int) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM users WHERE chat_id = ?", (chat_id,))


def set_active(chat_id: int, active: bool) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE users SET active = ? WHERE chat_id = ?",
            (1 if active else 0, chat_id),
        )


def get_active_users() -> list[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE active = 1"
        ).fetchall()


def get_last_uid(chat_id: int) -> int:
    row = get_user(chat_id)
    return row["last_uid"] if row else 0


def set_last_uid(chat_id: int, uid: int) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE users SET last_uid = ? WHERE chat_id = ?",
            (uid, chat_id),
        )