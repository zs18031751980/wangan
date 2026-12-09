"""用"近期真实样本"标定风险阈值（替代经验值 0.25/0.65）。

为什么不能在训练集上标定
------------------------
2022 训练集上模型几乎全对，校准后概率高度两极，代价最优阈值会塌缩到 0.01，
三档边界重合，失去意义。近期实时样本（钓鱼 + 2026 合法站点）分布更分散，才适合标定。

输入 CSV 需包含：
    label        取值为 phishing / legit（或 1 / 0）
    probability  校准后的钓鱼概率

输出：artifacts/risk_policy.json
    {cost_threshold, risk_high, risk_low, precision_at_high, recall_at_high,
     fpr_at_low, score: 'calibrated', source, n, derived_at}

注意：用于标定的数据不能同时用于最终性能汇报；脚本会打印提示。
"""

from __future__ import annotations

import argparse
import json
import os
import time

import pandas as pd

import config
from risk_policy import derive_policy

DEFAULT_OUT = os.path.join(config.ARTIFACT_DIR, "risk_policy.json")


def _labels(series):
    mapping = {"phishing": 1, "phish": 1, "1": 1, 1: 1,
               "legit": 0, "legitimate": 0, "0": 0, 0: 0}
    return series.map(lambda v: mapping.get(v, mapping.get(str(v).lower()))).astype(int)


def build_policy(df, *, cost_fn=10.0, cost_fp=1.0, target_precision=0.95,
                 target_fpr=0.05, target_miss=0.05, min_band=0.1):
    data = df.dropna(subset=["probability"]).copy()
    y = _labels(data["label"])
    p = data["probability"].astype(float)
    pol = derive_policy(y, p, cost_fn=cost_fn, cost_fp=cost_fp,
                        target_precision=target_precision, target_fpr=target_fpr,
                        target_miss=target_miss)
    degenerate = (pol.risk_high - pol.risk_low) < min_band
    if degenerate:
        pol.risk_low, pol.risk_high = 0.25, 0.65
    out = pol.as_dict()
    out.update({
        "score": "calibrated",
        "source": "recent_labeled_samples",
        "n": int(len(data)),
        "degenerate": bool(degenerate),
        "derived_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "warning": "该数据集不应再用于同一轮的性能汇报",
    })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=os.path.join(config.BASE_DIR, "results", "live_eval.csv"))
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--cost-fn", type=float, default=10.0)
    ap.add_argument("--cost-fp", type=float, default=1.0)
    args = ap.parse_args()

    df = pd.read_csv(args.input)
    policy = build_policy(df, cost_fn=args.cost_fn, cost_fp=args.cost_fp)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(policy, f, ensure_ascii=False, indent=2)

    print(json.dumps(policy, ensure_ascii=False, indent=2))
    print(f"\n已写入 {args.out}")
    print("提示：该样本请勿再用于同一轮最终性能汇报，需另取新样本评估。")


if __name__ == "__main__":
    main()
