from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import sqlite3
import threading
from typing import Iterable


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class ScanResult:
    scan_count: int
    first_seen_utc: str
    is_first_scan: bool


@dataclass(frozen=True)
class CustomerKeyConfig:
    key_id: int
    public_key: bytes
    customer: str
    enabled: bool = True


@dataclass(frozen=True)
class CustomerKey:
    key_id: int
    public_key: bytes
    customer: str
    enabled: bool


class Database:
    def __init__(self, path: str):
        self.path = path
        self._connection: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self._state_lock = threading.RLock()

    def connect(self) -> None:
        with self._state_lock:
            if self._connection is not None:
                return
            self._connection = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
            self._connection.row_factory = sqlite3.Row
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.execute("PRAGMA synchronous = NORMAL")
            self._connection.execute("PRAGMA busy_timeout = 10000")
            self._connection.execute("PRAGMA foreign_keys = ON")

    def close(self) -> None:
        with self._state_lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    def migrate(self) -> None:
        assert self._connection is not None
        with self._lock:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS customer_keys (
                  key_id INTEGER PRIMARY KEY,
                  public_key BLOB NOT NULL UNIQUE,
                  customer TEXT NOT NULL,
                  enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
                  created_utc TEXT NOT NULL,
                  disabled_utc TEXT
                );

                CREATE TABLE IF NOT EXISTS scan_counts (
                  token_hash BLOB PRIMARY KEY,
                  product_id INTEGER NOT NULL,
                  batch_id INTEGER NOT NULL,
                  scan_count INTEGER NOT NULL CHECK (scan_count >= 1),
                  first_seen_utc TEXT NOT NULL,
                  last_seen_utc TEXT NOT NULL,
                  key_id INTEGER
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS revocations (
                  token_hash BLOB PRIMARY KEY,
                  revoked_at_utc TEXT NOT NULL
                ) WITHOUT ROWID;
                """
            )
            self._connection.commit()

            columns = {
                row["name"] for row in self._connection.execute("PRAGMA table_info(scan_counts)")
            }
            if "key_id" not in columns:
                self._connection.execute("ALTER TABLE scan_counts ADD COLUMN key_id INTEGER")
                self._connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_scan_counts_key_id ON scan_counts(key_id)"
                )
                self._connection.commit()

    def sync_customer_keys(self, configured_keys: Iterable[CustomerKeyConfig]) -> None:
        assert self._connection is not None
        with self._lock:
            for configured in configured_keys:
                row = self._connection.execute(
                    "SELECT public_key FROM customer_keys WHERE key_id = ?",
                    (configured.key_id,),
                ).fetchone()
                if row is None:
                    self._connection.execute(
                        """
                        INSERT INTO customer_keys
                          (key_id, public_key, customer, enabled, created_utc)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            configured.key_id,
                            sqlite3.Binary(configured.public_key),
                            configured.customer,
                            int(configured.enabled),
                            utc_now(),
                        ),
                    )
                elif bytes(row["public_key"]) != configured.public_key:
                    raise ValueError(
                        f"public key for key_id {configured.key_id} cannot be changed"
                    )
                else:
                    self._connection.execute(
                        "UPDATE customer_keys SET customer = ? WHERE key_id = ?",
                        (configured.customer, configured.key_id),
                    )
            self._connection.commit()

    def enabled_customer_keys(self) -> list[CustomerKey]:
        assert self._connection is not None
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT key_id, public_key, customer
                FROM customer_keys
                WHERE enabled = 1
                ORDER BY key_id
                """
            ).fetchall()
            return [
                CustomerKey(
                    int(row["key_id"]),
                    bytes(row["public_key"]),
                    str(row["customer"]),
                    True,
                )
                for row in rows
            ]

    def list_customer_keys(self) -> list[dict]:
        assert self._connection is not None
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT key_id, customer, enabled, created_utc, disabled_utc, public_key
                FROM customer_keys
                ORDER BY key_id
                """
            ).fetchall()
            return [
                {
                    "key_id": int(row["key_id"]),
                    "customer": str(row["customer"]),
                    "enabled": bool(row["enabled"]),
                    "created_utc": str(row["created_utc"]),
                    "disabled_utc": row["disabled_utc"],
                    "public_key": bytes(row["public_key"]),
                }
                for row in rows
            ]

    def add_customer_key(self, configured: CustomerKeyConfig) -> None:
        assert self._connection is not None
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO customer_keys
                  (key_id, public_key, customer, enabled, created_utc)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    configured.key_id,
                    sqlite3.Binary(configured.public_key),
                    configured.customer,
                    int(configured.enabled),
                    utc_now(),
                ),
            )
            self._connection.commit()

    def set_customer_key_enabled(
        self, key_id: int | None = None, public_key: bytes | None = None
    ) -> bool:
        assert self._connection is not None
        if (key_id is None) == (public_key is None):
            raise ValueError("provide exactly one of key_id or public_key")
        with self._lock:
            row = None
            if key_id is not None:
                row = self._connection.execute(
                    "SELECT key_id FROM customer_keys WHERE key_id = ?", (key_id,)
                ).fetchone()
            elif public_key is not None:
                row = self._connection.execute(
                    "SELECT key_id FROM customer_keys WHERE public_key = ?",
                    (sqlite3.Binary(public_key),),
                ).fetchone()
            if row is None:
                return False
            actual_id = int(row["key_id"])
            self._connection.execute(
                "UPDATE customer_keys SET enabled = 0, disabled_utc = ? WHERE key_id = ?",
                (utc_now(), actual_id),
            )
            self._connection.commit()
            return True

    def set_customer_key_enabled_true(self, key_id: int) -> bool:
        assert self._connection is not None
        with self._lock:
            row = self._connection.execute(
                "SELECT 1 FROM customer_keys WHERE key_id = ?", (key_id,)
            ).fetchone()
            if row is None:
                return False
            self._connection.execute(
                """
                UPDATE customer_keys
                SET enabled = 1, disabled_utc = NULL
                WHERE key_id = ?
                """,
                (key_id,),
            )
            self._connection.commit()
            return True

    def is_revoked(self, hashed_token: bytes) -> bool:
        assert self._connection is not None
        with self._lock:
            row = self._connection.execute(
                "SELECT 1 FROM revocations WHERE token_hash = ?", (hashed_token,)
            ).fetchone()
            return row is not None

    def record_scan(
        self,
        hashed_token: bytes,
        product_id: int,
        batch_id: int,
        key_id: int | None = None,
    ) -> ScanResult:
        assert self._connection is not None
        with self._lock:
            now = utc_now()
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                row = self._connection.execute(
                    "SELECT scan_count, first_seen_utc FROM scan_counts WHERE token_hash = ?",
                    (hashed_token,),
                ).fetchone()
                if row is None:
                    self._connection.execute(
                        """
                        INSERT INTO scan_counts
                          (token_hash, product_id, batch_id, scan_count, first_seen_utc, last_seen_utc, key_id)
                        VALUES (?, ?, ?, 1, ?, ?, ?)
                        """,
                        (hashed_token, product_id, batch_id, now, now, key_id),
                    )
                    scan_count, first_seen = 1, now
                else:
                    scan_count = int(row["scan_count"]) + 1
                    first_seen = str(row["first_seen_utc"])
                    self._connection.execute(
                        """
                        UPDATE scan_counts
                        SET scan_count = ?, last_seen_utc = ?
                        WHERE token_hash = ?
                        """,
                        (scan_count, now, hashed_token),
                    )
                self._connection.execute(
                    "COMMIT"
                )
                return ScanResult(scan_count, first_seen, row is None)
            except Exception:
                self._connection.rollback()
                raise

    def revoke(self, hashed_token: bytes) -> None:
        assert self._connection is not None
        with self._lock:
            self._connection.execute(
                "INSERT OR IGNORE INTO revocations (token_hash, revoked_at_utc) VALUES (?, ?)",
                (hashed_token, utc_now()),
            )
            self._connection.commit()
