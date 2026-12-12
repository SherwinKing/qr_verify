# 生产部署手册

本文档供新生产服务器部署时参照执行。开机和安全组、DNS 由人工完成。

## 1. 目标架构

```text
消费者手机
  -> https://a-lattafa.net/v/{token}
  -> Caddy 302 / 浏览器跳转
  -> https://verify-lattafa.net/v/{token}
  -> Caddy 127.0.0.1:8000
  -> Python + SQLite / PM2
```

- 防伪码是 Ed25519 签名 token，服务器无需预先保存未扫码的码。
- 生产服务器只放公钥；私钥留在本地笔记本并离线用于生成二维码。
- 扫码数据只保存已实际扫码 token 的 SHA-256、商品/批次、计数、签发客户和撤销状态；客户公钥每个客户只占一行。
- 应用只监听 `127.0.0.1:8000`，公网只开 `80/443`，SSH 尽量限制来源 IP。

## 2. 本地笔记本：准备密钥和生成器

这一步人工在可信电脑执行。不要在聊天、Git、邮件、普通云盘里保存私钥。

推荐使用离线 HTML 生成器：

1. 把仓库里的 `windows-generator.html` 复制到可信 Windows 电脑。
2. 用新版 Edge 或 Chrome 打开；生成器不上传私钥或防伪码到服务器。
3. 点击“打开客户密钥总目录”，每次选择同一个专用文件夹。
4. 输入客户名称并创建密钥对。目录结构如下：

```text
qr-prod-keys/
  customer-a/
    private.key
    public.key
  customer-b/
    private.key
    public.key
```

只有各客户的 `public.key` 需要传到生产服务器；`private.key` 留在签发电脑，用于生成印刷二维码。建议把密钥总目录再做一份加密离线备份。

也可以用 Python CLI 生成密钥：

```bash
cd /path/to/qr_verify
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt

KEY_DIR="$HOME/qr-prod-keys/default"
test ! -e "$KEY_DIR"
python3 -m qr_verify init-keys --directory "$KEY_DIR"
chmod 700 "$KEY_DIR"
chmod 600 "$KEY_DIR/private.key"
```

传公钥到生产服务器：

```bash
scp path/to/public.key ecs-user@PROD_SERVER_IP:/tmp/qr-verify-public.key
```

## 3. 生产服务器基础配置

