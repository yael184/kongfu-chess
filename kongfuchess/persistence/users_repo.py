# persistence/users_repo.py
"""The users table behind a narrow repository (encapsulation: callers get immutable `UserRecord`s,
never the connection, cursor or a raw row, and never write SQL themselves).

Responsible for *persistence only* — it stores and fetches credentials + rating, and makes no domain
decision (whether a password matches, how rating changes) — those live in passwords/AuthService/elo.
Uniqueness of usernames is enforced by the schema; a duplicate insert raises DuplicateUserError.
"""
import sqlite3
from dataclasses import dataclass

from kongfuchess.persistence import schema


class DuplicateUserError(Exception):
    """Raised when creating a user whose username already exists."""


@dataclass(frozen=True)
class UserRecord:
    """An immutable snapshot of a stored user (no password in the clear — only salt + hash)."""
    id: int
    username: str
    salt: str
    password_hash: str
    elo: int


class UsersRepo:
    def __init__(self, db_path, busy_timeout_ms=5000):
        # check_same_thread=False: the server touches the DB from its single asyncio loop; disabling
        # the guard keeps it simple without sharing across real threads.
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
        self._conn.execute(schema.CREATE_USERS)
        self._conn.commit()

    def create_user(self, username, salt, password_hash, elo) -> UserRecord:
        try:
            cursor = self._conn.execute(
                "INSERT INTO users (username, salt, password_hash, elo) VALUES (?, ?, ?, ?)",
                (username, salt, password_hash, elo))
            self._conn.commit()
        except sqlite3.IntegrityError as error:
            raise DuplicateUserError(username) from error
        return UserRecord(cursor.lastrowid, username, salt, password_hash, elo)

    def find_by_username(self, username):
        row = self._conn.execute(
            "SELECT id, username, salt, password_hash, elo FROM users WHERE username = ?",
            (username,)).fetchone()
        return _record(row) if row is not None else None

    def update_elo(self, user_id, elo):
        self._conn.execute("UPDATE users SET elo = ? WHERE id = ?", (elo, user_id))
        self._conn.commit()

    def close(self):
        self._conn.close()


def _record(row) -> UserRecord:
    return UserRecord(row["id"], row["username"], row["salt"], row["password_hash"], row["elo"])
