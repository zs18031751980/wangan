"""风险阈值与三档边界的**数据驱动**标定（替代写死的 0.25 / 0.65）。

输入：验证集（或训练集 OOF）的标签与校准后概率。
输出：
  * cost_threshold —— 在给定代价比（漏报代价 : 误报代价）下期望代价最小的阈值；
  * risk_high      —— 精确率首次达到目标值时对应的最低概率（高置信度告警边界）；
  * risk_low       —— 误报率不超过目标值时对应的最高概率（低风险边界）；
  * 边界处的精度/召回/误报率，便于在报告与界面上解释。

所有计算只使用传入的验证数据，测试集不参与。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np


@dataclass
class RiskPolicy:
    cost_threshold: float
    cost_fn: float
    cost_fp: float
    risk_high: float
    risk_low: float
    precision_at_high: float
    recall_at_high: float
    fpr_at_low: float
    recall_at_cost: float
    precision_at_cost: float

    def as_dict(self):
        return asdict(self)


def _metrics_at(y, p, t):
    pred = p >= t
    tp = int(((pred == 1) & (y == 1)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum())
    tn = int(((pred == 0) & (y == 0)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    fpr = fp / (fp + tn) if fp + tn else 0.0
    return precision, recall, fpr, (tp, fp, fn, tn)


def expected_cost(y, p, t, cost_fn=10.0, cost_fp=1.0):
    pred = p >= t
    fn = int(((pred == 0) & (y == 1)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    return fn * cost_fn + fp * cost_fp


def derive_policy(y, proba, *, cost_fn=10.0, cost_fp=1.0,
                  target_precision=0.95, target_fpr=0.05,
                  target_miss=0.05, grid=None) -> RiskPolicy:
    """推导三档边界（双阈值分位数法）。

    * risk_high = 钓鱼样本概率的 target_miss 分位数（约等于"漏检率 ≤ 5%"）
    * risk_low  = 合法样本概率的 (1-target_fpr) 分位数（约等于"误报率 ≤ 5%"）
    * cost_threshold = 期望代价最小的阈值（仅作参考，不直接用于分档）

    相比"precision 首次达标"的写法，分位数法不会出现上下界倒置，
    且误报率/漏检率有明确含义，便于按业务目标调整。
    """
    y = np.asarray(y).astype(int)
    p = np.asarray(proba, dtype=float)
    grid = np.unique(np.round(grid if grid is not None else np.arange(0.01, 1.0, 0.01), 4))

    # 1) 期望代价最小
    costs = [expected_cost(y, p, t, cost_fn, cost_fp) for t in grid]
    best_t = float(grid[int(np.argmin(costs))])
    prec_c, rec_c, _, _ = _metrics_at(y, p, best_t)

    # 2) 双阈值分位数：上界控制漏检率，下界控制误报率
    pos = p[y == 1]
    neg = p[y == 0]
    high = float(np.quantile(pos, target_miss)) if len(pos) else 0.65
    low = float(np.quantile(neg, 1 - target_fpr)) if len(neg) else 0.25
    if low > high:                     # 数据可分性差时退化为单点
        mid = float(np.clip((low + high) / 2, 0.01, 0.99))
        low = high = mid

    prec_h, rec_h, _, _ = _metrics_at(y, p, high)
    _, _, fpr_l, _ = _metrics_at(y, p, low)

    return RiskPolicy(
        cost_threshold=round(best_t, 4),
        cost_fn=float(cost_fn), cost_fp=float(cost_fp),
        risk_high=round(high, 4), risk_low=round(low, 4),
        precision_at_high=round(prec_h, 4), recall_at_high=round(rec_h, 4),
        fpr_at_low=round(fpr_l, 4),
        recall_at_cost=round(rec_c, 4), precision_at_cost=round(prec_c, 4),
    )


def classify(prob, policy: RiskPolicy | dict, default_high=0.65, default_low=0.25):
    """按策略给出 high / low / uncertain。"""
    if isinstance(policy, dict):
        high = float(policy.get("risk_high", default_high))
        low = float(policy.get("risk_low", default_low))
    elif policy is not None:
        high, low = policy.risk_high, policy.risk_low
    else:
        high, low = default_high, default_low
    if prob >= high:
        return "high"
    if prob <= low:
        return "low"
    return "uncertain"
