"""安全网页采集服务（SSRF 防护 + HTTPS 校验 + 资源限制）。

设计要点
--------
1. **SSRF 防护**
   - 只允许 http/https；
   - 禁止 URL 携带用户名/口令（`http://user:pass@host`）；
   - 域名解析后过滤 IP：内网、环回、链路本地、保留、组播、未指定地址不参与连接，全部被过滤时拒绝；
   - 禁止访问 `.local/.internal` 等内网后缀与危险端口；
   - **重定向逐跳校验**，禁止跳转到内网地址或改变协议；
2. **HTTPS 证书验证**：固定 `verify=True`（使用系统 CA），不再有 `verify=False` 开关；
3. **资源限制**：连接/读取超时、最大响应字节、最大重定向次数、只接受 HTML/XML；
4. **不跟随 `file://`、`ftp://`、`gopher://` 等协议**。

DNS TOCTOU / IP 固定建连
------------------------
`safe_fetch(..., pin="auto")`：
* 直连环境（未配置代理）→ 使用**固定 IP 建连**：先解析并校验 IP，再用
  `http.client` 连到该 IP，TLS 握手时以域名作为 SNI（`server_hostname`），
  HTTP 头中的 Host 仍是原始域名 —— 彻底消除"校验一个 IP、连接另一个 IP"的窗口；
* 代理环境（`HTTP(S)_PROXY`）→ 走代理，由代理完成解析；应用层仍做前置校验，
  但代理侧的最终解析不受本项目控制（文档中注明）。

每次重定向都会重新解析、重新校验 IP，再按上述方式建连。

用法
----
    from fetcher import safe_fetch, FetchError, SSRFBlocked
    result = safe_fetch("https://example.com")
    result.final_url, result.content, result.status_code
"""

from __future__ import annotations

import http.client
import ipaddress
import os
import socket
import ssl
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests

import config


class FetchError(Exception):
    """采集失败（网络、超时、类型不符等）。"""


class SSRFBlocked(FetchError):
    """目标地址被安全策略拒绝。"""


@dataclass
class FetchResult:
    requested_url: str
    final_url: str
    status_code: int
    content: bytes = b""
    content_type: str = ""
    redirects: int = 0
    elapsed: float = 0.0
    truncated: bool = False
    redirect_chain: list = field(default_factory=list)

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="ignore")


def _is_blocked_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (ip.version == 6 and ip.is_site_local)
    )


def _resolve_ips(host: str, port: int):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError(f"域名解析失败：{host}") from exc
    return sorted({info[4][0] for info in infos})


def resolve_validated_ips(host: str, port: int, *, ip_check=None):
    """解析域名并过滤内网/保留地址；返回可用公网 IP 列表，全部被过滤时拒绝。"""
    ip_check = ip_check or _is_blocked_ip
    ips = _resolve_ips(host, port)
    if not ips:
        raise FetchError(f"无法解析域名：{host}")
    safe_ips = [ip for ip in ips if not ip_check(ip)]
    if not safe_ips:
        detail = ips[0] if len(ips) == 1 else ", ".join(ips)
        raise SSRFBlocked(f"域名 {host} 解析到内网/保留地址 {detail}")
    return safe_ips


def validate_target(url: str, *, resolve: bool = True) -> str:
    """校验 URL 是否允许访问；不允许则抛 SSRFBlocked/FetchError。返回规范化后的 URL。"""
    if not url or not isinstance(url, str):
        raise FetchError("URL 为空")

    url = url.strip()
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise FetchError(f"URL 解析失败：{url}") from exc

    if parts.scheme.lower() not in config.FETCH_ALLOWED_SCHEMES:
        raise SSRFBlocked(f"不允许的协议：{parts.scheme or '(空)'}")

    if parts.username or parts.password:
        raise SSRFBlocked("URL 中不允许携带用户名/口令")

    host = (parts.hostname or "").strip().lower()
    if not host:
        raise FetchError("URL 缺少主机名")

    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        raise SSRFBlocked(f"禁止访问环回地址：{host}")

    if any(host.endswith(sfx) for sfx in config.FETCH_BLOCKED_HOST_SUFFIXES):
        raise SSRFBlocked(f"禁止访问内网域名：{host}")

    port = parts.port  # 非法端口会在此抛 ValueError
    if port in config.FETCH_BLOCKED_PORTS:
        raise SSRFBlocked(f"禁止访问的端口：{port}")
    if port not in config.FETCH_ALLOWED_PORTS:
        raise SSRFBlocked(f"仅允许 80/443 端口，收到：{port}")

    # 主机名本身就是 IP 时直接校验
    try:
        ipaddress.ip_address(host)
        if _is_blocked_ip(host):
            raise SSRFBlocked(f"禁止访问内网/保留地址：{host}")
        return url
    except ValueError:
        pass

    if resolve:
        resolve_validated_ips(host, port or (443 if parts.scheme == "https" else 80))

    return url


