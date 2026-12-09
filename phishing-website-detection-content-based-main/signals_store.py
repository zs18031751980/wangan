"""运行时信号存储：把每次检测的外部信号规范化落库，为后续训练积累数据。

为什么需要
----------
证书年龄、规则命中、重定向等信号在 2022 年的训练集里不存在，无法直接进模型。
把每次预测的"特征 + 信号 + 结论"保存下来，未来可用来训练元模型（需人工标注标签）。

存储
----
SQLite（默认 data/signals.db），表 signals：
    id, url, final_url, prob, url_prob, risk_level, basis,
    cert_age_days, platform_hosted, has_password, cross_domain_form, brand_mismatch,
    redirects, rule_reasons, created_at
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data", "signals.db")

_lock = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    final_url TEXT,
    prob REAL,
    url_prob REAL,
    risk_level TEXT,
    basis TEXT,
    cert_age_days INTEGER,
    platform_hosted INTEGER,
    has_password INTEGER,
    cross_domain_form INTEGER,
    brand_mismatch INTEGER,
    redirects INTEGER,
    rule_reasons TEXT,
    created_at REAL
);
CREATE INDEX IF NOT EXISTS idx_signals_url ON signals(url);
CREATE INDEX IF NOT EXISTS idx_signals_time ON signals(created_at);
"""


def _connect(db_path=None):
    path = db_path or DB_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def record(prediction, db_path=None):
    """保存一次预测的结构化信号。失败不影响主流程。"""
    try:
        sig = prediction.signals or {}
        with _lock:
            conn = _connect(db_path)
            try:
                conn.execute(
                    "INSERT INTO signals(url, final_url, prob, url_prob, risk_level, basis,"
                    " cert_age_days, platform_hosted, has_password, cross_domain_form,"
                    " brand_mismatch, redirects, rule_reasons, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (prediction.url, prediction.final_url,
                     _num(prediction.probability), _num(prediction.url_probability),
                     prediction.risk_level, prediction.basis,
                     prediction.cert_age_days,
                     int(bool(sig.get("platform_hosted"))), int(bool(sig.get("has_password"))),
                     int(bool(sig.get("cross_domain_form"))), int(bool(sig.get("brand_mismatch"))),
                     prediction.redirects,
                     json.dumps(prediction.rule_reasons, ensure_ascii=False),
                     time.time()))
                conn.commit()
                return True
            finally:
                conn.close()
    except Exception:
        return False


def _num(x):
    try:
        return float(x) if x == x else None
    except Exception:
        return None


def count(db_path=None):
    with _lock:
        conn = _connect(db_path)
        try:
            return conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
        finally:
            conn.close()


def export(db_path=None, limit=10000):
    with _lock:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM signals ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
