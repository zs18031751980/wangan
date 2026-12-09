"""离线训练与评估（训练/预测分离）。

评估协议（避免泄漏）
--------------------
1. 按**可注册域名**分组划分出独立测试集（GroupShuffleSplit），同一网站的样本不会跨集合；
2. 在训练集内部做分组 K 折，得到 out-of-fold 概率，仅用**训练集**选择判定阈值与拟合校准器；
3. 最终模型在训练集上重训，**只评估一次**测试集（测试集不参与任何选择）；
4. 同时报告 0.5 阈值与"训练集选出的阈值"两种结果，并给出 PR-AUC / ROC-AUC / 混淆矩阵。

运行
----
    .venv/bin/python training.py                 # 训练 + 评估 + 保存 artifacts
    .venv/bin/python training.py --no-augment     # 不使用增强样本
"""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import AdaBoostClassifier, RandomForestClassifier
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import (accuracy_score, average_precision_score,
                             balanced_accuracy_score, confusion_matrix,
                             f1_score, precision_score, recall_score, roc_auc_score)
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.naive_bayes import GaussianNB
from sklearn.neighbors import KNeighborsClassifier
from sklearn.neural_network import MLPClassifier
from sklearn import svm, tree

import config
from dataset import describe, host_of, load_dataset
from feature_spec import ALL_FEATURE_NAMES
from risk_policy import derive_policy
from risk_rules import registrable_domain

MODEL_FACTORIES = {
    "NB": ("Gaussian Naive Bayes", lambda: GaussianNB()),
    "SVM": ("Support Vector Machine", lambda: svm.LinearSVC(random_state=config.SEED)),
    "DT": ("Decision Tree", lambda: tree.DecisionTreeClassifier(random_state=config.SEED)),
    "RF": ("Random Forest", lambda: RandomForestClassifier(
        n_estimators=60, random_state=config.SEED, n_jobs=-1)),
    "AB": ("AdaBoost", lambda: AdaBoostClassifier(random_state=config.SEED)),
    "NN": ("Neural Network", lambda: MLPClassifier(alpha=1, random_state=config.SEED)),
    "KN": ("K-Neighbours", lambda: KNeighborsClassifier(n_jobs=-1)),
}


def proba_of(model, X):
    if hasattr(model, "predict_proba"):
        return model.predict_proba(X)[:, 1]
    d = model.decision_function(X)
    return 1.0 / (1.0 + np.exp(-d))


def best_threshold(y_true, proba, lo=0.05, hi=0.95, step=0.01):
    best_t, best_f1 = 0.5, -1.0
    for t in np.arange(lo, hi + 1e-9, step):
        f1 = f1_score(y_true, (proba >= t).astype(int), zero_division=0)
        if f1 > best_f1:
            best_t, best_f1 = float(t), f1
    return best_t, best_f1


def full_metrics(y_true, proba, threshold):
    pred = (proba >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, pred, labels=[0, 1]).ravel()
    return {
        "threshold": float(threshold),
        "accuracy": float(accuracy_score(y_true, pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, pred)),
        "precision": float(precision_score(y_true, pred, zero_division=0)),
        "recall": float(recall_score(y_true, pred, zero_division=0)),
        "f1": float(f1_score(y_true, pred, zero_division=0)),
        "roc_auc": float(roc_auc_score(y_true, proba)),
        "pr_auc": float(average_precision_score(y_true, proba)),
        "confusion": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
    }


def logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def train(df, *, test_size=0.2, n_splits=5, seed=config.SEED, out_dir=config.ARTIFACT_DIR,
          verbose=True):
    X = df[ALL_FEATURE_NAMES]
    y = df["label"].astype(int).reset_index(drop=True)
    groups = df["URL"].map(lambda u: registrable_domain(host_of(u)))

    splitter = GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=seed)
    train_idx, test_idx = next(splitter.split(X, y, groups))

    X_tr, X_te = X.iloc[train_idx], X.iloc[test_idx]
    y_tr, y_te = y.iloc[train_idx], y.iloc[test_idx]
    g_tr = groups.iloc[train_idx]

    if verbose:
        print(f"训练集 {len(X_tr)} 行 / 测试集 {len(X_te)} 行（按域名分组，无重叠）")

    feature_reference = {k: float(v) for k, v in X_tr.median().items()}

    gkf = GroupKFold(n_splits=n_splits)
    folds = list(gkf.split(X_tr, y_tr, g_tr))

    models, thresholds, calibrators, oof_store = {}, {}, {}, {}
    rows = []

    for abbr, (full_name, factory) in MODEL_FACTORIES.items():
        t0 = time.perf_counter()
        oof = np.zeros(len(X_tr))
        for tr_idx, va_idx in folds:
            m = factory()
            m.fit(X_tr.iloc[tr_idx], y_tr.iloc[tr_idx])
            oof[va_idx] = proba_of(m, X_tr.iloc[va_idx])

        threshold, f1_cv = best_threshold(y_tr, oof)
        calibrator = IsotonicRegression(out_of_bounds="clip")
        calibrator.fit(oof, y_tr)

        model = factory()
        model.fit(X_tr, y_tr)

        raw_te = proba_of(model, X_te)
        cal_te = calibrator.predict(raw_te)
        m05 = full_metrics(y_te, raw_te, 0.5)
        mthr = full_metrics(y_te, raw_te, threshold)
        mcal = full_metrics(y_te, cal_te, 0.5)   # 校准后按 0.5 判定

        models[abbr] = model
        thresholds[abbr] = threshold
        calibrators[abbr] = calibrator
        oof_store[abbr] = oof

        rows.append({
            "model": abbr, "model_name": full_name,
            "cv_f1": f1_cv, "threshold": threshold,
            "test_f1@0.5": m05["f1"], "test_f1@thr": mthr["f1"],
            "test_f1@cal0.5": mcal["f1"],
            "test_precision": mthr["precision"], "test_recall": mthr["recall"],
            "test_pr_auc": m05["pr_auc"], "test_roc_auc": m05["roc_auc"],
            "fit_seconds": time.perf_counter() - t0,
        })
        if verbose:
            print(f"  {abbr:<4} CV-F1={f1_cv:.4f}  thr={threshold:.2f}  "
                  f"test F1={mthr['f1']:.4f}  PR-AUC={m05['pr_auc']:.4f}")

    # ---------------- 集成模型（F1 加权 + logit 平均） ----------------
    weights = {}
    for r in rows:
        weights[r["model"]] = max(r["cv_f1"], 0.01)
    wsum = sum(weights.values())
    weights = {k: v / wsum for k, v in weights.items()}

    ens_oof = sum(weights[a] * logit(oof_store[a]) for a in weights)
    ens_thr, ens_cv_f1 = best_threshold(y_tr, 1 / (1 + np.exp(-ens_oof)))
    ens_cal = IsotonicRegression(out_of_bounds="clip").fit(
        1 / (1 + np.exp(-ens_oof)), y_tr)

    raw_te_ens = np.zeros(len(X_te))
    for a, m in models.items():
        raw_te_ens += weights[a] * logit(proba_of(m, X_te))
    raw_te_ens = 1 / (1 + np.exp(-raw_te_ens))
    ens_metrics_raw = full_metrics(y_te, raw_te_ens, ens_thr)
    ens_metrics_cal = full_metrics(y_te, ens_cal.predict(raw_te_ens), 0.5)

    rows.append({
        "model": "ENS", "model_name": "F1 加权 logit 集成",
        "cv_f1": ens_cv_f1, "threshold": ens_thr,
        "test_f1@0.5": ens_metrics_raw["f1"], "test_f1@thr": ens_metrics_raw["f1"],
        "test_f1@cal0.5": ens_metrics_cal["f1"],
        "test_precision": ens_metrics_raw["precision"], "test_recall": ens_metrics_raw["recall"],
        "test_pr_auc": ens_metrics_raw["pr_auc"], "test_roc_auc": ens_metrics_raw["roc_auc"],
        "fit_seconds": float("nan"),
    })

    # ---------------- 仅 URL 特征模型（内容不可用时的兜底） ----------------
    from url_features import URL_FEATURE_NAMES as URL_COLS
    Xtr_url, Xte_url = X_tr[URL_COLS], X_te[URL_COLS]

    url_models, url_thresholds, url_calibrators, url_oof = {}, {}, {}, {}
    url_rows = []
    for abbr, (full_name, factory) in MODEL_FACTORIES.items():
        oof = np.zeros(len(Xtr_url))
        for tr_idx, va_idx in folds:
            m = factory()
            m.fit(Xtr_url.iloc[tr_idx], y_tr.iloc[tr_idx])
            oof[va_idx] = proba_of(m, Xtr_url.iloc[va_idx])
        thr, cv_f1 = best_threshold(y_tr, oof)
        cal = IsotonicRegression(out_of_bounds="clip").fit(oof, y_tr)
        m = factory()
        m.fit(Xtr_url, y_tr)
        url_models[abbr] = m
        url_thresholds[abbr] = thr
        url_calibrators[abbr] = cal
        url_oof[abbr] = oof
        url_rows.append((abbr, cv_f1, thr))

    url_w = {a: max(f1, 0.01) for a, f1, _ in url_rows}
    ssum = sum(url_w.values())
    url_w = {k: v / ssum for k, v in url_w.items()}
    url_ens_oof = sum(url_w[a] * logit(url_oof[a]) for a in url_w)
    url_prob_oof = 1 / (1 + np.exp(-url_ens_oof))
    url_thr, url_cv_f1 = best_threshold(y_tr, url_prob_oof)
    url_ens_cal = IsotonicRegression(out_of_bounds="clip").fit(url_prob_oof, y_tr)

    url_raw_te = np.zeros(len(Xte_url))
    for a, m in url_models.items():
        url_raw_te += url_w[a] * logit(proba_of(m, Xte_url))
    url_raw_te = 1 / (1 + np.exp(-url_raw_te))
    url_metrics = full_metrics(y_te, url_raw_te, url_thr)

    rows.append({
        "model": "URL", "model_name": "仅 URL 特征集成",
        "cv_f1": url_cv_f1, "threshold": url_thr,
        "test_f1@0.5": url_metrics["f1"], "test_f1@thr": url_metrics["f1"],
        "test_f1@cal0.5": full_metrics(y_te, url_ens_cal.predict(url_raw_te), 0.5)["f1"],
        "test_precision": url_metrics["precision"], "test_recall": url_metrics["recall"],
        "test_pr_auc": url_metrics["pr_auc"], "test_roc_auc": url_metrics["roc_auc"],
        "fit_seconds": float("nan"),
    })

    # ---------------- 按业务代价标定风险阈值（只用训练集 OOF） ----------------
    # 用**未校准**的集成分数推导阈值：校准后的 isotonic 输出过于两极，
    # 会让三个边界塌缩到同一个很小值（实测 0.04），失去分档意义。
    ens_oof_prob = 1 / (1 + np.exp(-ens_oof))
    policy = derive_policy(y_tr, ens_oof_prob, cost_fn=10.0, cost_fp=1.0,
                           target_precision=0.95, target_fpr=0.01)
    if policy.risk_high - policy.risk_low < 0.1:      # 退化保护：回退到经验值并标记
        policy.risk_low, policy.risk_high = 0.25, 0.65
        policy_degenerate = True
    else:
        policy_degenerate = False

    report = pd.DataFrame(rows)

    os.makedirs(out_dir, exist_ok=True)
    meta = {
        "model_version": config.MODEL_VERSION,
        "feature_version": config.FEATURE_VERSION,
        "threshold_version": config.THRESHOLD_VERSION,
        "trained_at": datetime.now().isoformat(timespec="seconds"),
        "seed": seed,
        "n_splits": n_splits,
        "test_size": test_size,
        "dataset": describe(df),
        "split": {
            "train_rows": int(len(X_tr)), "test_rows": int(len(X_te)),
            "train_domains": int(g_tr.nunique()),
            "test_domains": int(groups.iloc[test_idx].nunique()),
            "overlap_domains": int(len(set(g_tr) & set(groups.iloc[test_idx]))),
        },
        "feature_names": ALL_FEATURE_NAMES,
        "feature_reference": feature_reference,
        "thresholds": {k: float(v) for k, v in thresholds.items()},
        "ensemble_threshold": float(ens_thr),
        "ensemble_weights": {k: float(v) for k, v in weights.items()},
        "metrics": {r["model"]: {k: v for k, v in r.items() if k.startswith("test_")}
                    for r in rows},
        "ensemble_metrics_calibrated": ens_metrics_cal,
        "url_ensemble_metrics": url_metrics,
        "url_feature_count": len(URL_COLS),
        "risk_policy": policy.as_dict(),
        "risk_policy_degenerate": policy_degenerate,
    }

    bundle = {
        "models": models,
        "thresholds": thresholds,
        "calibrators": calibrators,
        "ensemble_weights": weights,
        "ensemble_threshold": ens_thr,
        "ensemble_calibrator": ens_cal,
        "risk_policy": policy.as_dict(),
        "risk_policy_degenerate": policy_degenerate,
        "url_models": url_models,
        "url_thresholds": url_thresholds,
        "url_calibrators": url_calibrators,
        "url_weights": url_w,
        "url_ensemble_threshold": url_thr,
        "url_ensemble_calibrator": url_ens_cal,
        "feature_names": ALL_FEATURE_NAMES,
        "feature_reference": feature_reference,
        "meta": meta,
    }
    joblib.dump(bundle, config.MODEL_FILE)
    with open(config.META_FILE, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    report.to_csv(os.path.join(out_dir, "training_report.csv"), index=False,
                  encoding="utf-8-sig")

    if verbose:
        pd.set_option("display.width", 200)
        print("\n测试集结果（独立、按域名分组、未参与任何选择）：")
        print(report.round(4).to_string(index=False))
        print(f"\n模型已保存：{config.MODEL_FILE}")
        print(f"元数据：{config.META_FILE}")

    return bundle, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-augment", action="store_true")
    ap.add_argument("--test-size", type=float, default=0.2)
    ap.add_argument("--folds", type=int, default=5)
    args = ap.parse_args()

    df, _, _, _ = load_dataset(use_augment=not args.no_augment)
    train(df, test_size=args.test_size, n_splits=args.folds)


if __name__ == "__main__":
    main()
