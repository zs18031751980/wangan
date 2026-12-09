"""v1 原版 vs v8 当前版本：同一测试集上的公平对比。

对比设计
--------
* 两边使用**完全相同的数据行、相同的按域名划分**（GroupShuffleSplit, seed=42），
  测试集域名与训练集零重叠；
* V1 原版：43 个原始内容特征（含未修复的 `<image>` 口径），随机森林，阈值固定 0.5；
* V1+阈值：同样的 V1 特征，但阈值在训练集 OOF 上选择（用于区分"阈值"与"特征"的贡献）；
* V8 当前：67 维特征（修复 + URL 特征 + 增强样本）、集成模型、概率校准、数据驱动分档。

输出：results/compare_v1_v8.csv
"""

from __future__ import annotations

import os

import json

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupKFold, GroupShuffleSplit

import config
from dataset import load_dataset
from feature_spec import CONTENT_FEATURE_NAMES
from training import best_threshold, full_metrics, logit, proba_of

OUT = os.path.join(config.BASE_DIR, "results", "compare_v1_v8.csv")


def split_indices(df):
    from dataset import host_of
    from risk_rules import registrable_domain

    groups = df["URL"].map(lambda u: registrable_domain(host_of(u)))
    splitter = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=config.SEED)
    train_idx, test_idx = next(splitter.split(df, df["label"], groups))
    return train_idx, test_idx, groups


def train_v1(df_raw, train_idx, test_idx):
    """V1：43 个原始内容特征 + RF + 固定 0.5 阈值。"""
    X = df_raw[CONTENT_FEATURE_NAMES]
    y = df_raw["label"].astype(int)

    X_tr, X_te = X.iloc[train_idx], X.iloc[test_idx]
    y_tr, y_te = y.iloc[train_idx], y.iloc[test_idx]

    model = RandomForestClassifier(n_estimators=60, random_state=config.SEED, n_jobs=-1)
    model.fit(X_tr, y_tr)
    proba_te = model.predict_proba(X_te)[:, 1]

    # 训练集内部 OOF，用于"仅换阈值"的对照
    gkf = GroupKFold(n_splits=5)
    groups = df_raw["URL"].map(lambda u: __import__("dataset").host_of(u)).map(
        lambda h: __import__("risk_rules").registrable_domain(h))
    oof = np.zeros(len(X_tr))
    for tr, va in gkf.split(X_tr, y_tr, groups.iloc[train_idx]):
        m = RandomForestClassifier(n_estimators=60, random_state=config.SEED, n_jobs=-1)
        m.fit(X_tr.iloc[tr], y_tr.iloc[tr])
        oof[va] = m.predict_proba(X_tr.iloc[va])[:, 1]
    tuned_thr, _ = best_threshold(y_tr, oof)

    return {
        "V1 原版(0.5 阈值)": full_metrics(y_te, proba_te, 0.5),
        f"V1+最优阈值({tuned_thr:.2f})": full_metrics(y_te, proba_te, tuned_thr),
    }


def eval_v8(df_fixed, test_idx):
    """V8：加载离线产物，在同一个测试集上评估。"""
    bundle = joblib.load(config.MODEL_FILE)
    X = df_fixed[bundle["feature_names"]]
    y = df_fixed["label"].astype(int)
    X_te, y_te = X.iloc[test_idx], y.iloc[test_idx]

    raw = np.zeros(len(X_te))
    for abbr, model in bundle["models"].items():
        raw += bundle["ensemble_weights"][abbr] * logit(proba_of(model, X_te))
    raw = 1 / (1 + np.exp(-raw))

    cal = bundle["ensemble_calibrator"].predict(raw)

    # 线上实际生效的策略优先取外部标定文件（calibrate_risk.py 产出）
    policy = bundle.get("risk_policy", {})
    policy_path = os.path.join(config.ARTIFACT_DIR, "risk_policy.json")
    if os.path.exists(policy_path):
        with open(policy_path, encoding="utf-8") as f:
            policy = json.load(f)
    high = float(policy.get("risk_high", 0.65))
    low = float(policy.get("risk_low", 0.25))

    return {
        "V8 当前(校准 0.5)": full_metrics(y_te, cal, 0.5),
        f"V8 当前(策略高置信 {high:.2f})": full_metrics(y_te, cal, high),
        f"V8 当前(低风险边界 {low:.2f})": full_metrics(y_te, cal, low),
    }


def main():
    df_fixed, _, _, _ = load_dataset(use_augment=True, repair=True)
    df_raw, _, _, _ = load_dataset(use_augment=True, repair=False)   # V1 口径（未修复图片特征）

    train_idx, test_idx, groups = split_indices(df_fixed)

    print(f"数据 {len(df_fixed)} 行 | 训练 {len(train_idx)} / 测试 {len(test_idx)}")
    print(f"测试集域名 {groups.iloc[test_idx].nunique()} 个，"
          f"与训练集重叠 {len(set(groups.iloc[train_idx]) & set(groups.iloc[test_idx]))} 个\n")

    rows = {}
    rows.update(train_v1(df_raw, train_idx, test_idx))
    rows.update(eval_v8(df_fixed, test_idx))

    table = pd.DataFrame([
        {
            "版本": name,
            "准确率": m["accuracy"],
            "精确率": m["precision"],
            "召回率": m["recall"],
            "F1": m["f1"],
            "PR-AUC": m["pr_auc"],
            "ROC-AUC": m["roc_auc"],
            "FP": m["confusion"]["fp"],
            "FN": m["confusion"]["fn"],
            "TP": m["confusion"]["tp"],
        }
        for name, m in rows.items()
    ])

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    table.to_csv(OUT, index=False, encoding="utf-8-sig")

    pd.set_option("display.width", 200)
    print(table.round(4).to_string(index=False))
    print(f"\n已保存：{OUT}")


if __name__ == "__main__":
    main()
