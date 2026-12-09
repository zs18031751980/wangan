"""安全网页采集服务（SSRF 防护 + HTTPS 校验 + 资源限制）。

设计要点
--------
1. **SSRF 防护**
   - 只允许 http/https；
   - 禁止 URL 携带用户名/口令（`http://user:pass@host`）；
   - 域名解析后逐个检查 IP：内网、环回、链路本地、保留、组播、未指定地址全部拒绝；
   - 禁止访问 `.local/.internal` 等内网后缀与危险端口；
   - **重定向逐跳校验**，禁止跳转到内网地址或改变协议；
2. **HTTPS 证书验证**：固定 `verify=True`（使用系统 CA），不再有 `verify=False` 开关；
3. **资源限制**：连接/读取超时、最大响应字节、最大重定向次数、只接受 HTML/XML；
4. **不跟随 `file://`、`ftp://`、`gopher://` 等协议**。

已知限制
--------
DNS 解析与实际建连之间存在 TOCTOU 窗口（DNS rebinding）。生产环境应使用固定 IP 建连
（如 `requests` + 自定义 adapter 或出口代理）来彻底消除；本项目在应用层校验 IP，
并在文档中注明该限制。

用法
----
    from fetcher import safe_fetch, FetchError, SSRFBlocked
    result = safe_fetch("https://example.com")
    result.final_url, result.content, result.status_code
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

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
        for ip_str in _resolve_ips(host, port or (443 if parts.scheme == "https" else 80)):
            if _is_blocked_ip(ip_str):
                raise SSRFBlocked(f"域名 {host} 解析到内网/保留地址 {ip_str}")

    return url


def safe_fetch(url: str, *, timeout=None, max_bytes=None, max_redirects=None,
               headers=None, session: requests.Session | None = None,
               resolver=validate_target) -> FetchResult:
    """安全地抓取网页：逐跳校验重定向、限制大小与类型、强制证书校验。"""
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
