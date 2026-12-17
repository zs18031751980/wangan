"""采集安全模块测试：SSRF、协议、端口、重定向、大小与类型限制。"""

import socket

import pytest

import fetcher
from fetcher import FetchError, SSRFBlocked, safe_fetch, validate_target


class FakeResponse:
    def __init__(self, status=200, headers=None, chunks=(b"<html>ok</html>",)):
        self.status_code = status
        self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}
        self._chunks = list(chunks)
        self.closed = False

    def iter_content(self, chunk_size=65536):
        for c in self._chunks:
            yield c

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)

    def close(self):
        pass


# ---------------- 协议与地址校验 ----------------

@pytest.mark.parametrize("url", [
    "file:///etc/passwd",
    "ftp://example.com/a",
    "gopher://example.com/",
    "javascript:alert(1)",
])
def test_rejects_dangerous_schemes(url):
    with pytest.raises(SSRFBlocked):
        validate_target(url, resolve=False)


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/",
    "http://localhost/",
    "http://10.0.0.5/",
    "http://192.168.1.1/admin",
    "http://172.16.0.1/",
    "http://169.254.169.254/latest/meta-data/",   # 云元数据地址
    "http://[::1]/",
    "http://0.0.0.0/",
])
def test_rejects_internal_addresses(url):
    with pytest.raises(SSRFBlocked):
        validate_target(url, resolve=False)


def test_rejects_internal_suffix_and_userinfo():
    with pytest.raises(SSRFBlocked):
        validate_target("http://printer.local/", resolve=False)
    with pytest.raises(SSRFBlocked):
        validate_target("http://user:pass@example.com/", resolve=False)


@pytest.mark.parametrize("port", [22, 3306, 6379, 9200, 8080])
def test_rejects_dangerous_ports(port):
    with pytest.raises(SSRFBlocked):
        validate_target(f"http://example.com:{port}/", resolve=False)


def test_accepts_public_url_without_dns(monkeypatch):
    assert validate_target("https://example.com/path?q=1", resolve=False)
    assert validate_target("http://example.com:80/", resolve=False)

    # 混合解析：过滤内网/保留地址，只保留公网 IP；全部被过滤时仍拒绝
    mixed = [
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001::1", 443, 0, 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
    ]
    monkeypatch.setattr(fetcher.socket, "getaddrinfo", lambda *a, **k: mixed)
    assert fetcher.resolve_validated_ips("example.com", 443) == ["93.184.216.34"]

    blocked_only = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001::1", 443, 0, 0))]
    monkeypatch.setattr(fetcher.socket, "getaddrinfo", lambda *a, **k: blocked_only)
    with pytest.raises(SSRFBlocked):
        fetcher.resolve_validated_ips("example.com", 443)


# ---------------- 抓取行为 ----------------

def test_fetch_follows_valid_redirect():
    sess = FakeSession([
        FakeResponse(302, {"Location": "https://example.com/next", "Content-Type": "text/html"}),
        FakeResponse(200),
    ])
    res = safe_fetch("https://example.com/", session=sess,
                     resolver=lambda u: u)
    assert res.redirects == 1
    assert res.final_url == "https://example.com/next"
    assert res.status_code == 200
    assert b"ok" in res.content


def test_fetch_blocks_redirect_to_internal():
    sess = FakeSession([
        FakeResponse(302, {"Location": "http://127.0.0.1/admin", "Content-Type": "text/html"}),
    ])
    with pytest.raises(SSRFBlocked):
        safe_fetch("https://example.com/", session=sess,
                   resolver=validate_target)


def test_fetch_rejects_non_html_type():
    sess = FakeSession([FakeResponse(200, {"Content-Type": "application/zip"})])
    with pytest.raises(FetchError):
        safe_fetch("https://example.com/a.zip", session=sess,
                   resolver=lambda u: u)


def test_fetch_truncates_large_body():
    big = b"x" * (300 * 1024)
    sess = FakeSession([FakeResponse(200, chunks=[big, big])])
    res = safe_fetch("https://example.com/", session=sess,
                     resolver=lambda u: u, max_bytes=200 * 1024)
    assert res.truncated is True
    assert len(res.content) <= 200 * 1024


def test_fetch_enforces_redirect_limit():
    sess = FakeSession([
        FakeResponse(302, {"Location": "https://example.com/1", "Content-Type": "text/html"}),
        FakeResponse(302, {"Location": "https://example.com/2", "Content-Type": "text/html"}),
    ])
    with pytest.raises(FetchError):
        safe_fetch("https://example.com/", session=sess,
                   resolver=lambda u: u, max_redirects=1)


def test_fetch_uses_verify_true():
    """回归测试：禁止再出现 verify=False。"""
    sess = FakeSession([FakeResponse(200)])
    safe_fetch("https://example.com/", session=sess, resolver=lambda u: u)
    assert sess.calls[0][1]["verify"] is True