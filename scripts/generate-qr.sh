#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

QUANTITY="${1:-10}"
BATCH_ID="${2:-$(date +%Y%m%d)}"
PRODUCT_ID="${3:-42}"
PRIVATE_KEY="${QR_PRIVATE_KEY:-keys/current-test/private.key}"
PUBLIC_BASE_URL="${QR_PUBLIC_BASE_URL:-https://a-lattafa.net}"
OUTPUT_DIR="${QR_OUTPUT_DIR:-out}"

if ! [[ "$QUANTITY" =~ ^[1-9][0-9]*$ ]]; then
  echo "Usage: $0 [quantity] [batch-id] [product-id]" >&2
  echo "quantity must be a positive integer" >&2
  exit 1
fi

if ! [[ "$BATCH_ID" =~ ^[0-9]+$ ]] || (( BATCH_ID > 4294967295 )); then
  echo "batch-id must be an integer from 0 to 4294967295" >&2
  exit 1
fi

if ! [[ "$PRODUCT_ID" =~ ^[0-9]+$ ]] || (( PRODUCT_ID > 65535 )); then
  echo "product-id must be an integer from 0 to 65535" >&2
  exit 1
fi

if [[ ! -f "$PRIVATE_KEY" ]]; then
  echo "Private key not found: $PRIVATE_KEY" >&2
  exit 1
fi

if ! python3 -c 'import qrcode' >/dev/null 2>&1; then
  echo "Missing QR dependency. Run: python3 -m pip install -r requirements.txt" >&2
  exit 1
fi

STAMP="$(date +%Y%m%d-%H%M%S)"
BATCH_DIR="$OUTPUT_DIR/batch-$BATCH_ID-$STAMP"
CSV_PATH="$BATCH_DIR/codes.csv"
SVG_DIR="$BATCH_DIR/svg"
mkdir -p "$BATCH_DIR" "$SVG_DIR"

python3 -m qr_verify generate \
  --private-key "$PRIVATE_KEY" \
  --public-base-url "$PUBLIC_BASE_URL" \
  --product-id "$PRODUCT_ID" \
  --batch-id "$BATCH_ID" \
  --quantity "$QUANTITY" \
  --output "$CSV_PATH" \
  --qr-dir "$SVG_DIR"

GENERATED="$(tail -n +2 "$CSV_PATH" | wc -l | tr -d ' ')"
DUPLICATES="$(tail -n +2 "$CSV_PATH" | cut -d, -f2 | sort | uniq -d | wc -l | tr -d ' ')"

if (( GENERATED != QUANTITY || DUPLICATES != 0 )); then
  echo "Generation validation failed: generated=$GENERATED duplicates=$DUPLICATES" >&2
  exit 1
fi

echo "Generated: $QUANTITY QR codes"
echo "Batch:     $BATCH_ID"
echo "Product:   $PRODUCT_ID"
echo "CSV:       $CSV_PATH"
echo "SVG dir:   $SVG_DIR"
