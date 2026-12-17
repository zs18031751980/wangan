"""推理链路测试：SSRF 拦截、输出结构、风险分级、解释。"""

import os

import pytest

import config
from fetcher import FetchResult

pytestmark = pytest.mark.skipif(
    not os.path.exists(config.MODEL_FILE),
    reason="需要先运行 python training.py 生成模型产物")


@pytest.fixture(scope="module")
def predictor():
    from predictor import Predictor
    return Predictor()


def test_blocks_internal_address(predictor):
    res = predictor.predict("http://127.0.0.1/admin")
    assert res.error and "禁止" in res.error
    assert res.risk_level == "uncertain"


def test_output_schema_on_static_page(predictor, monkeypatch):
    html = ("<html><head><title>Example</title></head><body>"
            + "<p>hello world</p>" * 40 +
            "<form><input type=text name=q></form></body></html>")

    def fake_fetch(url, **kwargs):
        return FetchResult(requested_url=url, final_url="https://example.com/home",
                           status_code=200, content=html.encode(),
                           content_type="text/html")

    monkeypatch.setattr("predictor.safe_fetch", fake_fetch)
    res = predictor.predict("https://example.com")

    assert res.error is None
    assert 0.0 <= res.probability <= 1.0
    assert res.risk_level in {"high", "low", "uncertain"}
    assert len(res.model_rows) == 7
    assert res.final_url == "https://example.com/home"
    assert isinstance(res.explanations, list)
    assert len(res.feature_values) == 67
    assert res.feature_values["has_form"] == 1
    assert res.feature_values["url_len"] > 0
    assert res.advice


def test_predictor_rejects_version_mismatch(tmp_path):
    import joblib
    from predictor import Predictor

    bundle = joblib.load(config.MODEL_FILE)
    bundle["meta"] = dict(bundle["meta"], feature_version="v0-outdated")
    bad = tmp_path / "bad.joblib"
    joblib.dump(bundle, bad)

    with pytest.raises(RuntimeError):
        Predictor(model_file=str(bad))
