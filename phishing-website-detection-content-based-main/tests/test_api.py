"""API 测试：健康检查、同步/异步检测、限流、缓存、反馈。"""

import time

import pytest
from fastapi.testclient import TestClient

import api
import feedback
from predictor import Prediction
from service import DetectionService


class FakePredictor:
    meta = {"model_version": "test-1.0"}

    def __init__(self):
        self.calls = 0

    def predict(self, url, allow_render=True):
        self.calls += 1
        if "127.0.0.1" in url:
            return Prediction(url=url, error="禁止访问环回地址：127.0.0.1")
        high = "phish" in url
        return Prediction(url=url, final_url=url, probability=0.9 if high else 0.05,
                          risk_level="high" if high else "low", basis="full",
                          cert_age_days=10, elapsed_ms=1)


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(feedback, "DB_PATH", str(tmp_path / "fb.db"))
    api.app.state.service = DetectionService(predictor=FakePredictor(),
                                             rate_per_sec=100, burst=100)
    return TestClient(api.app)


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_predict_ok_and_cache_header(client):
    r1 = client.post("/predict", json={"url": "https://phish.example/a"})
    assert r1.status_code == 200
    assert r1.json()["risk_level"] == "high"
    assert r1.headers["X-Cache"] == "MISS"

    r2 = client.post("/predict", json={"url": "https://phish.example/a"})
    assert r2.status_code == 200 and r2.headers["X-Cache"] == "HIT"


def test_predict_internal_address(client):
    r = client.post("/predict", json={"url": "http://127.0.0.1/admin"})
    assert r.status_code == 400
    assert "禁止访问" in r.json()["error"]


def test_predict_validation(client):
    assert client.post("/predict", json={"url": ""}).status_code == 422
    assert client.post("/predict", json={"url": "x" * 3000}).status_code == 422


def test_rate_limit(client):
    client.app.state.service.limiter = __import__("service").TokenBucket(rate_per_sec=0.001, burst=1)
    assert client.post("/predict", json={"url": "https://a.example"}).status_code == 200
    r = client.post("/predict", json={"url": "https://b.example"})
    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_scan_async_flow(client):
    r = client.post("/scan", json={"url": "https://phish.example/async"})
    assert r.status_code == 202
    task_id = r.json()["task_id"]

    for _ in range(100):
        res = client.get(f"/scan/{task_id}")
        if res.json().get("status") == "done":
            break
        time.sleep(0.02)
    assert res.json()["status"] == "done"
    assert res.json()["result"]["risk_level"] == "high"


def test_scan_not_found(client):
    assert client.get("/scan/not-exist").status_code == 404


def test_feedback(client):
    r = client.post("/feedback", json={
        "url": "https://example.com", "predicted": "low", "probability": 0.1,
        "user_label": 1, "comment": "其实是钓鱼站"})
    assert r.status_code == 201
    fid = r.json()["feedback_id"]
    assert fid > 0
    assert feedback.stats()["pending"] == 1
    assert feedback.review(fid, "confirmed")
    assert len(feedback.export_confirmed()) == 1
