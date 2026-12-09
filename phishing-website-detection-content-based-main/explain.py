"""模型解释：优先使用 SHAP，缺失时退回基于特征重要性的近似解释。

说明
----
* 只对树模型（随机森林）计算，避免对每个模型都做昂贵解释；
* SHAP 不可用（未安装 / 版本不兼容 / 非树模型）时，退化为
  `feature_importances_ × |当前值 - 参考中位数|` 的近似贡献；
* 返回 (特征名, 贡献值, 当前值) 列表，按 |贡献| 降序。
"""

from __future__ import annotations

import numpy as np

_EXPLAINER_CACHE = {}


def _shap_values(model, row, feature_names):
    import shap

    key = id(model)
    explainer = _EXPLAINER_CACHE.get(key)
    if explainer is None:
        explainer = shap.TreeExplainer(model)
        _EXPLAINER_CACHE[key] = explainer

    values = explainer.shap_values(row)
    if isinstance(values, list):          # 旧版 SHAP：每个类别一个数组
        values = values[-1]
    values = np.asarray(values)
    if values.ndim == 2:                  # (n_samples, n_features)
        values = values[0]
    return values


def top_features(model, row, feature_names, k=8, reference=None):
    """返回贡献最大的 k 个特征：[(name, contribution, value), ...]。"""
    values = np.asarray(row, dtype=float).reshape(-1)
    try:
        contrib = _shap_values(model, values.reshape(1, -1), feature_names)
        method = "shap"
    except Exception:
        try:
            imp = np.asarray(model.feature_importances_, dtype=float)
        except Exception:
            return [], "unavailable"
        if reference is not None:
            ref = np.asarray(reference, dtype=float)
            deviation = np.abs(values - ref)
        else:
            deviation = np.ones_like(values)
        contrib = imp * deviation
        method = "importance"

    order = np.argsort(-np.abs(contrib))[:k]
    result = [(feature_names[i], float(contrib[i]), float(values[i])) for i in order]
    return result, method
