"""用户反馈与人工审核队列（SQLite）。

用途
----
1. 收集误报 / 漏报：仅存 URL、模型结论、用户给出的标签与备注，不存页面内容；
2. 人工审核队列：待审核 / 已确认 / 已驳回；
3. 导出已确认样本，供下一轮数据集扩充与重训（不直接进入训练集，需人工确认）。

设计上刻意保持简单：单文件 SQLite + 线程锁，便于随项目迁移。
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data", "feedback.db")

_lock = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    predicted TEXT,
    probability REAL,
    user_label INTEGER,           -- 1=钓鱼 0=合法
    comment TEXT,
    status TEXT DEFAULT 'pending',-- pending / confirmed / rejected
    created_at REAL,
    reviewed_at REAL
);
CREATE INDEX IF NOT EXISTS idx_feedback_status ON feedback(status);
"""


def _connect(db_path=None):
    path = db_path or DB_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def add_feedback(url, predicted=None, probability=None, user_label=None,
                 comment=None, db_path=None):
    with _lock:
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                "INSERT INTO feedback(url, predicted, probability, user_label, comment, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (url, predicted, probability, user_label, comment, time.time()))
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def list_feedback(status=None, limit=100, db_path=None):
    with _lock:
        conn = _connect(db_path)
        try:
            sql = "SELECT * FROM feedback"
            args = []
            if status:
                sql += " WHERE status = ?"
                args.append(status)
            sql += " ORDER BY id DESC LIMIT ?"
            args.append(limit)
            return [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()


def review(feedback_id, status, db_path=None):
    if status not in ("confirmed", "rejected", "pending"):
        raise ValueError("status 只能是 confirmed / rejected / pending")
    with _lock:
        conn = _connect(db_path)
        try:
            conn.execute("UPDATE feedback SET status=?, reviewed_at=? WHERE id=?",
                         (status, time.time(), feedback_id))
            conn.commit()
            return conn.total_changes > 0
        finally:
            conn.close()


def export_confirmed(db_path=None):
    """导出已确认样本（URL + 标签），供人工合并进训练集。"""
    rows = list_feedback(status="confirmed", limit=100000, db_path=db_path)
    return [{"url": r["url"], "label": r["user_label"]} for r in rows if r["user_label"] in (0, 1)]


def stats(db_path=None):
    with _lock:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS n FROM feedback GROUP BY status").fetchall()
            return {r["status"]: r["n"] for r in rows}
        finally:
            conn.close()
