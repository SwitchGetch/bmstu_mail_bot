"""
SQLite база данных.

Схема:
  users (
      chat_id   INTEGER PRIMARY KEY,
      username  TEXT,
      full_name TEXT,
      login     TEXT NOT NULL,
      password  TEXT NOT NULL,   -- зашифровано Fernet
      active    INTEGER NOT NULL DEFAULT 1,
      last_uid  INTEGER NOT NULL DEFAULT 0
  )
"""

import sqlite3
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken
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
                chat_id   INTEGER PRIMARY KEY,
                username  TEXT,
                full_name TEXT,
                login     TEXT    NOT NULL,
                password  TEXT    NOT NULL,
                active    INTEGER NOT NULL DEFAULT 1,
                last_uid  INTEGER NOT NULL DEFAULT 0
            );
        """)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
        for col, definition in [
            ("username",  "TEXT"),
            ("full_name", "TEXT"),
            ("active",    "INTEGER NOT NULL DEFAULT 1"),
        ]:
            if col not in cols:
                conn.execute(f"ALTER TABLE users ADD COLUMN {col} {definition}")
    _migrate_plaintext_passwords()


def _migrate_plaintext_passwords() -> None:
    """Шифрует пароли, которые хранятся как plaintext (при переходе на шифрование)."""
    with _connect() as conn:
        rows = conn.execute("SELECT chat_id, password FROM users").fetchall()
        for row in rows:
            try:
                _fernet.decrypt(row["password"].encode())
            except InvalidToken:
                encrypted = _fernet.encrypt(row["password"].encode()).decode()
                conn.execute(
                    "UPDATE users SET password = ? WHERE chat_id = ?",
                    (encrypted, row["chat_id"]),
                )


def save_user(
    chat_id: int,
    login: str,
    password: str,
    username: str | None = None,
    full_name: str | None = None,
) -> None:
    encrypted_password = _fernet.encrypt(password.encode()).decode()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO users (chat_id, username, full_name, login, password, active, last_uid)
            VALUES (?, ?, ?, ?, ?, 1, 0)
            ON CONFLICT(chat_id) DO UPDATE SET
                username  = excluded.username,
                full_name = excluded.full_name,
                login     = excluded.login,
                password  = excluded.password,
                active    = 1,
                last_uid  = 0
            """,
            (chat_id, username, full_name, login, encrypted_password),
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


def decrypt_password(encrypted: str) -> str:
    return _fernet.decrypt(encrypted.encode()).decode()


def set_active(chat_id: int, active: bool) -> None:
    with _connect() as conn:
        if active:
            conn.execute("UPDATE users SET active = 1 WHERE chat_id = ?", (chat_id,))
        else:
            conn.execute(
                "UPDATE users SET active = 0, last_uid = 0 WHERE chat_id = ?",
                (chat_id,),
            )


def get_all_users() -> list[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute("SELECT * FROM users").fetchall()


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