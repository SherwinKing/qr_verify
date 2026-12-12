#!/usr/bin/env bash
set -euo pipefail

DB="${QR_VERIFY_DB:-/var/lib/qr_verify/qr_verify.sqlite3}"
BACKUP_DIR="${QR_VERIFY_BACKUP_DIR:-/var/backups/qr_verify}"
RETENTION_DAYS="${QR_VERIFY_BACKUP_RETENTION_DAYS:-7}"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run as root: sudo $0" >&2
  exit 1
fi

if [[ ! -f "$DB" ]]; then
  echo "Database does not exist: $DB" >&2
  exit 1
fi

install -d -o root -g root -m 0700 "$BACKUP_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TMP_FILE="$BACKUP_DIR/.qr_verify-$STAMP.sqlite3"
BACKUP_FILE="$BACKUP_DIR/qr_verify-$STAMP.sqlite3.gz"

python3 - "$DB" "$TMP_FILE" <<'PY'
import sqlite3
import sys
from pathlib import Path

source = Path(sys.argv[1])
destination = Path(sys.argv[2])

source_connection = sqlite3.connect(source)
destination_connection = sqlite3.connect(destination)
try:
    source_connection.backup(destination_connection)
    row = destination_connection.execute("PRAGMA integrity_check").fetchone()
    if not row or row[0] != "ok":
        raise SystemExit(f"SQLite integrity check failed: {row[0] if row else 'no result'}")
finally:
    destination_connection.close()
    source_connection.close()
PY

gzip -9c "$TMP_FILE" > "$BACKUP_FILE"
rm -f "$TMP_FILE"
chmod 0600 "$BACKUP_FILE"
find "$BACKUP_DIR" -maxdepth 1 -type f -name "qr_verify-*.sqlite3.gz" -mtime "+$RETENTION_DAYS" -delete
echo "$BACKUP_FILE"