def safe_fetch(url: str, *, timeout=None, max_bytes=None, max_redirects=None,
               headers=None, session: requests.Session | None = None,
               resolver=validate_target, pin="auto") -> FetchResult:
    """安全地抓取网页：逐跳校验重定向、限制大小与类型、强制证书校验。

    pin:
      * True   —— 强制使用固定 IP 建连（无代理时的默认行为）；
      * False  —— 使用 requests（保留代理能力）；
      * "auto" —— 未配置代理时固定 IP，配置代理时走 requests。
    """
    if pin is True or (pin == "auto" and not proxy_configured(url)):
        return safe_fetch_pinned(url, timeout=timeout, max_bytes=max_bytes,
                                 max_redirects=max_redirects, headers=headers,
                                 resolver=resolver)

    timeout = timeout or config.FETCH_TIMEOUT
    max_bytes = max_bytes or config.FETCH_MAX_BYTES
    max_redirects = config.FETCH_MAX_REDIRECTS if max_redirects is None else max_redirects
    headers = headers or {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    own_session = session is None
    sess = session or requests.Session()
    chain = [url]
    current = url
    started = __import__("time").perf_counter()

    try:
        for hop in range(max_redirects + 1):
            resolver(current)
            try:
                resp = sess.get(current, headers=headers, timeout=timeout,
                                allow_redirects=False, stream=True, verify=True)
            except requests.exceptions.SSLError as exc:
                raise FetchError(f"TLS 证书校验失败：{exc}") from exc
            except requests.exceptions.Timeout as exc:
                raise FetchError("请求超时") from exc
            except requests.exceptions.RequestException as exc:
                raise FetchError(f"请求失败：{exc}") from exc

            location = resp.headers.get("Location")
            if resp.status_code in (301, 302, 303, 307, 308) and location:
                if hop >= max_redirects:
                    raise FetchError(f"重定向次数超过 {max_redirects} 次")
                current = urljoin(current, location)
                chain.append(current)
                resp.close()
                continue

            ctype = (resp.headers.get("Content-Type") or "").lower()
            if not any(ctype.startswith(t) for t in config.FETCH_ALLOWED_CONTENT_TYPES):
                resp.close()
                raise FetchError(f"不支持的响应类型：{ctype or '未知'}")

            buf = bytearray()
            truncated = False
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    del buf[max_bytes:]
                    truncated = True
                    break
            resp.close()

            return FetchResult(
                requested_url=url,
                final_url=current,
                status_code=resp.status_code,
                content=bytes(buf),
                content_type=ctype,
                redirects=len(chain) - 1,
                elapsed=__import__("time").perf_counter() - started,
                truncated=truncated,
                redirect_chain=chain,
            )

        raise FetchError("重定向处理异常")
    finally:
        if own_session:
            sess.close()


# --------------------------------------------------------------------------- #
# 固定 IP 建连（消除 DNS TOCTOU）
# --------------------------------------------------------------------------- #
class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """连接到固定 IP，但用域名做 SNI 与证书校验。"""

    def __init__(self, host, ip, port, timeout, context):
        super().__init__(host, port, timeout=timeout, context=context)
        self._pinned_ip = ip

    def connect(self):
        sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """明文 HTTP：连接固定 IP，Host 头仍为原始域名。"""

    def __init__(self, host, ip, port, timeout):
        super().__init__(host, port, timeout=timeout)
        self._pinned_ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)


def _pinned_request(url, *, timeout, max_bytes, headers, ip_check=None):
    """用固定 IP 发起一次请求，返回 (status, headers, body, truncated, final_url)。"""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    scheme = parts.scheme.lower()
    port = parts.port or (443 if scheme == "https" else 80)
    ips = resolve_validated_ips(host, port, ip_check=ip_check)
    ip = ips[0]

    path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
    hdrs = dict(headers)
    hdrs["Host"] = host if port in (80, 443) else f"{host}:{port}"

    if scheme == "https":
        ctx = ssl.create_default_context()
        conn = _PinnedHTTPSConnection(host, ip, port, timeout, ctx)
    else:
        conn = _PinnedHTTPConnection(host, ip, port, timeout)

    try:
        conn.request("GET", path, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read(max_bytes + 1)
        truncated = len(raw) > max_bytes
        if truncated:
            raw = raw[:max_bytes]
        return resp.status, dict(resp.getheaders()), raw, truncated, url
    finally:
        try:
            conn.close()
        except Exception:
            pass


def safe_fetch_pinned(url, *, timeout=None, max_bytes=None, max_redirects=None,
                      headers=None, resolver=validate_target, ip_check=None) -> FetchResult:
    """固定 IP 建连版本的安全抓取（每次重定向重新解析并校验）。"""
    timeout = timeout or config.FETCH_TIMEOUT
    read_timeout = timeout[1] if isinstance(timeout, tuple) else timeout
    max_bytes = max_bytes or config.FETCH_MAX_BYTES
    max_redirects = config.FETCH_MAX_REDIRECTS if max_redirects is None else max_redirects
    headers = headers or {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    import time
    started = time.perf_counter()
    current = url
    chain = [url]

    for hop in range(max_redirects + 1):
        resolver(current)
        status, resp_headers, body, truncated, _ = _pinned_request(
            current, timeout=read_timeout, max_bytes=max_bytes,
            headers=headers, ip_check=ip_check)

        location = resp_headers.get("Location") or resp_headers.get("location")
        if status in (301, 302, 303, 307, 308) and location:
            if hop >= max_redirects:
                raise FetchError(f"重定向次数超过 {max_redirects} 次")
            current = urljoin(current, location)
            chain.append(current)
            continue

        ctype = (resp_headers.get("Content-Type") or resp_headers.get("content-type") or "").lower()
        if not any(ctype.startswith(t) for t in config.FETCH_ALLOWED_CONTENT_TYPES):
            raise FetchError(f"不支持的响应类型：{ctype or '未知'}")

        return FetchResult(
            requested_url=url, final_url=current, status_code=status,
            content=body, content_type=ctype, redirects=len(chain) - 1,
            elapsed=time.perf_counter() - started, truncated=truncated,
            redirect_chain=chain,
        )

    raise FetchError("重定向处理异常")


def proxy_configured(url="https://example.com"):
    """判断当前环境是否配置了 HTTP(S) 代理（requests 会自动读取环境变量）。"""
    try:
        proxies = requests.utils.get_environ_proxies(url)
    except Exception:
        return False
    return bool(proxies)
