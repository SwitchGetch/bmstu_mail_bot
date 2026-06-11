"""
SQLite база данных.

Схема:
  users (
      chat_id  INTEGER PRIMARY KEY,
      username TEXT,
      login    TEXT NOT NULL,
      password TEXT NOT NULL,   -- зашифровано Fernet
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
                username TEXT,
                login    TEXT NOT NULL,
                password TEXT NOT NULL,
                last_uid INTEGER NOT NULL DEFAULT 0
            );
        """)
        # Миграция: добавляем username если нет
        try:
            conn.execute("ALTER TABLE users ADD COLUMN username TEXT")
        except Exception:
            pass
        # Миграция: удаляем active если есть (пересоздаём таблицу без неё)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
        if "active" in cols:
            conn.executescript("""
                CREATE TABLE users_new (
                    chat_id  INTEGER PRIMARY KEY,
                    username TEXT,
                    login    TEXT NOT NULL,
                    password TEXT NOT NULL,
                    last_uid INTEGER NOT NULL DEFAULT 0
                );
                INSERT INTO users_new (chat_id, username, login, password, last_uid)
                    SELECT chat_id, username, login, password, last_uid FROM users WHERE active = 1;
                DROP TABLE users;
                ALTER TABLE users_new RENAME TO users;
            """)


def save_user(chat_id: int, login: str, password: str, username: str | None = None) -> None:
    encrypted = _fernet.encrypt(password.encode()).decode()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO users (chat_id, username, login, password, last_uid)
            VALUES (?, ?, ?, ?, 0)
            ON CONFLICT(chat_id) DO UPDATE SET
                username = excluded.username,
                login    = excluded.login,
                password = excluded.password,
                last_uid = 0
            """,
            (chat_id, username, login, encrypted),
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


def get_all_users() -> list[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute("SELECT * FROM users").fetchall()


def get_last_uid(chat_id: int) -> int:
    row = get_user(chat_id)
    return row["last_uid"] if row else 0


def set_last_uid(chat_id: int, uid: int) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE users SET last_uid = ? WHERE chat_id = ?",
            (uid, chat_id),
        )