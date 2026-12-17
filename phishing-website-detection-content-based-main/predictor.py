"""在线推理：加载离线模型 → 安全采集 → 特征 → 概率校准 → 风险分级 → 解释。

设计
----
* **训练/预测分离**：只加载 artifacts/model.joblib，不在启动时训练；
* 采集统一走 `fetcher.safe_fetch`（SSRF 防护、证书校验、资源限制）；
* 内容过少（JS 页面）时按需调用 `renderer.render`，失败则退回仅 URL 模型；
* URL 特征基于**重定向后的最终 URL**，并单独报告重定向信息；
* 概率经 isotonic 校准后才对外展示，避免把 SVM 的分数当概率；
* 风险分三档：high / low / uncertain，不强行二分类。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import joblib
import numpy as np
import pandas as pd
from bs4 import BeautifulSoup

import json

import config
import domain_intel
import renderer
import risk_policy
import signals_store
from explain import top_features
from external_signals import cert_age_days
from feature_spec import ALL_FEATURE_NAMES, build_feature_frame
from fetcher import FetchError, safe_fetch
from risk_rules import page_signals, rule_check

RISK_HIGH = 0.65
RISK_LOW = 0.25

ADVICE = {
    "high": "请勿在此页面输入账号、密码、验证码或支付信息；建议关闭页面，通过官方 App 或手动输入官网地址访问。",
    "low": "未发现明显钓鱼特征。仍建议核对域名拼写，不要在陌生链接中输入敏感信息。",
    "uncertain": "证据不足，无法给出确定结论。请人工核对域名、证书与页面内容，谨慎输入任何凭据。",
}


@dataclass
class Prediction:
    url: str
    final_url: str = ""
    status_code: int = 0
    redirects: int = 0
    used_renderer: bool = False
    content_ok: bool = False
    basis: str = "full"                      # full / url_only
    probability: float = float("nan")        # 校准后的钓鱼概率（页面视角，用于展示）
    raw_score: float = float("nan")           # 未校准的集成分数（用于风险分档）
    url_probability: float = float("nan")    # 仅 URL 视角的校准概率
    risk_level: str = "uncertain"            # high / low / uncertain
    model_rows: list = field(default_factory=list)
    rule_reasons: list = field(default_factory=list)
    signals: dict = field(default_factory=dict)
    cert_age_days: int | None = None
    explanations: list = field(default_factory=list)
    explanation_method: str = ""
    feature_values: dict = field(default_factory=dict)  # 当前页面 67 维特征值（特征名 -> 数值）
    conflict: bool = False                   # 页面视角与域名视角冲突
    domain_intel: dict = field(default_factory=dict)
    error: str | None = None
    elapsed_ms: int = 0

    @property
    def advice(self):
        return ADVICE.get(self.risk_level, ADVICE["uncertain"])


class Predictor:
    """加载一次、复用多次的推理器。"""

    def __init__(self, model_file=config.MODEL_FILE):
        if not os.path.exists(model_file):
            raise FileNotFoundError(
                f"未找到模型文件 {model_file}，请先运行 `python training.py` 完成离线训练")
        bundle = joblib.load(model_file)
        self.models = bundle["models"]
        self.thresholds = bundle["thresholds"]
        self.calibrators = bundle["calibrators"]
        self.weights = bundle["ensemble_weights"]
        self.ensemble_threshold = bundle["ensemble_threshold"]
        self.ensemble_calibrator = bundle["ensemble_calibrator"]
        self.url_models = bundle.get("url_models", {})
        self.url_thresholds = bundle.get("url_thresholds", {})
        self.url_calibrators = bundle.get("url_calibrators", {})
        self.url_weights = bundle.get("url_weights", {})
        self.url_ensemble_threshold = bundle.get("url_ensemble_threshold", 0.5)
        self.url_ensemble_calibrator = bundle.get("url_ensemble_calibrator")
        self.meta = bundle.get("meta", {})
        self.reference = bundle.get("feature_reference", {})
        self.policy = bundle.get("risk_policy") or {}
        policy_path = os.path.join(config.ARTIFACT_DIR, "risk_policy.json")
        if os.path.exists(policy_path):
            try:
                with open(policy_path, encoding="utf-8") as f:
                    self.policy = json.load(f)
            except Exception:
                pass

        if self.meta.get("feature_version") != config.FEATURE_VERSION:
            raise RuntimeError(
                f"模型特征版本 {self.meta.get('feature_version')} 与代码 "
                f"{config.FEATURE_VERSION} 不一致，请重新训练")

        self.feature_names = bundle.get("feature_names", ALL_FEATURE_NAMES)
        if list(self.feature_names) != list(ALL_FEATURE_NAMES):
            raise RuntimeError("模型特征顺序与 feature_spec 不一致，请重新训练")

    # ------------------------------------------------------------------ #
    def _raw_probas(self, row_df):
        out = {}
        for abbr, model in self.models.items():
            if hasattr(model, "predict_proba"):
                out[abbr] = float(model.predict_proba(row_df)[0, 1])
            else:
                d = float(model.decision_function(row_df)[0])
                out[abbr] = float(1 / (1 + np.exp(-d)))
        return out

    def _calibrate(self, abbr, p):
        cal = self.calibrators.get(abbr)
        if cal is not None:
            return float(np.clip(cal.predict([p])[0], 0, 1))
        return float(p)

    def _ensemble(self, raw):
        z = sum(self.weights[a] * np.log(np.clip(raw[a], 1e-6, 1 - 1e-6) /
                                        (1 - np.clip(raw[a], 1e-6, 1 - 1e-6)))
                for a in self.weights)
        return float(1 / (1 + np.exp(-z)))

    @staticmethod
    def _content_ok(soup):
        text = soup.get_text(" ", strip=True)
        return not (len(text) < 200 and not soup.find_all(["form", "input", "table"]))

    def predict(self, url, *, allow_render=True, timeout=None) -> Prediction:
        import time
        started = time.perf_counter()

        target = url.strip()
        if not target:
            return Prediction(url=url, error="URL 为空")
        if not target.startswith(("http://", "https://")):
            target = "https://" + target

        result = Prediction(url=target)

        try:
            fetched = safe_fetch(target, timeout=timeout)
        except FetchError as exc:
            result.error = str(exc)
            result.elapsed_ms = int((time.perf_counter() - started) * 1000)
            return result

        result.final_url = fetched.final_url
        result.status_code = fetched.status_code
        result.redirects = fetched.redirects

        html, final_url = fetched.text, fetched.final_url
        soup = BeautifulSoup(html, "html.parser")
        content_ok = self._content_ok(soup)

        if not content_ok and allow_render and renderer.is_available():
            rendered = renderer.render(final_url)
            if rendered:
                soup = BeautifulSoup(rendered.html, "html.parser")
                final_url = rendered.final_url or final_url
                result.final_url = final_url
                result.used_renderer = True
                content_ok = True

        result.content_ok = content_ok

        # 特征：URL 部分使用重定向之后的最终 URL
        row = build_feature_frame(soup, final_url)
        row_values = row.iloc[0]
        result.feature_values = {
            name: float(row_values[name]) for name in ALL_FEATURE_NAMES
        }

        # 无论哪条路径，都计算"仅 URL 视角"的概率，用于交叉验证
        url_prob = float("nan")
        if self.url_models:
            from url_features import URL_FEATURE_NAMES
            row_url = row[URL_FEATURE_NAMES]
            raw_u = {}
            for abbr, m in self.url_models.items():
                if hasattr(m, "predict_proba"):
                    raw_u[abbr] = float(m.predict_proba(row_url)[0, 1])
                else:
                    d = float(m.decision_function(row_url)[0])
                    raw_u[abbr] = float(1 / (1 + np.exp(-d)))
            z = sum(self.url_weights[a] * np.log(np.clip(raw_u[a], 1e-6, 1 - 1e-6) /
                                                (1 - np.clip(raw_u[a], 1e-6, 1 - 1e-6)))
                    for a in self.url_weights)
            ens_u = float(1 / (1 + np.exp(-z)))
            url_prob = float(np.clip(self.url_ensemble_calibrator.predict([ens_u])[0], 0, 1)) \
                if self.url_ensemble_calibrator is not None else ens_u
        result.url_probability = url_prob

        if content_ok or not self.url_models:
            result.basis = "full"
            raw = self._raw_probas(row)
            calibrated = {a: self._calibrate(a, p) for a, p in raw.items()}
            ens_raw = self._ensemble(raw)
            prob = float(np.clip(self.ensemble_calibrator.predict([ens_raw])[0], 0, 1))
            thr_map = self.thresholds
        else:
            # 内容不可用：改用仅 URL 特征模型（避免把全零内容特征当钓鱼信号）
            result.basis = "url_only"
            from url_features import URL_FEATURE_NAMES
            row_url = row[URL_FEATURE_NAMES]
            raw = {}
            for abbr, m in self.url_models.items():
                if hasattr(m, "predict_proba"):
                    raw[abbr] = float(m.predict_proba(row_url)[0, 1])
                else:
                    d = float(m.decision_function(row_url)[0])
                    raw[abbr] = float(1 / (1 + np.exp(-d)))
            calibrated = {}
            for a, p in raw.items():
                cal = self.url_calibrators.get(a)
                calibrated[a] = float(np.clip(cal.predict([p])[0], 0, 1)) if cal else float(p)
            z = sum(self.url_weights[a] * np.log(np.clip(raw[a], 1e-6, 1-1e-6) /
                                                (1 - np.clip(raw[a], 1e-6, 1-1e-6)))
                    for a in self.url_weights)
            ens_raw = float(1 / (1 + np.exp(-z)))
            prob = float(np.clip(self.url_ensemble_calibrator.predict([ens_raw])[0], 0, 1)) \
                if self.url_ensemble_calibrator is not None else ens_raw
            thr_map = self.url_thresholds

        result.probability = prob

        # 页面视角与域名视角严重冲突时，降级为"不确定"，避免强行定性
        conflict = (result.basis == "full" and url_prob == url_prob
                    and abs(prob - url_prob) > 0.4)
        result.conflict = bool(conflict)

        result.raw_score = float(ens_raw)
        if conflict:
            result.risk_level = "uncertain"
        else:
            # 分档分数与阈值口径必须一致：
            # 外部标定的策略（score=calibrated）用校准概率；否则用未校准集成分数
            if (self.policy or {}).get("score") == "calibrated":
                score = prob
            else:
                score = float(ens_raw)
            result.risk_level = risk_policy.classify(score, self.policy or None,
                                                     default_high=RISK_HIGH,
                                                     default_low=RISK_LOW)

        result.model_rows = [
            {
                "模型": a,
                "原始分数": round(raw[a] * 100, 2),
                "校准概率(%)": round(calibrated[a] * 100, 2),
                "判定阈值(%)": round(thr_map.get(a, 0.5) * 100, 1),
                "判定": "钓鱼" if raw[a] >= thr_map.get(a, 0.5) else "合法",
            }
            for a in raw
        ]

        # 规则与外部信号
        try:
            signals = page_signals(soup, final_url)
            hit, reasons = rule_check(signals)
            result.signals = signals
            result.rule_reasons = reasons if hit else []
        except Exception:
            pass

        host = (urlsplit(final_url).hostname or "").lower()
        result.cert_age_days = cert_age_days(host)

        # 风险不确定时才调用域名情报（RDAP 多源 + 证书兜底），避免额外延迟
        if result.risk_level == "uncertain":
            try:
                domain = ".".join(host.split(".")[-2:]) if host else ""
                result.domain_intel = domain_intel.lookup(domain) if domain else {}
            except Exception:
                result.domain_intel = {}

        # 解释（只用 RF，避免开销）
        try:
            rf = self.models.get("RF")
            ref = None
            if self.reference:
                ref = [self.reference.get(n, 0.0) for n in ALL_FEATURE_NAMES]
            feats, method = top_features(rf, row.iloc[0].to_numpy(), ALL_FEATURE_NAMES,
                                        k=8, reference=ref)
            result.explanations = feats
            result.explanation_method = method
        except Exception:
            pass

        result.elapsed_ms = int((time.perf_counter() - started) * 1000)
        try:
            signals_store.record(result)
        except Exception:
            pass
        return result
