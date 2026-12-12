from __future__ import annotations

import sys
import tempfile
import json
import sqlite3
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qr_verify.db import Database
from qr_verify.config import _read_public_keys_file
from qr_verify.db import CustomerKey, CustomerKeyConfig
from qr_verify.tokens import (
    generate_key_pair,
    generate_token,
    token_hash,
    verify_customer_token,
    verify_token,
)


class TokenAndDatabaseTests(unittest.TestCase):
    def test_signed_token_round_trip(self) -> None:
        private_key, public_key = generate_key_pair()
        token = generate_token(private_key, 42, 2026001)
        data = verify_token(public_key, token)
        self.assertIsNotNone(data)
        assert data is not None
        self.assertEqual(42, data.product_id)
        self.assertEqual(2026001, data.batch_id)
        self.assertEqual(32, len(token_hash(token)))
        self.assertIsNone(verify_token(public_key, token[:-1] + ("A" if token[-1] != "A" else "B")))

    def test_multiple_customer_keys_and_disable(self) -> None:
        first_private, first_public = generate_key_pair()
        second_private, second_public = generate_key_pair()
        first = CustomerKey(1, first_public, "one", True)
        second = CustomerKey(2, second_public, "two", True)
        first_token = generate_token(first_private, 10, 101)
        second_token = generate_token(second_private, 20, 102)

        matched_first = verify_customer_token(first_token, [first, second])
        matched_second = verify_customer_token(second_token, [first, second])
        assert matched_first is not None and matched_second is not None
        self.assertEqual(1, matched_first.key_id)
        self.assertEqual(2, matched_second.key_id)

        disabled_second = CustomerKey(2, second_public, "two", False)
        self.assertIsNone(verify_customer_token(second_token, [first, disabled_second]))
        self.assertIsNotNone(verify_customer_token(first_token, [first, disabled_second]))

    def test_scan_count_is_atomic_across_two_objects(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database_one = Database(str(Path(directory) / "counts.sqlite3"))
            database_two = Database(database_one.path)
            try:
                for database in (database_one, database_two):
                    database.connect()
                    database.migrate()
                digest = token_hash("example-token")
                first = database_one.record_scan(digest, 42, 1)
                second = database_two.record_scan(digest, 42, 1)
                self.assertTrue(first.is_first_scan)
                self.assertFalse(second.is_first_scan)
                self.assertEqual(2, second.scan_count)
            finally:
                database_one.close()
                database_two.close()

    def test_customer_key_state_survives_sync(self) -> None:
        private_key, public_key = generate_key_pair()
        configured = CustomerKeyConfig(7, public_key, "customer", True)
        database_path = Path(tempfile.mkdtemp()) / "keys.sqlite3"
        database = Database(str(database_path))
        database.connect()
        database.migrate()
        database.sync_customer_keys([configured])
        self.assertTrue(database.set_customer_key_enabled(key_id=7))
        self.assertEqual([], database.enabled_customer_keys())
        database.sync_customer_keys([configured])
        self.assertEqual([], database.enabled_customer_keys())
        self.assertTrue(database.set_customer_key_enabled_true(7))
        self.assertEqual([7], [key.key_id for key in database.enabled_customer_keys()])
        database.close()

    def test_existing_database_migrates_to_customer_keys(self) -> None:
        database_path = Path(tempfile.mkdtemp()) / "legacy.sqlite3"
        connection = sqlite3.connect(database_path)
        connection.executescript(
            """
            CREATE TABLE scan_counts (
              token_hash BLOB PRIMARY KEY,
              product_id INTEGER NOT NULL,
              batch_id INTEGER NOT NULL,
              scan_count INTEGER NOT NULL CHECK (scan_count >= 1),
              first_seen_utc TEXT NOT NULL,
              last_seen_utc TEXT NOT NULL
            ) WITHOUT ROWID;
            CREATE TABLE revocations (
              token_hash BLOB PRIMARY KEY,
              revoked_at_utc TEXT NOT NULL
            ) WITHOUT ROWID;
            """
        )
        connection.commit()
        connection.close()

        database = Database(str(database_path))
        database.connect()
        database.migrate()
        _, public_key = generate_key_pair()
        database.sync_customer_keys([CustomerKeyConfig(1, public_key, "legacy", True)])
        result = database.record_scan(token_hash("legacy-token"), 1, 2, 1)
        self.assertTrue(result.is_first_scan)
        self.assertEqual([1], [key.key_id for key in database.enabled_customer_keys()])
        database.close()

    def test_public_key_manifest(self) -> None:
        _, public_one = generate_key_pair()
        _, public_two = generate_key_pair()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            one = root / "one.pub"
            two = root / "two.pub"
            one.write_bytes(public_one)
            two.write_bytes(public_two)
            manifest = root / "keys.json"
            manifest.write_text(
                json.dumps(
                    [
                        {"key_id": 1, "customer": "one", "public_key": "one.pub"},
                        {"key_id": 2, "customer": "two", "public_key": "two.pub"},
                    ]
                ),
                encoding="utf-8",
            )
            keys = _read_public_keys_file(manifest)
            self.assertEqual([1, 2], [key.key_id for key in keys])
            self.assertEqual([public_one, public_two], [key.public_key for key in keys])
