"""所有模型的统一基准测试：固定随机种子、可选分组交叉验证、阈值扫描、结果存档。

用法
----
    .venv/bin/python benchmark.py                                  # 内容+URL 特征，按内容指纹分组
    .venv/bin/python benchmark.py --features content               # 只用原 43 个内容特征
    .venv/bin/python benchmark.py --group none --tag v2            # 普通分层 CV
    .venv/bin/python benchmark.py --group host --tag v2_host       # 按域名分组（最严格）
    .venv/bin/python benchmark.py --compare results/a.csv results/b.csv

评估协议
--------
1) 合并 legit + phishing，固定种子打乱；
2) 可选去重：global（默认，按特征列去重）/ per_label / none；
3) 5 折交叉验证，分组方式 --group：
     content —— 按 43 个"内容特征"的指纹分组，测试集里不会出现训练集见过的模板（默认，最接近真实泛化）
     host    —— 按主机名分组，测试集里不会出现训练集见过的站点
     none    —— 普通分层随机划分（最乐观，只能用来和旧结果对齐）
4) 收集 out-of-fold 概率，扫描 0~1 阈值，报告 F1@0.5 与 F1@最佳阈值；
5) 分层留出集（80/20）单独再报告一次。

注意：本数据正类约 40%，但内容特征高度重复，随机划分会因"模板重复"而虚高，
因此默认用 --group content。
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime

import numpy as np
import pandas as pd
import sklearn
from sklearn import svm, tree
from sklearn.ensemble import AdaBoostClassifier, RandomForestClassifier
from sklearn.metrics import (accuracy_score, average_precision_score,
                             balanced_accuracy_score, confusion_matrix,
                             f1_score, precision_score, recall_score,
                             roc_auc_score)
from sklearn.model_selection import GroupKFold, StratifiedKFold, train_test_split
from sklearn.naive_bayes import GaussianNB
from sklearn.neighbors import KNeighborsClassifier
from sklearn.neural_network import MLPClassifier

from url_features import URL_FEATURE_NAMES, add_url_features

SEED = 42
N_FOLDS = 5
TEST_SIZE = 0.2
DATA_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(DATA_DIR, "results")

CV_METRICS = ['accuracy', 'balanced_accuracy', 'precision', 'recall', 'f1', 'roc_auc', 'pr_auc']
THRESHOLDS = np.arange(0.02, 0.99, 0.01)


def build_models():
    """要评估的模型。优化算法时改这里，保持 key 不变以便和历史结果对齐。"""
    return {
        'NB':  ('Gaussian Naive Bayes', lambda: GaussianNB()),
        'SVM': ('Support Vector Machine', lambda: svm.LinearSVC(random_state=SEED)),
        'DT':  ('Decision Tree', lambda: tree.DecisionTreeClassifier(random_state=SEED)),
        'RF':  ('Random Forest', lambda: RandomForestClassifier(
            n_estimators=60, random_state=SEED, n_jobs=-1)),
        'AB':  ('AdaBoost', lambda: AdaBoostClassifier(random_state=SEED)),
        'NN':  ('Neural Network', lambda: MLPClassifier(alpha=1, random_state=SEED)),
        'KN':  ('K-Neighbours', lambda: KNeighborsClassifier(n_jobs=-1)),
    }


def load_dataset(dedupe='url', features='content_url', augment=False):
    legit = pd.read_csv(os.path.join(DATA_DIR, "structured_data_legitimate.csv"))
    phish = pd.read_csv(os.path.join(DATA_DIR, "structured_data_phishing.csv"))
    df = pd.concat([legit, phish], axis=0)

    if augment:
        aug_path = os.path.join(DATA_DIR, "augmented_legit.csv")
        if not os.path.exists(aug_path):
            raise FileNotFoundError('缺少 augmented_legit.csv，请先运行 augment_legit_data.py')
        aug = pd.read_csv(aug_path).reindex(columns=df.columns)
        df = pd.concat([df, aug], ignore_index=True)

    df = df.sample(frac=1, random_state=SEED).reset_index(drop=True)

    if features == 'content_url':
        df = add_url_features(df)

    feature_cols = [c for c in df.columns if c not in ('URL', 'label')]
    if dedupe == 'url':
        # 每个 URL 视为一个站点，只去掉重复抓取的同一页面（URL 全唯一时等价于不去重）
        df = df.drop_duplicates(subset=['URL'])
    elif dedupe == 'global':
        df = df.drop_duplicates(subset=feature_cols)
    elif dedupe == 'per_label':
        df = df.groupby('label', group_keys=False).apply(
            lambda d: d.drop_duplicates(subset=feature_cols))
    elif dedupe != 'none':
        raise ValueError(f'未知的去重方式：{dedupe}')

    df = df.reset_index(drop=True)
    return df, df[feature_cols], df['label']


def make_groups(df, X, group):
    """按指定的口径生成分组标签（同组样本只会落在同一个折里）。"""
    if group == 'none':
        return None
    if group == 'content':
        content_cols = [c for c in X.columns if c not in URL_FEATURE_NAMES]
        key = df[content_cols].astype(str).agg('|'.join, axis=1)
        return key.factorize()[0]
    if group == 'host':
        return df['URL'].astype(str).map(
            lambda u: u.split('//')[-1].split('/')[0].lower()).factorize()[0]
    raise ValueError(f'未知的分组方式：{group}')


def proba_of(model, X_data):
    if hasattr(model, 'predict_proba'):
        try:
            return model.predict_proba(X_data)[:, 1]
        except Exception:
            pass
    if hasattr(model, 'decision_function'):
        d = model.decision_function(X_data)
        return 1.0 / (1.0 + np.exp(-d))
    raise ValueError('模型既没有 predict_proba 也没有 decision_function')


def evaluate_at(y_true, proba, threshold):
    pred = (proba >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, pred, labels=[0, 1]).ravel()
    has_both = len(set(y_true)) == 2
    return {
        'accuracy': accuracy_score(y_true, pred),
        'balanced_accuracy': balanced_accuracy_score(y_true, pred),
        'precision': precision_score(y_true, pred, zero_division=0),
        'recall': recall_score(y_true, pred, zero_division=0),
        'f1': f1_score(y_true, pred, zero_division=0),
        'roc_auc': roc_auc_score(y_true, proba) if has_both else np.nan,
        'pr_auc': average_precision_score(y_true, proba) if has_both else np.nan,
        'tn': int(tn), 'fp': int(fp), 'fn': int(fn), 'tp': int(tp),
    }


def best_threshold(y_true, proba):
    best_t, best_f1 = 0.5, -1.0
    for t in THRESHOLDS:
        s = f1_score(y_true, (proba >= t).astype(int), zero_division=0)
        if s > best_f1:
            best_t, best_f1 = float(t), s
    return best_t, best_f1


def run_benchmark(tag=None, dedupe='url', features='content_url', group='content', augment=False):
    df, X, y = load_dataset(dedupe=dedupe, features=features, augment=augment)
    models = build_models()

    print(f"数据集（dedupe={dedupe}, features={features}, augment={augment}）："
          f"{len(df)} 行 × {X.shape[1]} 个特征，"
          f"钓鱼 {int((y == 1).sum())} / 合法 {int((y == 0).sum())} "
          f"（正类占比 {(y == 1).mean() * 100:.1f}%）")
    print(f"协议：5 折交叉验证（group={group}）+ 20% 留出集，random_state={SEED}\n")

    groups = make_groups(df, X, group)
    if group == 'none':
        splits = list(StratifiedKFold(n_splits=N_FOLDS, shuffle=True, random_state=SEED).split(X, y))
    else:
        splits = list(GroupKFold(n_splits=N_FOLDS).split(X, y, groups=groups))

    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=TEST_SIZE, random_state=SEED, stratify=y)

    rows = []
    for abbr, (full_name, factory) in models.items():
        print(f"  正在评估 {abbr:<4} {full_name} ...", end='', flush=True)

        # ---- 5 折 CV，收集 out-of-fold 概率 ----
        oof = np.zeros(len(y))
        cv_fit, cv_pred = [], []
        for tr_idx, te_idx in splits:
            m = factory()
            t0 = time.perf_counter()
            m.fit(X.iloc[tr_idx], y.iloc[tr_idx])
            cv_fit.append(time.perf_counter() - t0)
            t0 = time.perf_counter()
            oof[te_idx] = proba_of(m, X.iloc[te_idx])
            cv_pred.append(time.perf_counter() - t0)

        at_05 = evaluate_at(y, oof, 0.5)
        thr, f1_best = best_threshold(y, oof)
        at_best = evaluate_at(y, oof, thr)

        # ---- 留出集 ----
        m = factory()
        t0 = time.perf_counter()
        m.fit(X_tr, y_tr)
        hold_fit = time.perf_counter() - t0
        t0 = time.perf_counter()
        hold = evaluate_at(y_te, proba_of(m, X_te), 0.5)
        hold_pred_time = time.perf_counter() - t0

        rows.append({
            'model': abbr,
            'model_name': full_name,
            'f1_best': f1_best,
            'threshold_best': thr,
            'f1_at_0.5': at_05['f1'],
            'precision_best': at_best['precision'],
            'recall_best': at_best['recall'],
            'balanced_accuracy_best': at_best['balanced_accuracy'],
            'accuracy_best': at_best['accuracy'],
            'accuracy_at_0.5': at_05['accuracy'],
            'pr_auc_mean': float(np.nanmean([at_05['pr_auc']])),
            'roc_auc': at_05['roc_auc'],
            'cv_tn': at_best['tn'], 'cv_fp': at_best['fp'],
            'cv_fn': at_best['fn'], 'cv_tp': at_best['tp'],
            'fit_seconds_mean': float(np.mean(cv_fit)),
            'predict_seconds_mean': float(np.mean(cv_pred)),
            'holdout_fit_seconds': hold_fit,
            'holdout_predict_seconds': hold_pred_time,
            'holdout_accuracy': hold['accuracy'],
            'holdout_f1': hold['f1'],
            'holdout_precision': hold['precision'],
            'holdout_recall': hold['recall'],
            'holdout_pr_auc': hold['pr_auc'],
        })
        print(f" 完成  F1@0.5={at_05['f1']:.4f}  F1@最佳({thr:.2f})={f1_best:.4f}  "
              f"PR-AUC={at_05['pr_auc']:.4f}")

    result = pd.DataFrame(rows).sort_values('f1_best', ascending=False).reset_index(drop=True)
    result.insert(0, 'rank', np.arange(1, len(result) + 1))

    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    run_id = f"{stamp}_{tag}" if tag else stamp

    result.insert(0, 'run_id', run_id)
    result.insert(1, 'timestamp', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    result.insert(2, 'features', features)
    result.insert(3, 'group', group)
    result.insert(4, 'dedupe', dedupe)
    result.insert(5, 'augment', augment)

    csv_path = os.path.join(OUT_DIR, f"benchmark_{run_id}.csv")
    result.to_csv(csv_path, index=False, encoding='utf-8-sig')

    latest_path = os.path.join(OUT_DIR, "benchmark_latest.csv")
    result.to_csv(latest_path, index=False, encoding='utf-8-sig')

    history_path = os.path.join(OUT_DIR, "history.csv")
    if os.path.exists(history_path):
        result.to_csv(history_path, mode='a', header=False, index=False, encoding='utf-8-sig')
    else:
        result.to_csv(history_path, index=False, encoding='utf-8-sig')

    meta = {
        'run_id': run_id,
        'timestamp': datetime.now().isoformat(timespec='seconds'),
        'tag': tag,
        'features': features,
        'group': group,
        'dedupe': dedupe,
        'augment': augment,
        'dataset': {
            'rows': int(len(df)),
            'features': int(X.shape[1]),
            'phishing': int((y == 1).sum()),
            'legitimate': int((y == 0).sum()),
            'positive_rate': round(float((y == 1).mean()), 4),
            'n_groups': int(len(set(groups))) if groups is not None else None,
        },
        'protocol': {
            'seed': SEED,
            'test_size': TEST_SIZE,
            'cv_folds': N_FOLDS,
            'primary_metric': 'f1_best',
            'threshold_scan': [float(THRESHOLDS[0]), float(THRESHOLDS[-1]), 0.01],
        },
        'versions': {
            'python': sys.version.split()[0],
            'pandas': pd.__version__,
            'numpy': np.__version__,
            'scikit-learn': sklearn.__version__,
        },
        'models': {abbr: full_name for abbr, (full_name, _) in models.items()},
    }
    json_path = os.path.join(OUT_DIR, f"benchmark_{run_id}.json")
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    show = result[['rank', 'model', 'model_name', 'f1_at_0.5', 'f1_best', 'threshold_best',
                   'precision_best', 'recall_best', 'balanced_accuracy_best',
                   'accuracy_at_0.5', 'pr_auc_mean', 'fit_seconds_mean']].copy()
    show.columns = ['排名', '模型', '名称', 'F1@0.5', 'F1@最佳', '最佳阈值', '精确率', '召回率',
                    '平衡准确率', '准确率@0.5', 'PR-AUC', '训练耗时(s)']
    print("\n" + "=" * 118)
    print(f"基准测试结果（run_id = {run_id}, features={features}, group={group}, "
          f"dedupe={dedupe}, augment={augment}）")
    print("=" * 118)
    fmt = '{:.4f}'.format
    print(show.to_string(index=False,
                         formatters={'F1@0.5': fmt, 'F1@最佳': fmt, '最佳阈值': '{:.2f}'.format,
                                     '精确率': fmt, '召回率': fmt, '平衡准确率': fmt,
                                     '准确率@0.5': fmt, 'PR-AUC': fmt,
                                     '训练耗时(s)': '{:.2f}'.format}))
    print("\n结果已保存：")
    print(f"  明细     : {csv_path}")
    print(f"  元数据   : {json_path}")
    print(f"  历史汇总 : {history_path}")


def compare(file_a, file_b):
    a = pd.read_csv(file_a).set_index('model')
    b = pd.read_csv(file_b).set_index('model')

    for col in ('features', 'group', 'dedupe', 'augment'):
        if col in a.columns and col in b.columns and a[col].iloc[0] != b[col].iloc[0]:
            print(f"⚠ 警告：两次测试的 {col} 不同（{a[col].iloc[0]} vs {b[col].iloc[0]}），数字不可直接比较！")

    common = [m for m in b.index if m in a.index]
    if not common:
        print("两个文件没有相同的模型，无法对比。")
        return

    metrics = ['f1_best', 'f1_at_0.5', 'precision_best', 'recall_best',
               'balanced_accuracy_best', 'accuracy_best', 'pr_auc_mean']
    out = pd.DataFrame(index=common)
    for m in metrics:
        if m in a.columns and m in b.columns:
            name = m.replace('_best', '').replace('_mean', '').replace('_at_0.5', '@0.5')
            out[name + '_before'] = a.loc[common, m]
            out[name + '_after'] = b.loc[common, m]
            out[name + '_delta'] = b.loc[common, m] - a.loc[common, m]

    if 'fit_seconds_mean' in a.columns and 'fit_seconds_mean' in b.columns:
        out['fit_s_before'] = a.loc[common, 'fit_seconds_mean']
        out['fit_s_after'] = b.loc[common, 'fit_seconds_mean']
        out['fit_s_delta'] = b.loc[common, 'fit_seconds_mean'] - a.loc[common, 'fit_seconds_mean']

    out = out.sort_values('f1_before_delta', ascending=False) if 'f1_before_delta' in out.columns else out
    print(f"对比：{os.path.basename(file_a)}  ->  {os.path.basename(file_b)}")
    print("（delta = after - before，正数表示变好）\n")
    print(out.to_string(float_format=lambda v: f'{v:+.4f}'))

    out_path = os.path.join(OUT_DIR, 'compare_result.csv')
    out.to_csv(out_path, encoding='utf-8-sig')
    print(f"\n对比结果已保存：{out_path}")


def main():
    parser = argparse.ArgumentParser(description='所有模型的统一基准测试')
    parser.add_argument('--tag', default=None, help='标签，例如 baseline / v2')
    parser.add_argument('--dedupe', default='url', choices=['url', 'global', 'per_label', 'none'],
                        help='url(默认，按站点去重) / global(按特征去重) / per_label / none')
    parser.add_argument('--features', default='content_url', choices=['content', 'content_url'],
                        help='content=原 43 个内容特征；content_url=内容+URL 特征（默认）')
    parser.add_argument('--group', default='content', choices=['none', 'content', 'host'],
                        help='交叉验证分组方式：content(默认) / host / none')
    parser.add_argument('--augment', action='store_true',
                        help='并入 augmented_legit.csv（真实合法深层链接样本）')
    parser.add_argument('--compare', nargs=2, metavar=('BEFORE', 'AFTER'))
    args = parser.parse_args()

    if args.compare:
        compare(*args.compare)
    else:
        run_benchmark(tag=args.tag, dedupe=args.dedupe, features=args.features,
                      group=args.group, augment=args.augment)


if __name__ == '__main__':
    main()
