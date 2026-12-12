from __future__ import annotations

import hashlib
import os
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

from .config import AppConfig
from .db import Database
from . import tokens


STATIC_ASSETS = {
    "6a488b069dca1c5e.css": ("text/css; charset=utf-8", "6a488b069dca1c5e.css"),
    "638c00a2f52952b4.css": ("text/css; charset=utf-8", "638c00a2f52952b4.css"),
    "797e433ab948586e-s.p.29207c2f.woff2": ("font/woff2", "797e433ab948586e-s.p.29207c2f.woff2"),
    "caa3a2e1cccd8315-s.p.3b6cae6d.woff2": ("font/woff2", "caa3a2e1cccd8315-s.p.3b6cae6d.woff2"),
    "LattafaLabel.gif": ("image/gif", "LattafaLabel.gif"),
}


class AppHandler(BaseHTTPRequestHandler):
    server_version = "QrVerify/1"
    sys_version = ""

    def __init__(self, *args, config: AppConfig, db_factory: Database, **kwargs):
        self.config = config
        self.db_factory = db_factory
        super().__init__(*args, **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        # Access logs would contain signed verification tokens, so they are intentionally disabled.
        return

    def log_error(self, fmt: str, *args) -> None:
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        parts = parsed.path.strip("/").split("/")
        if len(parts) == 2 and parts[0] == "verification-assets":
            self.serve_static_asset(parts[1])
            return
        if parsed.path == "/healthz":
            self._send_html(200, "<h1>ok</h1>", "text/plain")
            return
        if len(parts) == 2 and parts[0] == "v":
            self.handle_verification(parts[1], parse_qs(parsed.query))
            return
        self._send_html(
            404,
            self.render_page("Not found", "لم يتم العثور على الصفحة", lang="en"),
            "text/html; charset=utf-8",
        )

    def serve_static_asset(self, filename: str) -> None:
        asset = STATIC_ASSETS.get(filename)
        if asset is None:
            self.send_error(404)
            return
        content_type, filename_only = asset
        base_dir = (Path(__file__).parent / "static" / "verification_assets").resolve()
        file_path = (base_dir / filename_only).resolve()
        try:
            file_path.relative_to(base_dir)
        except ValueError:
            self.send_error(404)
            return
        try:
            payload = file_path.read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "public, max-age=604800")
        self.end_headers()
        self.wfile.write(payload)

    def handle_verification(self, token: str, query: dict[str, list[str]]) -> None:
        host = self.headers.get("Host", "").lower()
        print_host = self.config.print_host
        verify_host = urlparse(self.config.verify_base_url).netloc.lower()
        if host == print_host and host != verify_host:
            params = {key: value[0] for key, value in query.items() if value}
            location = f"{self.config.verify_base_url}/v/{token}"
            if params:
                location += "?" + urlencode(params)
            self.send_response(302)
            self.send_header("Location", location)
            self._common_headers()
            self.end_headers()
            return

        show_loader = "_boot" not in query
        if show_loader:
            # The bootstrap response is intentionally not counted.
            self.render_result(token, True, None, None, 0, False, loader=True)
            return

        data = tokens.verify_customer_token(token, self.database.enabled_customer_keys())
        if data is None:
            self.render_result(token, False, None, None, 0, False, loader=show_loader)
            return

        products = self.config.products()
        product = products.get(str(data.product_id))
        if not isinstance(product, dict):
            self.render_result(token, False, None, None, 0, False)
            return

        hashed = tokens.token_hash(token)
        database = self.db_factory
        database.connect()
        try:
            database.migrate()
            if database.is_revoked(hashed):
                self.render_result(token, False, product, data.batch_id, 0, False, revoked=True, loader=show_loader)
                return
            scan = database.record_scan(
                hashed, data.product_id, data.batch_id, data.key_id
            )
        except Exception:
            raise
        self.render_result(token, True, product, data.batch_id, scan.scan_count, scan.is_first_scan, loader=show_loader)

    def choose_language(self, query_lang: str | None) -> str:
        if query_lang in {"en", "ar"}:
            return query_lang
        accept = self.headers.get("Accept-Language", "").lower()
        if accept.startswith("ar") or ",ar" in accept:
            return "ar"
        return "en"

    def render_page(self, english: str, arabic: str, lang: str, body: str = "") -> str:
        if lang == "ar":
            title, message, html_dir = arabic, arabic, ' dir="rtl"'
        else:
            title, message, html_dir = english, english, ""
        return f"""<!doctype html>
<html lang="{lang}"{html_dir}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{escape(title)}</title>
<style>
body {{ font-family: system-ui,-apple-system,"Segoe UI",sans-serif; margin:0; background:#f4f5f7; color:#171717; }}
main {{ max-width:30rem; margin:0 auto; padding:2rem 1rem; }}
.card {{ background:white; border-radius:1rem; padding:1.25rem; box-shadow:0 2px 10px rgba(0,0,0,.08); }}
.valid {{ border-top:.4rem solid #15803d; }} .invalid {{ border-top:.4rem solid #dc2626; }}
.count {{ font-size:2rem; font-weight:700; }} .note {{ color:#525252; }}
button {{ font:inherit; padding:.7rem 1rem; border-radius:.6rem; border:0; background:#111827; color:white; }}
</style>
</head><body><main><div class="card"><p>{escape(message)}</p>{body}</div></main></body></html>"""

    def render_result(self, token: str, valid: bool, product: dict | None,
                      batch_id: int | None, scan_count: int, first: bool,
                      revoked: bool = False, loader: bool = False) -> None:
        del product
        if not valid:
            reason = "Code Revoked" if revoked else "Invalid Code"
            title = "Lattafa Authenticity Verification"
            body = f"""<div class="min-h-screen bg-gray-100 flex flex-col items-center justify-center p-4"><div class="w-full max-w-2xl animate-fade-in-up"><div class="bg-red-50 p-6 rounded-lg border border-red-200 text-center shadow-sm max-w-md mx-auto"><h2 class="text-2xl font-bold text-red-700">❌ Verification Failed.</h2><p class="mt-4 text-red-600">We cannot verify this product.</p><div class="mt-4 text-left bg-white/60 p-4 rounded border border-red-200"><p class="text-sm text-red-900 leading-relaxed"><strong>Reason:</strong> {reason}</p></div></div></div></div>"""
            status = 410 if revoked else 404
            self._send_html(status, self.render_result_page(title, body), "text/html; charset=utf-8")
            return

        if loader:
            title = "Lattafa Authenticity Verification"
            body = """<div class="min-h-screen bg-gray-100 flex flex-col items-center justify-center p-4"><div class="bg-white p-8 rounded-xl shadow-lg max-w-sm w-full text-center"><div class="animate-spin rounded-full h-10 w-10 border-b-2 border-gray-900 mx-auto mb-4"></div><h1 class="text-xl font-bold text-gray-700" id="verification-status">Initializing...</h1></div></div><script>(()=>{const s=document.getElementById('verification-status');setTimeout(()=>{s.textContent='Verifying...'},500);setTimeout(()=>{const u=new URL(location.href);u.searchParams.set('_boot','1');location.replace(u.toString())},1500)})();</script>"""
            self._send_html(200, self.render_result_page(title, body), "text/html; charset=utf-8")
            return

        verify_host = escape(urlparse(self.config.verify_base_url).netloc)
        serial = hashlib.sha256(token.encode("ascii")).hexdigest()[:8].upper()
        gif_url = escape(os.environ.get(
            "QR_AUTHENTICITY_GIF_URL",
            "/verification-assets/LattafaLabel.gif",
        ))
        if first:
            title = "Lattafa Authenticity Verification"
            displayed_count = 0
            body = f"""<div class="min-h-screen bg-gray-100 flex flex-col items-center justify-center p-4"><div class="w-full max-w-2xl animate-fade-in-up"><div class="verify-module__kO3P6W__container shadow-lg rounded-lg overflow-hidden"><div class="bg-gray-50 p-6"><h1 class="verify-module__kO3P6W__mainTitle">As Unique As You Are</h1><p class="verify-module__kO3P6W__subTitle">Welcome to the Lattafa community,<br>Dubai’s leading premium luxury perfumery.</p></div><hr class="verify-module__kO3P6W__divider"><div class="p-6"><div class="mb-6"><img alt="Authenticity Animation" class="authenticity-gif" src="{gif_url}"></div><div class="bg-green-50 border border-green-200 p-4 rounded-lg mb-6"><h2 class="text-2xl font-bold text-green-700">✅ This Product is Authentic.</h2><div class="mt-3 space-y-1"><p class="text-green-600 text-sm">Scan Count: <strong>{displayed_count}</strong> (Safe)</p><p class="text-gray-700 text-sm">Serial Number: <span class="font-mono font-bold tracking-wide">{serial}</span></p></div></div><div class="verify-module__kO3P6W__urlNote">Please Verify URL. It should be : <strong>{verify_host}</strong></div></div><div class="p-4 bg-gray-50 text-sm text-gray-500"><p>Find out more about authenticity</p><p class="mt-1">Questions? <strong><a href="mailto:social@lattafa.com" class="text-blue-600 hover:underline">Contact Us</a></strong></p></div></div></div></div>"""
            self._send_html(200, self.render_result_page(title, body), "text/html; charset=utf-8")
            return

        title = "Lattafa Authenticity Verification"
        displayed_count = scan_count
        if scan_count <= 5:
            body = f"""<div class="min-h-screen bg-gray-100 flex flex-col items-center justify-center p-4"><div class="w-full max-w-2xl animate-fade-in-up"><div class="verify-module__kO3P6W__container shadow-lg rounded-lg overflow-hidden"><div class="bg-gray-50 p-6"><h1 class="verify-module__kO3P6W__mainTitle">As Unique As You Are</h1><p class="verify-module__kO3P6W__subTitle">Welcome to the Lattafa community,<br>Dubai’s leading premium luxury perfumery.</p></div><hr class="verify-module__kO3P6W__divider"><div class="p-6"><div class="mb-6"><img alt="Authenticity Animation" class="authenticity-gif" src="{gif_url}"></div><div class="bg-green-50 border border-green-200 p-4 rounded-lg mb-6"><h2 class="text-2xl font-bold text-green-700">✅ This Product is Authentic.</h2><div class="mt-3 space-y-1"><p class="text-green-600 text-sm">Scan Count: <strong>{displayed_count}</strong> (Safe)</p><p class="text-gray-700 text-sm">Serial Number: <span class="font-mono font-bold tracking-wide">{serial}</span></p></div></div><div class="verify-module__kO3P6W__urlNote">Please Verify URL. It should be : <strong>{verify_host}</strong></div></div><div class="p-4 bg-gray-50 text-sm text-gray-500"><p>Find out more about authenticity</p><p class="mt-1">Questions? <strong><a href="mailto:social@lattafa.com" class="text-blue-600 hover:underline">Contact Us</a></strong></p></div></div></div></div>"""
            self._send_html(200, self.render_result_page(title, body), "text/html; charset=utf-8")
            return
        body = f"""<div class="min-h-screen bg-gray-100 flex flex-col items-center justify-center p-4"><div class="w-full max-w-2xl animate-fade-in-up"><div class="bg-orange-50 p-6 rounded-lg border border-orange-200 text-center shadow-sm max-w-md mx-auto"><h2 class="text-xl font-bold text-orange-800 flex justify-center items-center gap-2"><span>⚠️</span> Scan History Warning</h2><p class="mt-4 text-orange-900">This unique <span class="font-semibold">authenticity code</span> has been scanned <span class="font-bold text-2xl">{displayed_count}</span> times.</p><div class="mt-4 text-left bg-white/60 p-4 rounded border border-orange-200"><p class="text-sm text-orange-900 leading-relaxed"><strong>Important:</strong> If you did <strong>not</strong> personally scan this product previously, its authenticity cannot be guaranteed. This may indicate that the code has been duplicated or tampered with.</p></div><div class="mt-6 space-y-3"><button class="w-full bg-orange-600 text-white font-bold py-2 px-4 rounded hover:bg-orange-700 transition shadow-sm">Report Suspicious Product</button><p class="text-xs text-orange-600 italic">If you scanned this yourself previously, no further action is required.</p></div></div></div></div>"""
        self._send_html(200, self.render_result_page(title, body), "text/html; charset=utf-8")

    def render_result_page(self, title: str, body: str) -> str:
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow"><meta name="theme-color" content="#000">
<title>{escape(title)}</title><meta name="description" content="product authenticity verification tool ">
<link rel="stylesheet" href="/verification-assets/6a488b069dca1c5e.css">
<link rel="stylesheet" href="/verification-assets/638c00a2f52952b4.css">
<link rel="preload" href="/verification-assets/797e433ab948586e-s.p.29207c2f.woff2" as="font" crossorigin="" type="font/woff2">
<link rel="preload" href="/verification-assets/caa3a2e1cccd8315-s.p.3b6cae6d.woff2" as="font" crossorigin="" type="font/woff2">
</head><body class="geist_a71539c9-module__T19VSG__variable geist_mono_8d43a2aa-module__8Li5zG__variable antialiased">{body}</body></html>"""

    def _common_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")

    def _send_html(self, status: int, content: str, content_type: str, css_class: str = "") -> None:
        if css_class:
            content = content.replace('<div class="card">', f'<div class="card {css_class}">', 1)
        payload = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self._common_headers()
        self.end_headers()
        self.wfile.write(payload)


class VerificationHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(config: AppConfig | None = None) -> VerificationHTTPServer:
    if config is None:
        config = AppConfig.from_env()
    database = Database(config.db_path)
    database.connect()
    database.migrate()
    database.sync_customer_keys(config.public_keys)
    handler = partial(AppHandler, config=config, db_factory=database)
    host = os.environ.get("QR_VERIFY_HOST", "127.0.0.1")
    port = int(os.environ.get("QR_VERIFY_PORT", "8000"))
    return VerificationHTTPServer((host, port), handler)


def run() -> None:
    server = make_server()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    run()
