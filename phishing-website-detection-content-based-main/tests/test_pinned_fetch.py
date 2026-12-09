"""固定 IP 建连（DNS TOCTOU 修复）测试：SNI、Host、重定向、限制。"""

import http.server
import socket
import threading

import pytest

import fetcher
from fetcher import (FetchError, SSRFBlocked, _PinnedHTTPSConnection,
                     safe_fetch_pinned)


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.end_headers()
            return
        if self.path == "/big":
            body = b"x" * 5000
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = f"<html>host={self.headers.get('Host')}</html>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def server():
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()


ALLOW_ALL = lambda ip: False          # 测试用：放行本地地址
NO_VALIDATE = lambda url: url


def test_pinned_fetch_preserves_host_header(server):
    res = safe_fetch_pinned(f"http://127.0.0.1:{server}/ok",
                            resolver=NO_VALIDATE, ip_check=ALLOW_ALL)
    assert res.status_code == 200
    assert f"host=127.0.0.1:{server}" in res.text


def test_pinned_fetch_follows_redirect(server):
    res = safe_fetch_pinned(f"http://127.0.0.1:{server}/redirect",
                            resolver=NO_VALIDATE, ip_check=ALLOW_ALL)
    assert res.redirects == 1
    assert res.final_url.endswith("/ok")


def test_pinned_fetch_truncates(server):
    res = safe_fetch_pinned(f"http://127.0.0.1:{server}/big",
                            resolver=NO_VALIDATE, ip_check=ALLOW_ALL,
                            max_bytes=1024)
    assert res.truncated is True
    assert len(res.content) <= 1024


def test_each_redirect_is_revalidated(server):
    calls = []

    def resolver(url):
        calls.append(url)
        if url.endswith("/ok"):
            raise SSRFBlocked("跳转到内网")
        return url

    with pytest.raises(SSRFBlocked):
        safe_fetch_pinned(f"http://127.0.0.1:{server}/redirect",
                          resolver=resolver, ip_check=ALLOW_ALL)
    assert len(calls) == 2          # 原始地址 + 重定向后的地址都校验了


def test_pinned_fetch_rejects_private_ip_by_default(server):
    with pytest.raises(SSRFBlocked):
        safe_fetch_pinned(f"http://127.0.0.1:{server}/ok", resolver=NO_VALIDATE)


def test_tls_uses_sni_and_pinned_ip(monkeypatch):
    captured = {}

    class FakeSock:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    def fake_create_connection(addr, timeout=None):
        captured["addr"] = addr
        return FakeSock()

    class FakeContext:
        def wrap_socket(self, sock, server_hostname=None):
            captured["sni"] = server_hostname
            return sock

    class FakeConn(_PinnedHTTPSConnection):
        def __init__(self, host, ip, port, timeout, context):
            http_client_init = __import__("http.client").client.HTTPSConnection.__init__
            http_client_init(self, host, port, timeout=timeout, context=context)
            self._pinned_ip = ip

    monkeypatch.setattr(fetcher.socket, "create_connection", fake_create_connection)
    conn = object.__new__(_PinnedHTTPSConnection)
    conn.host = "example.com"
    conn.port = 443
    conn.timeout = 5
    conn._pinned_ip = "93.184.216.34"
    conn._context = FakeContext()

    conn.connect()

    assert captured["addr"] == ("93.184.216.34", 443)   # 连的是校验过的 IP
    assert captured["sni"] == "example.com"             # SNI 仍是域名


def test_auto_mode_uses_proxy_when_configured(monkeypatch):
    called = {}

    def fake_requests_fetch(*args, **kwargs):
        called["requests"] = True
        raise FetchError("stop")

    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setattr(fetcher, "safe_fetch_pinned", lambda *a, **k: called.setdefault("pinned", True))

    # 配置代理时不应走固定 IP 分支
    try:
        fetcher.safe_fetch("https://example.com", pin="auto")
    except Exception:
        pass
    assert "pinned" not in called
