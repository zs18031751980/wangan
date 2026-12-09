"""服务治理测试：限流、缓存、队列、检测服务、健康检查。"""

import threading
import time

import pytest

from predictor import Prediction
from service import (DetectionService, QueueFull, TaskQueue, TokenBucket,
                     TTLCache)


class FakePredictor:
    meta = {"model_version": "test-1.0"}

    def __init__(self):
        self.calls = 0

    def predict(self, url, allow_render=True):
        self.calls += 1
        if "127.0.0.1" in url or "10.0.0.1" in url:
            return Prediction(url=url, error="禁止访问环回地址：127.0.0.1")
        high = "phish" in url
        return Prediction(url=url, final_url=url, probability=0.9 if high else 0.05,
                          risk_level="high" if high else "low", basis="full",
                          elapsed_ms=1)


# ---------------- 令牌桶 ----------------

def test_token_bucket_burst_then_deny():
    bucket = TokenBucket(rate_per_sec=1, burst=2)
    assert bucket.allow("a") and bucket.allow("a")
    assert bucket.allow("a") is False
    assert bucket.allow("b") is True          # 不同 key 独立


def test_token_bucket_refill():
    bucket = TokenBucket(rate_per_sec=50, burst=1)
    assert bucket.allow("a")
    time.sleep(0.05)                           # 约 2.5 个令牌
    assert bucket.allow("a")


# ---------------- 缓存 ----------------

def test_ttl_cache_hit_and_expire():
    cache = TTLCache(ttl=0.05, maxsize=2)
    cache.set("k", "v")
    assert cache.get("k") == "v"
    time.sleep(0.08)
    assert cache.get("k") is None


def test_ttl_cache_eviction():
    cache = TTLCache(ttl=60, maxsize=2)
    cache.set("a", 1); cache.set("b", 2); cache.set("c", 3)
    assert cache.stats()["size"] == 2
    assert cache.get("a") is None


# ---------------- 队列 ----------------

def test_task_queue_executes():
    q = TaskQueue(workers=2, max_queue=4)
    tid = q.submit(lambda x: x * 2, 21)
    for _ in range(50):
        task = q.get(tid)
        if task["status"] == "done":
            break
        time.sleep(0.02)
    assert task["status"] == "done" and task["result"] == 42


def test_task_queue_bounded():
    q = TaskQueue(workers=1, max_queue=1)
    blocker = threading.Event()
    q.submit(blocker.wait, 5)                  # 占住唯一的工作线程
    time.sleep(0.05)
    q.submit(lambda: None)                     # 占满队列
    with pytest.raises(QueueFull):
        q.submit(lambda: None)
    blocker.set()


# ---------------- 检测服务 ----------------

def test_detection_service_cache_and_metrics():
    fake = FakePredictor()
    svc = DetectionService(predictor=fake, cache_ttl=60, rate_per_sec=100, burst=100)

    status, body = svc.analyze("https://phish.example/a", client_id="c1")
    assert status == 200 and body["risk_level"] == "high" and body["cached"] is False
    assert fake.calls == 1

    status, body2 = svc.analyze("https://phish.example/a", client_id="c1")
    assert status == 200 and body2["cached"] is True
    assert fake.calls == 1                     # 命中缓存，不再推理

    health = svc.health()
    assert health["status"] == "ok"
    assert health["counters"]["cache_hits"] == 1


def test_detection_service_rate_limit():
    svc = DetectionService(predictor=FakePredictor(), rate_per_sec=0.001, burst=1)
    assert svc.analyze("https://a.example", client_id="c")[0] == 200
    status, body = svc.analyze("https://b.example", client_id="c")
    assert status == 429 and "retry_after" in body


def test_detection_service_error_payload():
    svc = DetectionService(predictor=FakePredictor())
    status, body = svc.analyze("http://127.0.0.1/admin", client_id="c")
    assert status == 400 and "禁止访问" in body["error"]


def test_detection_service_async():
    svc = DetectionService(predictor=FakePredictor())
    tid = svc.submit("https://phish.example/x", client_id="c")
    assert tid
    for _ in range(100):
        task = svc.task(tid)
        if task and task["status"] == "done":
            break
        time.sleep(0.02)
    assert task["status"] == "done"
    assert task["result"]["risk_level"] == "high"
