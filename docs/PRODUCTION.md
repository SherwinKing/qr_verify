# 生产上线与二维码交付计划

## 1. 核心原则

- **不要使用当前测试私钥上线。** 测试私钥已进入 Git，生产前必须重新生成一套生产密钥。
- 私钥只放在安全生成机；服务器只放公钥。
- 包装二维码使用 `https://a-lattafa.net/v/{token}`，扫码后跳转 `https://verify-lattafa.net/v/{token}`。
- 域名一旦印刷，不可更换；服务器 IP 以后可以换。

## 2. 生产服务器

建议使用离沙特用户较近的海外节点。若继续使用中国大陆阿里云，两个域名必须完成 ICP 备案。

最低配置可沿用 2 vCPU / 2 GB RAM / Ubuntu LTS。

安全组只开放：

| 端口 | 用途 |
| --- | --- |
| 22 | 管理 IP |
| 80 | 证书申请、HTTP 跳转 |
| 443 | 消费者扫码 |

`8000` 不对外开放。

## 3. 生产密钥

在一台安全机器上生成，不要提交 Git：

```bash
python3 -m qr_verify init-keys --directory ~/qr-prod-keys
chmod 700 ~/qr-prod-keys
chmod 600 ~/qr-prod-keys/private.key
```

服务器只安装公钥：

```text
/etc/qr_verify/public.key
```

私钥需要做加密备份。

## 4. 上线步骤

1. 准备生产 `products.json`，确认商品 ID、英文/阿文名。
2. 新服务器安装依赖：`python3-cryptography`、`caddy`、`npm/PM2`。
3. 部署代码到 `/opt/qr_verify`。
4. 安装生产公钥和商品目录。
5. 使用 `deploy/Caddyfile.example`，确认域名是 `a-lattafa.net` / `verify-lattafa.net`。
6. 运行 `deploy/install-pm2.sh`。
7. 将两个域名 A 记录切到生产 IP：
   - `a-lattafa.net`
   - `verify-lattafa.net`
8. 等证书签发后验证。

验证项：

```bash
curl -fsS https://a-lattafa.net/healthz
curl -fsS https://verify-lattafa.net/healthz
```

再用一个测试码检查：

- 第一次扫码：Authentic / Safe；
- 第二次扫码：Scan History Warning；
- 修改 token：Verification Failed。

## 5. 生产数据

生产环境使用新的空 SQLite 数据库：

```text
/var/lib/qr_verify/qr_verify.sqlite3
```

不要把测试机的扫码历史复制到生产。

上线后配置每日备份，备份文件放到服务器外并加密。恢复流程至少演练一次。

## 6. 二维码批量生成

在安全机器上准备环境：

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

生成生产批次：

```bash
QR_PRIVATE_KEY=~/qr-prod-keys/private.key \
QR_PUBLIC_BASE_URL=https://a-lattafa.net \
./scripts/generate-qr.sh 10000 2027001 42
```

规则：

- `batch-id` 不重复；
- 每批记录日期、商品、数量、CSV/SVG 路径；
- 生成是离线的，不会写入服务器数据库；
- CSV 和 SVG 包含可用防伪 URL，必须保密保存。

## 7. 交给印刷厂

只交付：

- CSV；
- SVG 或后续转换的印刷 PDF；
- 一个样例 URL 供打样测试。

不要交付私钥、公钥、数据库或仓库。

印刷要求：

- 二维码留白充足；
- 黑白高对比；
- 实际包装尺寸打样；
- 用 iPhone 和 Android 各扫描一次；
- 确认跳转到 `verify-lattafa.net`。

## 8. 上线检查清单

- 生产密钥已重新生成；
- 测试私钥未用于生产；
- 服务器只有公钥；
- SQLite 是新库；
- HTTPS 证书正常；
- 80 自动跳 443；
- 8000 未暴露公网；
- 三种页面状态测试通过；
- 每日备份和恢复演练完成；
- 印刷厂样码已实测。