用 Ubuntu LTS，使用 `ecs-user` 登录并在需要时执行 `sudo`。

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends git python3 python3-venv python3-cryptography caddy npm cron
command -v pm2 >/dev/null 2>&1 || sudo npm install -g pm2
```

开启 2 GB swap：

```bash
if [[ ! -f /swapfile ]]; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
fi
sudo swapon /swapfile 2>/dev/null || true
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
```

可选，让系统优先用内存：

```bash
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-qr-verify.conf >/dev/null
sudo sysctl -p /etc/sysctl.d/99-qr-verify.conf
```

## 4. 安装配置与代码

用 `ecs-user` 登录生产服务器。需要 root 权限的命令加 `sudo`。在服务器获取代码：

```bash
rm -rf /home/ecs-user/qr_verify-src
git clone https://github.com/SherwinKing/qr_verify.git /home/ecs-user/qr_verify-src
cd /home/ecs-user/qr_verify-src
```

人工创建并检查商品目录 `/etc/qr_verify/products.json`。格式示例见仓库 `examples/products.json`。确认生产商品 ID 后，不要随意复用已印刷商品 ID。

安装公钥：

```bash
sudo install -d -o root -g root -m 0750 /etc/qr_verify
sudo install -o root -g root -m 0640 /tmp/qr-verify-public.key /etc/qr_verify/public.key
rm -f /tmp/qr-verify-public.key
```

确认 Caddy 配置：

```bash
sudo install -o root -g root -m 0644 deploy/Caddyfile.example /etc/caddy/Caddyfile
```

`deploy/Caddyfile.example` 已配置 `a-lattafa.net` 和 `verify-lattafa.net`，两个站点都反代 `127.0.0.1:8000`。

部署应用并启动 PM2：

```bash
sudo ./deploy/install-pm2.sh
```

脚本会创建 `qrverify` 系统用户，代码部署到 `/opt/qr_verify`，创建 SQLite/日志目录，注册 PM2 开机启动，安装 SQLite 备份 cron，并重启 Caddy。

检查：

```bash
sudo pm2 status
sudo pm2 logs qr-verify --lines 50
sudo systemctl status caddy --no-pager
ss -ltnp | grep -E ':(80|443|8000)\b'
```

`8000` 必须只显示 `127.0.0.1`，不能是 `0.0.0.0`。

## 5. DNS 与 HTTPS

人工在 DNS 服务商把两条 A 记录指向生产 ECS 公网 IP：

| 域名 | 类型 | 值 |
| --- | --- | --- |
| `a-lattafa.net` | A | 生产 ECS IP |
| `verify-lattafa.net` | A | 生产 ECS IP |

Caddy 通过 80 端口申请证书，443 提供服务。证书签出后检查：

```bash
curl -fsS https://a-lattafa.net/healthz
curl -fsS https://verify-lattafa.net/healthz
curl -I http://a-lattafa.net
```

HTTP 应跳转 HTTPS。

## 6. 验证业务闭环

在本地电脑用生产私钥生成一个不印刷的测试码。推荐用 `windows-generator.html`：选择客户、设置测试用产品 ID（例如 `999`）、不重复批次号、数量 `1`，生成一张 SVG。

也可用 CLI：

```bash
cd /path/to/qr_verify
source .venv/bin/activate
QR_PRIVATE_KEY="$HOME/qr-prod-keys/default/private.key" \
QR_PUBLIC_BASE_URL=https://a-lattafa.net \
./scripts/generate-qr.sh 1 900002 999
```

打开输出目录里的 URL 或 SVG，用手机验证：

1. 第一次扫码显示首次验证页面。
2. 第二次扫码显示累计次数/风险提示。
3. 修改 token 后显示 Verification Failed。
4. 重复刷新只增加一次计数。

测试码不要交给印刷厂。如需撤销测试码，见第 9 节。

## 7. 二维码批量生成与印刷交付

生成全部在本地离线执行。推荐方式是 HTML 生成器：

1. 用新版 Edge 或 Chrome 打开 `windows-generator.html`。
2. 选择客户，核对印刷网址、产品 ID 和批次号。
3. 选择“印刷 CSV”可一次生成 1–10,000 条；印厂使用 CSV 中的 `Verification URL` 列制码。
4. 选择“二维码图片 SVG”可一次生成 1–10 张；每张可预览并单独下载。
5. 生成器不做批次台账。人工记录客户、产品 ID、批次号、数量、日期和输出文件位置；批次号不要复用。

CLI 方式：

```bash
source .venv/bin/activate
QR_PRIVATE_KEY="$HOME/qr-prod-keys/customer-a/private.key" \
QR_PUBLIC_BASE_URL=https://a-lattafa.net \
./scripts/generate-qr.sh 10000 2027001 42
```

参数顺序：

```text
./scripts/generate-qr.sh quantity batch-id product-id
```

限制：

- `product-id`：0–65535
- `batch-id`：0–4294967295，必须全局不重复
- 输出目录在 `out/batch-<batch-id>-<timestamp>/`

交付印刷厂只需要该批次 CSV、SVG 和一个样例。不要给私钥、公钥、数据库或仓库。

交印刷厂前要求实物打样：

- 实际包装尺寸、留白、黑白对比；
- iPhone 和 Android 都能扫码；
- 扫码结果最终落在 `verify-lattafa.net`；
- 样码首次/重复页面正常。

## 8. SQLite 自动备份

数据库路径：

```text
/var/lib/qr_verify/qr_verify.sqlite3
```

`deploy/install-pm2.sh` 会安装 `/usr/local/sbin/qr-verify-backup`，并添加每日 UTC 03:15 cron。备份使用 SQLite online backup，服务不用停机；本机保留 7 天。

检查：

```bash
ls -lh /var/backups/qr_verify
cat /etc/cron.d/qr-verify-backup
```

手工备份：

```bash
sudo /usr/local/sbin/qr-verify-backup
```

把至少一份备份复制到服务器外。示例：

```bash
rsync -av /var/backups/qr_verify/ backup-user@backup-host:/path/to/qr-verify-backups/
```

恢复：

```bash
sudo pm2 stop qr-verify
sudo cp /var/lib/qr_verify/qr_verify.sqlite3 /var/lib/qr_verify/qr_verify.sqlite3.broken
sudo sh -c 'gunzip -c /var/backups/qr_verify/qr_verify-YYYYMMDDTHHMMSSZ.sqlite3.gz > /var/lib/qr_verify/qr_verify.sqlite3'
sudo chown qrverify:qrverify /var/lib/qr_verify/qr_verify.sqlite3
sudo chmod 0640 /var/lib/qr_verify/qr_verify.sqlite3
sudo rm -f /var/lib/qr_verify/qr_verify.sqlite3-wal \
      /var/lib/qr_verify/qr_verify.sqlite3-shm
