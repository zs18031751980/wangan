"""浏览器沙箱：用 Docker 隔离 Playwright，并限制 CPU / 内存 / 进程 / 时间。

设计
----
* 默认镜像 `mcr.microsoft.com/playwright/python:v1.56.0-jammy`（与项目 Playwright 版本一致）；
* 容器参数：只读根文件系统、`/tmp` 用 tmpfs、非 root 用户、限制 CPU/内存/PID、
  `--cap-drop ALL`、`--security-opt no-new-privileges`、可配置网络；
* 渲染脚本输出 JSON 头 + HTML，父进程只解析 stdout，不执行容器内任何代码；
* 未安装 Docker 或守护进程不可用时返回 None，由调用方降级为进程内渲染。

说明：本机（CI/沙箱）通常没有 Docker 守护进程，因此这里提供完整的命令构造与
调用封装，并用单元测试校验参数（不依赖真实 Docker）。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass

DEFAULT_IMAGE = "mcr.microsoft.com/playwright/python:v1.56.0-jammy"

# 容器内执行的渲染脚本（输出一行 JSON 头 + HTML）
_RENDER_SCRIPT = r"""
import json, sys
from playwright.sync_api import sync_playwright

url = sys.argv[1]
timeout = int(sys.argv[2])
html = ""
final_url = url
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        page = ctx.new_page()
        page.route("**/*", lambda r: r.abort() if r.request.resource_type in
                   {"image", "media", "font", "stylesheet"} else r.continue_())
        page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        html = page.content()
        final_url = page.url
        ctx.close()
        browser.close()
except Exception as exc:
    print(json.dumps({"error": str(exc)}))
    sys.exit(0)

sys.stdout.write(json.dumps({"final_url": final_url, "length": len(html)}) + "\n")
sys.stdout.write(html)
"""


@dataclass
class SandboxConfig:
    image: str = DEFAULT_IMAGE
    cpus: str = "1.0"
    memory: str = "512m"
    pids_limit: int = 128
    network: str = "bridge"        # 生产环境建议使用带出口过滤的专用网络
    timeout: int = 30
    tmpfs_size: str = "64m"


def docker_available() -> bool:
    """Docker 命令存在且守护进程可用。"""
    if not shutil.which("docker"):
        return False
    try:
        out = subprocess.run(["docker", "info"], capture_output=True, timeout=5)
        return out.returncode == 0
    except Exception:
        return False


def build_command(url: str, cfg: SandboxConfig | None = None) -> list[str]:
    """构造 docker run 命令（纯函数，便于测试）。"""
    cfg = cfg or SandboxConfig()
    return [
        "docker", "run", "--rm",
        f"--cpus={cfg.cpus}",
        f"--memory={cfg.memory}",
        f"--pids-limit={cfg.pids_limit}",
        "--read-only",
        f"--tmpfs=/tmp:rw,noexec,nosuid,size={cfg.tmpfs_size}",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=1000:1000",
        f"--network={cfg.network}",
        cfg.image,
        "python", "-c", _RENDER_SCRIPT, url, str(cfg.timeout * 1000),
    ]


def render_in_docker(url: str, cfg: SandboxConfig | None = None,
                     max_bytes: int = 2 * 1024 * 1024):
    """在容器中渲染页面；Docker 不可用或失败时返回 None。"""
    if not docker_available():
        return None
    cfg = cfg or SandboxConfig()
    try:
        proc = subprocess.run(build_command(url, cfg), capture_output=True,
                              timeout=cfg.timeout + 10)
    except Exception:
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    raw = proc.stdout[:max_bytes + 512]
    header, _, html = raw.partition(b"\n")
    try:
        meta = json.loads(header.decode("utf-8", errors="ignore"))
    except Exception:
        return None
    if "error" in meta:
        return None
    return {
        "html": html[:max_bytes].decode("utf-8", errors="ignore"),
        "final_url": meta.get("final_url") or url,
        "isolated": True,
    }
