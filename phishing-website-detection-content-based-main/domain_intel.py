"""域名情报：注册年龄（RDAP）多源回退 + 证书年龄兜底。

背景
----
之前的实现只依赖 `rdap.org`，在当前网络下返回代理错误/404，导致域名年龄不可用。
这里按 TLD 选择注册局 RDAP，并保留多级回退：

1. `.com` / `.net` → Verisign RDAP
2. 其他 TLD → `rdap.org` 引导（可能失败）
3. `.cn` → CNNIC RDAP（可用性随网络变化）
4. 全部失败 → 用 TLS 证书签发年龄作为"站点存续时间"的弱代理

结果带缓存，避免重复查询；调用方应只在必要时（例如风险不确定）触发。
"""

from __future__ import annotations

import datetime
import threading
import time

import requests

from external_signals import cert_age_days

_CACHE = {}
_CACHE_TTL = 6 * 3600
_lock = threading.Lock()

TIMEOUT = 5


def _cached(key):
    with _lock:
        item = _CACHE.get(key)
        if item and item[1] > time.time():
            return item[0]
    return None


def _store(key, value):
    with _lock:
        _CACHE[key] = (value, time.time() + _CACHE_TTL)


def _rdap_endpoints(domain):
    tld = domain.rsplit(".", 1)[-1].lower()
    if tld in ("com", "net"):
        return [f"https://rdap.verisign.com/{tld}/v1/domain/{domain}"]
    if tld == "cn":
        return [f"https://rdap.cnnic.cn/domain/{domain}",
                f"https://rdap.org/domain/{domain}"]
    return [f"https://rdap.org/domain/{domain}"]


def _parse_registration(payload):
    for event in payload.get("events", []) or []:
        if (event.get("eventAction") or "").lower() == "registration":
            raw = event.get("eventDate")
            if not raw:
                continue
            try:
                dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                continue
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return max((datetime.datetime.now(datetime.timezone.utc) - dt).days, 0)
    return None


def lookup(domain, *, timeout=TIMEOUT):
    """返回 {registration_days, source}，失败时 registration_days 为 None。"""
    domain = (domain or "").strip().lower().rstrip(".")
    if not domain:
        return {"registration_days": None, "source": "invalid"}

    cached = _cached(domain)
    if cached is not None:
        return cached

    for url in _rdap_endpoints(domain):
        try:
            resp = requests.get(url, timeout=timeout,
                                headers={"Accept": "application/rdap+json"})
            if resp.status_code != 200:
                continue
            days = _parse_registration(resp.json())
            if days is not None:
                result = {"registration_days": days, "source": url.split("/")[2]}
                _store(domain, result)
                return result
        except Exception:
            continue

    cert_days = cert_age_days(domain)
    result = {
        "registration_days": None,
        "cert_age_days": cert_days,
        "source": "cert_fallback" if cert_days is not None else "unavailable",
    }
    _store(domain, result)
    return result


def clear_cache():
    with _lock:
        _CACHE.clear()
