"""风险策略、域名情报、信号落库与解释器测试。"""

import numpy as np
import pytest
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import GaussianNB

import domain_intel
import explain
import risk_policy
import signals_store
from predictor import Prediction


# ---------------- 风险策略 ----------------

def _synthetic():
    rng = np.random.RandomState(0)
    y = rng.randint(0, 2, 400)
    p = np.clip(0.15 * y + rng.normal(0.35, 0.2, 400), 0, 1)
    return y, p


def test_policy_bounds_are_ordered():
    y, p = _synthetic()
    pol = risk_policy.derive_policy(y, p, target_precision=0.9, target_fpr=0.05)
    assert 0 < pol.risk_low <= pol.risk_high < 1
    assert 0 <= pol.precision_at_high <= 1


def test_cost_threshold_moves_with_cost_ratio():
    y, p = _synthetic()
    cheap_fn = risk_policy.derive_policy(y, p, cost_fn=1, cost_fp=1)
    dear_fn = risk_policy.derive_policy(y, p, cost_fn=50, cost_fp=1)
    # 漏报更贵时，应更倾向于判为钓鱼（阈值不高于前者）
    assert dear_fn.cost_threshold <= cheap_fn.cost_threshold


def test_classify_three_levels():
    pol = {"risk_high": 0.8, "risk_low": 0.2}
    assert risk_policy.classify(0.9, pol) == "high"
    assert risk_policy.classify(0.5, pol) == "uncertain"
    assert risk_policy.classify(0.1, pol) == "low"
    assert risk_policy.classify(0.9, None) == "high"      # 默认策略


# ---------------- 域名情报 ----------------

class FakeResp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def json(self):
        return self._payload


def test_rdap_verisign_source(monkeypatch):
    domain_intel.clear_cache()

    def fake_get(url, **kwargs):
        assert "verisign" in url
        return FakeResp(200, {"events": [
            {"eventAction": "registration", "eventDate": "2010-01-01T00:00:00Z"}]})

    monkeypatch.setattr(domain_intel.requests, "get", fake_get)
    res = domain_intel.lookup("example.com")
    assert res["registration_days"] > 3650
    assert res["source"] == "rdap.verisign.com"


def test_rdap_falls_back_to_cert(monkeypatch):
    domain_intel.clear_cache()
    monkeypatch.setattr(domain_intel.requests, "get", lambda *a, **k: FakeResp(404))
    monkeypatch.setattr(domain_intel, "cert_age_days", lambda d: 42)
    res = domain_intel.lookup("unknown.example")
    assert res["registration_days"] is None
    assert res["cert_age_days"] == 42
    assert res["source"] == "cert_fallback"


# ---------------- 信号落库 ----------------

def test_signals_store_roundtrip(tmp_path):
    db = str(tmp_path / "s.db")
    pred = Prediction(url="https://a.example", final_url="https://a.example",
                      probability=0.8, url_probability=0.7, risk_level="high",
                      basis="full", cert_age_days=5, redirects=1,
                      rule_reasons=["平台托管"],
                      signals={"platform_hosted": 1, "has_password": 1,
                               "cross_domain_form": 0, "brand_mismatch": 1})
    assert signals_store.record(pred, db_path=db) is True
    assert signals_store.count(db_path=db) == 1
    row = signals_store.export(db_path=db)[0]
    assert row["platform_hosted"] == 1 and row["cert_age_days"] == 5


# ---------------- 解释器 ----------------

def test_linear_model_uses_coefficients():
    X = np.random.RandomState(0).rand(60, 5)
    y = (X[:, 0] > 0.5).astype(int)
    model = LogisticRegression().fit(X, y)
    feats, method = explain.top_features(model, X[0], [f"f{i}" for i in range(5)], k=3)
    assert method == "linear"
    assert len(feats) == 3
    assert all(isinstance(c, float) for _, c, _ in feats)


def test_naive_bayes_uses_log_prob():
    X = np.random.RandomState(0).rand(60, 4)
    y = (X[:, 1] > 0.5).astype(int)
    model = GaussianNB().fit(X, y)
    feats, method = explain.top_features(model, X[0], [f"f{i}" for i in range(4)], k=2)
    assert method in ("gaussian_nb", "logprob", "shap")
    assert len(feats) == 2
