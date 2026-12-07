from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterator, Literal
from uuid import uuid4

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_KEY_LENGTH = 64
DUMMY_SALT = b"vidyora-auth-dummy-salt"


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    full_name: str
    email: str
    role: str


class AccountAlreadyExistsError(Exception):
    pass


class AuthStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('student', 'teacher')),
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    expires_at INTEGER NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_expires_at_idx
                    ON sessions(expires_at);
                """
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def normalize_email(email: str) -> str:
        return email.strip().lower()

    @staticmethod
    def hash_password(password: str) -> str:
        salt = secrets.token_bytes(16)
        password_hash = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=SCRYPT_N,
            r=SCRYPT_R,
            p=SCRYPT_P,
            dklen=SCRYPT_KEY_LENGTH,
            maxmem=64 * 1024 * 1024,
        )
        return "$".join(
            (
                "scrypt",
                str(SCRYPT_N),
                str(SCRYPT_R),
                str(SCRYPT_P),
                base64.urlsafe_b64encode(salt).decode("ascii"),
                base64.urlsafe_b64encode(password_hash).decode("ascii"),
            )
        )

    @staticmethod
    def _verify_password(password: str, encoded_hash: str) -> bool:
        try:
            algorithm, n, r, p, salt_text, expected_text = encoded_hash.split("$")
            if algorithm != "scrypt":
                return False
            salt = base64.urlsafe_b64decode(salt_text.encode("ascii"))
            expected_hash = base64.urlsafe_b64decode(expected_text.encode("ascii"))
            actual_hash = hashlib.scrypt(
                password.encode("utf-8"),
                salt=salt,
                n=int(n),
                r=int(r),
                p=int(p),
                dklen=len(expected_hash),
                maxmem=64 * 1024 * 1024,
            )
        except (ValueError, TypeError, UnicodeError):
            return False
        return hmac.compare_digest(actual_hash, expected_hash)

    def register_account(
        self,
        *,
        full_name: str,
        email: str,
        password: str,
        role: Literal["student", "teacher"],
    ) -> AuthenticatedUser:
        return self._create_user(
            full_name=full_name,
            email=email,
            password=password,
            role=role,
        )

    def provision_teacher(
        self, *, full_name: str, email: str, password: str
    ) -> AuthenticatedUser:
        return self._create_user(
            full_name=full_name,
            email=email,
            password=password,
            role="teacher",
        )

    def _create_user(
        self,
        *,
        full_name: str,
        email: str,
        password: str,
        role: str,
    ) -> AuthenticatedUser:
        user = AuthenticatedUser(
            user_id=str(uuid4()),
            full_name=full_name.strip(),
            email=self.normalize_email(email),
            role=role,
        )
        password_hash = self.hash_password(password)
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO users (
                        user_id, full_name, email, password_hash, role, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user.user_id,
                        user.full_name,
                        user.email,
                        password_hash,
                        user.role,
                        int(time.time()),
                    ),
                )
        except sqlite3.IntegrityError as error:
            if "users.email" in str(error).lower() or "unique" in str(error).lower():
                raise AccountAlreadyExistsError from error
            raise
        return user

    def authenticate(self, *, email: str, password: str) -> AuthenticatedUser | None:
        normalized_email = self.normalize_email(email)
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT user_id, full_name, email, password_hash, role
                FROM users WHERE email = ?
                """,
                (normalized_email,),
            ).fetchone()

        encoded_hash = row["password_hash"] if row is not None else ""
        if row is None:
            dummy_hash = self._encode_dummy_hash()
            self._verify_password(password, dummy_hash)
            return None
        if not self._verify_password(password, encoded_hash):
            return None
        return AuthenticatedUser(
            user_id=row["user_id"],
            full_name=row["full_name"],
            email=row["email"],
            role=row["role"],
        )

    @staticmethod
    @lru_cache(maxsize=1)
    def _encode_dummy_hash() -> str:
        password_hash = hashlib.scrypt(
            b"not-a-real-password",
            salt=DUMMY_SALT,
            n=SCRYPT_N,
            r=SCRYPT_R,
            p=SCRYPT_P,
            dklen=SCRYPT_KEY_LENGTH,
            maxmem=64 * 1024 * 1024,
        )
        return "$".join(
            (
                "scrypt",
                str(SCRYPT_N),
                str(SCRYPT_R),
                str(SCRYPT_P),
                base64.urlsafe_b64encode(DUMMY_SALT).decode("ascii"),
                base64.urlsafe_b64encode(password_hash).decode("ascii"),
            )
        )

    def create_session(self, *, user_id: str, max_age: int) -> tuple[str, int]:
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        expires_at = now + max_age
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        with self._connect() as connection:
            connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
            connection.execute(
                """
                INSERT INTO sessions (token_hash, user_id, expires_at, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (token_hash, user_id, expires_at, now),
            )
        return token, expires_at

    def get_session_user(self, token: str) -> AuthenticatedUser | None:
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        now = int(time.time())
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT users.user_id, users.full_name, users.email, users.role,
                       sessions.expires_at
                FROM sessions
                JOIN users ON users.user_id = sessions.user_id
                WHERE sessions.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if row is not None and row["expires_at"] <= now:
                connection.execute(
                    "DELETE FROM sessions WHERE token_hash = ?", (token_hash,)
                )
                return None
        if row is None:
            return None
        return AuthenticatedUser(
            user_id=row["user_id"],
            full_name=row["full_name"],
            email=row["email"],
            role=row["role"],
        )

    def revoke_session(self, token: str) -> None:
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM sessions WHERE token_hash = ?", (token_hash,)
            )
