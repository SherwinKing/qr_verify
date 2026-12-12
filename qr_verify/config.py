from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from urllib.parse import urlparse

from .db import CustomerKeyConfig


@dataclass(frozen=True)
class AppConfig:
    db_path: str
    public_keys: tuple[CustomerKeyConfig, ...]
    print_base_url: str = "https://a-lattafa.net"
    verify_base_url: str = "https://verify-lattafa.net"
    products_path: str | None = None
    strong_repeat_threshold: int = 3

    @classmethod
    def from_env(cls) -> "AppConfig":
        import os

        public_keys_path = os.environ.get("QR_VERIFY_PUBLIC_KEYS")
        if public_keys_path:
            public_keys = _read_public_keys_file(Path(public_keys_path))
        else:
            public_key_path = Path(os.environ.get("QR_VERIFY_PUBLIC_KEY", "examples/public.key"))
            public_keys = (
                CustomerKeyConfig(
                    key_id=1,
                    public_key=public_key_path.read_bytes(),
                    customer="default",
                    enabled=True,
                ),
            )
        products_path = os.environ.get("QR_VERIFY_PRODUCTS")
        return cls(
            db_path=os.environ.get("QR_VERIFY_DB", "data/qr_verify.sqlite3"),
            public_keys=public_keys,
            print_base_url=os.environ.get("QR_VERIFY_PRINT_BASE_URL", "https://a-lattafa.net").rstrip("/"),
            verify_base_url=os.environ.get("QR_VERIFY_VERIFY_BASE_URL", "https://verify-lattafa.net").rstrip("/"),
            products_path=products_path,
            strong_repeat_threshold=int(os.environ.get("QR_VERIFY_STRONG_REPEAT_THRESHOLD", "3")),
        )

    @property
    def print_host(self) -> str:
        return urlparse(self.print_base_url).netloc.lower()

    @property
    def public_key(self) -> bytes:
        """Backward-compatible first configured key."""
        return self.public_keys[0].public_key

    def products(self) -> dict:
        if not self.products_path:
            return {}
        raw = json.loads(Path(self.products_path).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("products file must contain an object")
        return raw


def _read_public_keys_file(path: Path) -> tuple[CustomerKeyConfig, ...]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("public keys file must contain a JSON list")

    keys: list[CustomerKeyConfig] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("each public key entry must be an object")
        key_id = int(item["key_id"])
        customer = str(item["customer"])
        enabled = bool(item.get("enabled", True))
        key_path = Path(item["public_key"])
        if not key_path.is_absolute():
            key_path = path.parent / key_path
        public_key = key_path.read_bytes()
        if not 1 <= key_id <= 255:
            raise ValueError("key_id must be between 1 and 255")
        if not customer:
            raise ValueError("customer must not be empty")
        keys.append(CustomerKeyConfig(key_id, public_key, customer, enabled))

    if not keys:
        raise ValueError("at least one public key must be configured")
    if len({key.key_id for key in keys}) != len(keys):
        raise ValueError("key_id values must be unique")
    if len({bytes(key.public_key) for key in keys}) != len(keys):
        raise ValueError("public key values must be unique")
    return tuple(keys)
