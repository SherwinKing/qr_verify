# QR Verify

Small, low-storage product verification service. Codes are Ed25519-signed URLs and are not stored until the
first successful consumer scan.

## Windows 本地生成印刷文件

用新版 Edge 或 Chrome 打开 [windows-generator.html](windows-generator.html)，无需安装 Python，可以离线使用。

1. 点击“打开客户密钥总目录”，每次选择同一专用文件夹。列表从磁盘读取。新增客户时输入名称并点击“为新客户生成密钥对”。已有同名目录会阻止再次生成。
2. 每个客户对应 `总目录/客户名称/private.key` 和 `public.key`。将客户名称和对应公钥交给验码服务管理员，私钥只留在签发电脑。沿用旧版密钥时，把原有两份文件一起放到所属客户的子目录，再打开总目录。
3. 在列表中点选客户，核对印刷网址、产品 ID 和批次号。选择“印刷 CSV”可一次生成 1 至 10,000 条网址，印厂按 `Verification URL` 列制码。选择“二维码图片 SVG”可一次生成 1 至 10 张，每张均可预览和下载。再次点击生成会签发新码。

网页沿用当前 `/v/<token>` 及 v1 签名格式，客户通过签发公钥区分。客户停用状态由验码服务器管理。

## Local test

```bash
python3 -m unittest discover -s tests
python3 -m qr_verify generate \
  --private-key examples/private.key \
  --product-id 42 --batch-id 1 --quantity 3 \
  --public-base-url https://a-lattafa.net \
  --output /tmp/sample.csv
QR_VERIFY_DB=/tmp/qr-test.sqlite3 \
QR_VERIFY_PRODUCTS=examples/products.json \
python3 -m http.server --directory . 8000
```

Open one `/v/{token}` URL from the generated CSV in a browser. Repeat to see the counter increase.

For QR SVG export on a workstation, install:

```bash
python3 -m pip install "cryptography>=44" qrcode==8.2
```

On a Mac, run the generator from the directory that contains the `qr_verify` package:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install "cryptography>=44" qrcode==8.2

python3 -m qr_verify generate \
  --private-key /path/to/private.key \
  --product-id 42 \
  --batch-id 2026001 \
  --quantity 10 \
  --public-base-url http://121.43.32.57 \
  --output test-codes.csv \
  --qr-dir test-qr-svg
```

Only the private key is needed for signing. The server only needs the matching public key. Never put the
private key in Git, chat, email, iCloud Drive, or an unencrypted backup.

## Production

### Temporary IP-only deployment

Until DNS is ready, use HTTP on the ECS public IP:

1. Copy the IP-only Caddy configuration:

   ```bash
   cp deploy/Caddyfile.ip.example /etc/caddy/Caddyfile
   ```

2. Generate print URLs with the ECS public IP:

   ```bash
   python3 -m qr_verify generate \
     --private-key /root/qr_prod_keys/private.key \
     --product-id 42 \
     --batch-id 2026001 \
     --quantity 10000 \
     --public-base-url http://<ECS_PUBLIC_IP> \
     --output /tmp/batch-2026001.csv
   ```

3. Open TCP port 80 in the Alibaba Cloud security group. Do not expose `127.0.0.1:8000`.

HTTP is suitable only for temporary testing. Move to HTTPS with a real domain before putting printed packaging
into production.

### Domain deployment

Before running `deploy/install-pm2.sh`:

1. Point both DNS names to the ECS public IP.
2. Generate keys with `python3 -m qr_verify init-keys --directory /root/qr_prod_keys`.
3. Put only `public.key` at `/etc/qr_verify/public.key`.
4. Put the product catalog at `/etc/qr_verify/products.json`.
5. Copy `deploy/Caddyfile.example` to `/etc/caddy/Caddyfile` and confirm domains.
6. Edit `deploy/ecosystem.config.js` and set `QR_VERIFY_PRINT_BASE_URL` plus `QR_VERIFY_VERIFY_BASE_URL`.

Because PM2 is your preferred process manager, run:

```bash
sudo ./deploy/install-pm2.sh
```

It installs Node/npm/PM2 if needed, runs the Python application as the non-login `qrverify` user, binds only to
`127.0.0.1:8000`, configures PM2 restart-on-boot, and starts Caddy. Useful commands:

```bash
pm2 status
pm2 logs qr-verify
pm2 restart qr-verify
pm2 save
```

Keep the private key off the web app host, or protect it if generation must also run there.

Production rollout and print-vendor handoff notes are in [`docs/PRODUCTION.md`](docs/PRODUCTION.md).

### Customer keys

The QR token format is unchanged; the server can verify multiple Ed25519 public keys. Add a customer's
public key to the production database:

```bash
python3 -m qr_verify key-add --db /var/lib/qr_verify/qr_verify.sqlite3 \
  --key-id 2 --customer customer-a --public-key customer-a.public.key
```

Disable all codes signed by that key:

```bash
python3 -m qr_verify key-disable --db /var/lib/qr_verify/qr_verify.sqlite3 --key-id 2
```

Use `key-list` and `key-enable` for status and recovery. Only the public key goes on the server; keep each
customer private key offline with the code generator.

### Simple QR generation

From the repository root, generate 10 codes with the test key:

```bash
./scripts/generate-qr.sh
```

Generate 100 codes in batch `20261211`:

```bash
./scripts/generate-qr.sh 100 20261211
```

Defaults are `quantity=10`, `batch-id=today`, and `product-id=42`. To use another key or domain:

```bash
QR_PRIVATE_KEY=/secure/path/private.key \
QR_PUBLIC_BASE_URL=https://a-lattafa.net \
./scripts/generate-qr.sh 1000 2027001 42
```
