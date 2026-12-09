"""模型解释：树模型用 SHAP，线性模型用系数，朴素贝叶斯用对数概率差，其余退回重要性。

统一返回 [(特征名, 贡献, 当前值), ...]，供界面展示"为什么判为钓鱼"。
"""

from __future__ import annotations

import numpy as np

_EXPLAINER_CACHE = {}


def _shap(model, row):
    import shap
    explainer = _EXPLAINER_CACHE.get(id(model))
    if explainer is None:
        explainer = shap.TreeExplainer(model)
        _EXPLAINER_CACHE[id(model)] = explainer
    values = explainer.shap_values(np.asarray(row, dtype=float).reshape(1, -1))
    if isinstance(values, list):
        values = values[-1]
    values = np.asarray(values)
    if values.ndim == 3:          # (1, n_features, n_classes)，取正类
        values = values[0, :, -1]
    elif values.ndim == 2:        # (1, n_features)
        values = values[0]
    return values


def contributions(model, row, reference=None):
    """返回 (贡献数组, 方法名)。"""
    values = np.asarray(row, dtype=float).reshape(-1)
    ref = np.asarray(reference, dtype=float) if reference is not None else np.zeros_like(values)

    try:
        return _shap(model, values), "shap"
    except Exception:
        pass

    coef = getattr(model, "coef_", None)
    if coef is not None:
        coef = np.asarray(coef, dtype=float)
        if coef.ndim > 1:
            coef = coef[-1]
        return coef * (values - ref), "linear"

    log_prob = getattr(model, "feature_log_prob_", None)
    if log_prob is not None:
        lp = np.asarray(log_prob, dtype=float)
        if lp.shape[0] == 2:
            return (lp[1] - lp[0]) * values, "logprob"

    theta = getattr(model, "theta_", None)
    var = getattr(model, "var_", None)
    if theta is not None and var is not None:
        theta = np.asarray(theta, dtype=float)
        var = np.asarray(var, dtype=float)
        if theta.shape[0] == 2:
            # 高斯朴素贝叶斯：逐特征的对数似然比贡献
            llr = (-0.5 * np.log(2 * np.pi * var[1]) - (values - theta[1]) ** 2 / (2 * var[1])
                   + 0.5 * np.log(2 * np.pi * var[0]) + (values - theta[0]) ** 2 / (2 * var[0]))
            return llr, "gaussian_nb"

    imp = getattr(model, "feature_importances_", None)
    if imp is not None:
        return np.asarray(imp, dtype=float) * np.abs(values - ref), "importance"

    return np.zeros_like(values), "unavailable"


def top_features(model, row, feature_names, k=8, reference=None):
    contrib, method = contributions(model, row, reference)
    order = np.argsort(-np.abs(contrib))[:k]
    values = np.asarray(row, dtype=float).reshape(-1)
    return [(feature_names[i], float(contrib[i]), float(values[i])) for i in order], method
