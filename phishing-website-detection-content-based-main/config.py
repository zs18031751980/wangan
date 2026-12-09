"""全局配置：路径、版本号、安全限制。

版本号用于模型/特征/阈值的兼容性校验：
* FEATURE_VERSION 变化 → 必须重新训练，旧模型不可用
* MODEL_VERSION / THRESHOLD_VERSION 写入 artifacts 元数据
"""

import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------- 数据 ----------------
DATA_LEGIT = os.path.join(BASE_DIR, "structured_data_legitimate.csv")
DATA_PHISH = os.path.join(BASE_DIR, "structured_data_phishing.csv")
DATA_AUGMENT = os.path.join(BASE_DIR, "augmented_legit.csv")
DATA_TRANCO = os.path.join(BASE_DIR, "tranco_list.csv")

ARTIFACT_DIR = os.path.join(BASE_DIR, "artifacts")
MODEL_FILE = os.path.join(ARTIFACT_DIR, "model.joblib")
META_FILE = os.path.join(ARTIFACT_DIR, "model_meta.json")

# ---------------- 版本 ----------------
SEED = 42
FEATURE_VERSION = "v7"      # 内容 43（修复 img/image）+ URL 24
MODEL_VERSION = "v7.0"
THRESHOLD_VERSION = "v7.0"

# ---------------- 采集安全限制 ----------------
FETCH_TIMEOUT = (5, 10)          # (连接, 读取) 秒
FETCH_MAX_BYTES = 2 * 1024 * 1024  # 2 MB
FETCH_MAX_REDIRECTS = 3
FETCH_ALLOWED_SCHEMES = ("http", "https")
FETCH_ALLOWED_PORTS = (None, 80, 443)

# 额外禁止的危险端口（即使将来放宽端口限制也不允许）
FETCH_BLOCKED_PORTS = {
    0, 21, 22, 23, 25, 53, 110, 111, 135, 137, 139, 143, 389, 445,
    512, 513, 514, 873, 1433, 1521, 2049, 2375, 3306, 3389, 5432,
    5900, 6379, 7001, 8009, 8080, 9200, 11211, 27017,
}

# 禁止访问的主机名后缀 / 关键字（DNS 解析前先做一次粗筛）
FETCH_BLOCKED_HOST_SUFFIXES = (
    ".local", ".localhost", ".internal", ".intranet", ".lan", ".home",
    ".corp", ".private", ".test", ".invalid", ".example",
)

# 允许的响应类型（只解析 HTML/XML）
FETCH_ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "application/xml", "text/xml")
