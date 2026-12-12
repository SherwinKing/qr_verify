from __future__ import annotations

import argparse
import csv
import hashlib
import sqlite3
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from .db import Database
from .db import CustomerKeyConfig
from .tokens import generate_key_pair, generate_token, token_hash, verify_token


def cmd_init_keys(args: argparse.Namespace) -> None:
    directory = Path(args.directory)
    directory.mkdir(parents=True, exist_ok=False)
    private_bytes, public_bytes = generate_key_pair()
    (directory / "private.key").write_bytes(private_bytes)
    (directory / "public.key").write_bytes(public_bytes)
    (directory / "private.key").chmod(0o600)
    print(directory / "private.key")
    print(directory / "public.key")


def cmd_generate(args: argparse.Namespace) -> None:
    private_bytes = Path(args.private_key).read_bytes()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    generated = 0
    qr_dir = Path(args.qr_dir) if args.qr_dir else None
    if qr_dir:
        qr_dir.mkdir(parents=True, exist_ok=True)
        import qrcode
        from qrcode.image.svg import SvgPathImage
    with output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["code_url", "token", "product_id", "batch_id"])
        for _ in range(args.quantity):
            token = generate_token(private_bytes, args.product_id, args.batch_id)
            url = f"{args.public_base_url.rstrip('/')}/v/{token}"
            writer.writerow([url, token, args.product_id, args.batch_id])
            if qr_dir:
                qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=4)
                qr.add_data(url)
                qr.make(fit=True)
                qr.make_image(image_factory=SvgPathImage).save(qr_dir / f"{token}.svg")
            generated += 1
    print(f"Generated {generated} codes in {output}")


def cmd_revoke(args: argparse.Namespace) -> None:
    if not args.token:
        raise SystemExit("--token is required")
    database = Database(args.db)
    database.connect()
    database.migrate()
    database.revoke(token_hash(args.token))
    database.close()
    print("Token revoked")


def _read_public_key(path: str) -> bytes:
    public_key = Path(path).read_bytes()
    try:
        Ed25519PublicKey.from_public_bytes(public_key)
    except Exception as exc:
        raise SystemExit(f"Invalid Ed25519 public key: {path}") from exc
    return public_key


def _connect_database(path: str) -> Database:
    database = Database(path)
    database.connect()
    database.migrate()
    return database


def cmd_key_add(args: argparse.Namespace) -> None:
    if not 1 <= args.key_id <= 255:
        raise SystemExit("--key-id must be between 1 and 255")
    public_key = _read_public_key(args.public_key)
    database = _connect_database(args.db)
    try:
        database.add_customer_key(
            CustomerKeyConfig(args.key_id, public_key, args.customer, True)
        )
    except sqlite3.IntegrityError as exc:
        raise SystemExit(f"Cannot add key (duplicate key_id or public key): {exc}") from exc
    finally:
        database.close()
    print(f"Added key_id={args.key_id} customer={args.customer}")


def cmd_key_list(args: argparse.Namespace) -> None:
    database = _connect_database(args.db)
    try:
        rows = database.list_customer_keys()
    finally:
        database.close()
    for row in rows:
        fingerprint = hashlib.sha256(row["public_key"]).hexdigest()[:16].upper()
        disabled = row["disabled_utc"] or "-"
        state = "enabled" if row["enabled"] else "disabled"
        print(
            f"{row['key_id']}\t{state}\t{row['customer']}\t"
            f"public_sha256={fingerprint}\tcreated={row['created_utc']}\t"
            f"disabled={disabled}"
        )


def cmd_key_disable(args: argparse.Namespace) -> None:
    if (args.key_id is None) == (args.public_key is None):
        raise SystemExit("Provide exactly one of --key-id or --public-key")
    database = _connect_database(args.db)
    try:
        public_key = _read_public_key(args.public_key) if args.public_key else None
        changed = database.set_customer_key_enabled(
            key_id=args.key_id, public_key=public_key
        )
    finally:
        database.close()
    if not changed:
        raise SystemExit("Customer key not found")
    print("Customer key disabled")


def cmd_key_enable(args: argparse.Namespace) -> None:
    database = _connect_database(args.db)
    try:
        changed = database.set_customer_key_enabled_true(args.key_id)
    finally:
        database.close()
    if not changed:
        raise SystemExit("Customer key not found")
    print("Customer key enabled")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qr_verify")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init-keys", help="generate an Ed25519 key pair")
    init.add_argument("--directory", required=True)
    init.set_defaults(func=cmd_init_keys)

    gen = commands.add_parser("generate", help="generate signed URLs for printing")
    gen.add_argument("--private-key", required=True)
    gen.add_argument("--public-base-url", default="https://a-lattafa.net")
    gen.add_argument("--product-id", required=True, type=int)
    gen.add_argument("--batch-id", required=True, type=int)
    gen.add_argument("--quantity", required=True, type=int)
    gen.add_argument("--output", required=True)
    gen.add_argument("--qr-dir", help="optional directory for SVG QR files; requires qrcode[csvg]")
    gen.set_defaults(func=cmd_generate)

    revoke = commands.add_parser("revoke", help="revoke one signed token")
    revoke.add_argument("--db", required=True)
    revoke.add_argument("--token", required=True)
    revoke.set_defaults(func=cmd_revoke)

    key_add = commands.add_parser("key-add", help="add a customer signing public key")
    key_add.add_argument("--db", required=True)
    key_add.add_argument("--key-id", required=True, type=int)
    key_add.add_argument("--customer", required=True)
    key_add.add_argument("--public-key", required=True)
    key_add.set_defaults(func=cmd_key_add)

    key_list = commands.add_parser("key-list", help="list customer signing public keys")
    key_list.add_argument("--db", required=True)
    key_list.set_defaults(func=cmd_key_list)

    key_disable = commands.add_parser("key-disable", help="disable all codes signed by a key")
    key_disable.add_argument("--db", required=True)
    key_disable.add_argument("--key-id", type=int)
    key_disable.add_argument("--public-key")
    key_disable.set_defaults(func=cmd_key_disable)

    key_enable = commands.add_parser("key-enable", help="re-enable a customer signing key")
    key_enable.add_argument("--db", required=True)
    key_enable.add_argument("--key-id", required=True, type=int)
    key_enable.set_defaults(func=cmd_key_enable)
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)
