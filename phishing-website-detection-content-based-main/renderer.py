"""按需动态渲染（Playwright，可选依赖）。

策略：静态页面优先用 requests（fetcher），只有页面"内容极少/明显是 JS 应用"时才启动浏览器。
浏览器侧同样做隔离与限制：
* 无头模式、禁用下载、禁止新窗口；
* 拦截图片/字体/媒体等非必要资源，降低带宽与内存；
* 拦截非 http(s) 请求，以及对内网地址的请求（防止浏览器内的 SSRF）；
* 总超时、页面大小上限。

未安装 Playwright 或其浏览器时，`is_available()` 返回 False，调用方自动退回静态抓取。
"""

from __future__ import annotations

from dataclasses import dataclass

MAX_HTML_BYTES = 2 * 1024 * 1024
BLOCKED_RESOURCE_TYPES = {"image", "media", "font", "stylesheet", "imageset"}


@dataclass
class RenderResult:
    html: str
    final_url: str


def is_available() -> bool:
    try:
        import playwright  # noqa: F401
        from playwright.sync_api import sync_playwright  # noqa: F401
        return True
    except Exception:
        return False


def render(url: str, *, timeout_ms=15000, max_bytes=MAX_HTML_BYTES):
    """渲染页面并返回 HTML；失败返回 None。"""
    try:
        from playwright.sync_api import sync_playwright
        from fetcher import validate_target
    except Exception:
        return None

    try:
        validate_target(url, resolve=True)
    except Exception:
        return None

    browser = None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            )
            context = browser.new_context(
                viewport={"width": 1280, "height": 800},
                java_script_enabled=True,
                accept_downloads=False,
                ignore_https_errors=False,
            )

            def _route(route):
                request = route.request
                try:
                    if request.resource_type in BLOCKED_RESOURCE_TYPES:
                        return route.abort()
                    if request.url.startswith(("http://", "https://")):
                        try:
                            validate_target(request.url, resolve=False)
                        except Exception:
                            return route.abort()
                        return route.continue_()
                    return route.abort()
                except Exception:
                    try:
                        return route.abort()
                    except Exception:
                        return None

            context.route("**/*", _route)
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=3000)
            except Exception:
                pass
            html = page.content()
            final_url = page.url
            context.close()

        if len(html.encode("utf-8", errors="ignore")) > max_bytes:
            html = html.encode("utf-8", errors="ignore")[:max_bytes].decode("utf-8", errors="ignore")
        return RenderResult(html=html, final_url=final_url)
    except Exception:
        return None
    finally:
        try:
            if browser is not None:
                browser.close()
        except Exception:
            pass