sudo pm2 start qr-verify
```

上线前至少做一次恢复演练。

## 9. 撤销单个码

把被撤销码的完整 token 保存到安全位置，然后在生产服务器执行：

```bash
cd /opt/qr_verify
sudo -u qrverify env QR_VERIFY_DB=/var/lib/qr_verify/qr_verify.sqlite3 \
  /usr/bin/python3 -m qr_verify revoke \
  --db /var/lib/qr_verify/qr_verify.sqlite3 \
  --token TOKEN
```

撤销后该 token 验证失败。从未扫码的码也可以撤销；撤销记录单独保存，不要求该码已有扫描记录。

### 按客户公钥禁用

HTML 生成器会按客户子目录保存 `private.key` 和 `public.key`。将客户的 `public.key` 登记到服务器后，该客户签发的码才能验证。

服务默认把单公钥配置为 `key_id=1, customer=default`。新增客户公钥：

```bash
scp qr-prod-keys/customer-a/public.key ecs-user@PROD_SERVER_IP:/tmp/customer-a.public.key
cd /opt/qr_verify
sudo -u qrverify /usr/bin/python3 -m qr_verify key-add \
  --db /var/lib/qr_verify/qr_verify.sqlite3 \
  --key-id 2 \
  --customer customer-a \
  --public-key /tmp/customer-a.public.key
rm -f /tmp/customer-a.public.key
```

`key_id` 范围是 1–255。查看：

```bash
sudo -u qrverify /usr/bin/python3 -m qr_verify key-list \
  --db /var/lib/qr_verify/qr_verify.sqlite3
```

和客户解约后，按 `key_id` 或公钥文件禁用：

```bash
sudo -u qrverify /usr/bin/python3 -m qr_verify key-disable \
  --db /var/lib/qr_verify/qr_verify.sqlite3 \
  --key-id 2
```

或：

```bash
sudo -u qrverify /usr/bin/python3 -m qr_verify key-disable \
  --db /var/lib/qr_verify/qr_verify.sqlite3 \
  --public-key /path/to/customer-a.public.key
```

禁用立即生效，不需要重启 PM2；该客户公钥签发的所有二维码都会变成 Verification Failed。误操作恢复：

```bash
sudo -u qrverify /usr/bin/python3 -m qr_verify key-enable \
  --db /var/lib/qr_verify/qr_verify.sqlite3 \
  --key-id 2
```

生成客户二维码时，使用对应客户的私钥：

首选在 `windows-generator.html` 中选择该客户后生成；也可用 CLI 指定对应 `private.key`。

二维码格式不变。服务器会对启用的客户公钥尝试签名验证，并把匹配到的 `key_id` 写入已扫码记录。每个客户只是一行密钥记录，不会为未扫码码产生数据库行。

注意：当前多公钥用于客户密钥启用/禁用和扫码归属；`product-id` 仍由本地生成流程人工控制。不要把客户 A 的私钥用于客户 B 的 `product-id`。

## 10. Aliyun 快照与磁盘

建议开启系统盘每日快照，保留 7 天。阿里云每区域通常有约 5 GB 免费快照容量；超过部分按快照存储计费。按当前数据量成本通常很低，具体以控制台价格为准。

快照保护整机，但不能替代数据库异地备份。生产必须继续保留 SQLite 服务器外备份。

定期确认磁盘：

```bash
df -h /
du -sh /var/lib/qr_verify /var/backups/qr_verify /var/log/qr_verify
```

磁盘监控和报警可在核心生产稳定后单独增加。

## 11. 运维常用命令

```bash
sudo pm2 status
sudo pm2 restart qr-verify --update-env
sudo pm2 logs qr-verify --lines 100
sudo pm2 save

sudo systemctl restart caddy
journalctl -u caddy -n 100 --no-pager
sudo journalctl -u caddy -n 100 --no-pager
free -h
swapon --show
```

## 12. 上线前最终清单

- 生产密钥是在可信本地电脑新生成的，测试私钥未用于生产；
- 多客户 `key_id/customer` 映射已确认；
- 服务器只有 `public.key`，没有 `private.key`；
- `/etc/qr_verify/products.json` 商品 ID 和商品信息已人工确认；
- 生产 SQLite 是空库，没有复制测试扫码记录；
- PM2 开机自启，Caddy 正常；
- `8000` 只监听本机；
- 两个域名 HTTPS 正常；
- 首次、重复、篡改 token 三种页面测试通过；
- 扫码计数一次只加 1；
- SQLite 本机自动备份和服务器外备份可用，恢复演练完成；
- 印刷厂样码实测通过；
- 生产批次号分配规则和归档文件已记录。
