"""对所有模型在完整数据集上做一次统一基准测试，并把结果保存下来，便于优化算法后对比。

用法
----
    .venv/bin/python benchmark.py                                  # 默认：按特征去重 + 固定种子
    .venv/bin/python benchmark.py --tag baseline                   # 给这次结果起个名字
    .venv/bin/python benchmark.py --dedupe none --tag nodedupe     # 不去重（与页面饼图统计一致）
    .venv/bin/python benchmark.py --compare results/a.csv results/b.csv   # 对比两次结果

评估协议（固定随机种子，保证每次结果可比）
----------------------------------------
1) 合并 legit + phishing 全部数据，固定种子打乱；
2) 可选去重（--dedupe global 默认 / per_label / none）：
     global    —— 按 43 个特征去重（原项目做法，同一特征向量只保留一条，避免训练/测试重复样本泄漏）
     per_label —— 在各自类别内去重
     none      —— 不去重（保留 26585 行，正类占 39.6%，但同一特征向量可能同时出现在训练和测试集里）
3) 分层划分 80% 训练 / 20% 测试 -> hold-out 指标；
4) 分层 5 折交叉验证 -> 指标均值 ± 标准差（主指标）；
5) 记录训练/预测耗时、混淆矩阵。

注意：去重后正类只有约 333 条（占 2.2%），这是 43 个粗粒度内容特征导致的，
所以 accuracy 会虚高（全判"合法"就有 98%）。优化算法时建议以
F1 / 平衡准确率 / PR-AUC 为主，accuracy 只作参考。

优化算法后：只改 build_models() 里的模型定义（或换特征），再跑一次，用 --compare 对比。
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
from sklearn.model_selection import StratifiedKFold, train_test_split
from sklearn.naive_bayes import GaussianNB
from sklearn.neighbors import KNeighborsClassifier
from sklearn.neural_network import MLPClassifier

SEED = 42
N_FOLDS = 5
TEST_SIZE = 0.2
DATA_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(DATA_DIR, "results")

CV_METRICS = ['accuracy', 'balanced_accuracy', 'precision', 'recall', 'f1', 'roc_auc', 'pr_auc']


# --------------------------------------------------------------------------- #
# 要评估的模型：优化算法时改这里（保持 key 不变，方便和历史结果对齐）
# --------------------------------------------------------------------------- #
def build_models():
    return {
        'NB':  ('Gaussian Naive Bayes', lambda: GaussianNB()),
        'SVM': ('Support Vector Machine', lambda: svm.LinearSVC(random_state=SEED)),
        'DT':  ('Decision Tree', lambda: tree.DecisionTreeClassifier(random_state=SEED)),
        'RF':  ('Random Forest', lambda: RandomForestClassifier(n_estimators=60, random_state=SEED)),
        'AB':  ('AdaBoost', lambda: AdaBoostClassifier(random_state=SEED)),
        'NN':  ('Neural Network', lambda: MLPClassifier(alpha=1, random_state=SEED)),
        'KN':  ('K-Neighbours', lambda: KNeighborsClassifier()),
    }


# --------------------------------------------------------------------------- #
# 数据：与 app / machine_learning.py 同一套处理方式
# --------------------------------------------------------------------------- #
def load_dataset(dedupe='global'):
    legit = pd.read_csv(os.path.join(DATA_DIR, "structured_data_legitimate.csv"))
    phish = pd.read_csv(os.path.join(DATA_DIR, "structured_data_phishing.csv"))
    df = pd.concat([legit, phish], axis=0)
    # 固定种子打乱，保证每次划分一致、结果可比
    df = df.sample(frac=1, random_state=SEED).reset_index(drop=True)

    features_cols = [c for c in df.columns if c not in ('URL', 'label')]
    if dedupe == 'global':
        df = df.drop_duplicates(subset=features_cols)
    elif dedupe == 'per_label':
        df = df.groupby('label', group_keys=False).apply(
            lambda d: d.drop_duplicates(subset=features_cols))
    elif dedupe != 'none':
        raise ValueError(f'未知的去重方式：{dedupe}')

    df = df.reset_index(drop=True)
    return df, df[features_cols], df['label']


# --------------------------------------------------------------------------- #
# 指标
# --------------------------------------------------------------------------- #
def evaluate(model, X_test, y_test):
    proba = None
    y_pred = model.predict(X_test)

    if hasattr(model, 'predict_proba'):
        try:
            proba = model.predict_proba(X_test)[:, 1]
        except Exception:
            proba = None
    elif hasattr(model, 'decision_function'):
        try:
            proba = model.decision_function(X_test)
        except Exception:
            proba = None

    has_both = len(set(y_test)) == 2
    auc = pr_auc = np.nan
    if proba is not None and has_both:
        try:
            auc = roc_auc_score(y_test, proba)
            pr_auc = average_precision_score(y_test, proba)
        except Exception:
            pass

    tn, fp, fn, tp = confusion_matrix(y_test, y_pred, labels=[0, 1]).ravel()
    return {
        'accuracy': accuracy_score(y_test, y_pred),
        'balanced_accuracy': balanced_accuracy_score(y_test, y_pred),
        'precision': precision_score(y_test, y_pred, zero_division=0),
        'recall': recall_score(y_test, y_pred, zero_division=0),
        'f1': f1_score(y_test, y_pred, zero_division=0),
        'roc_auc': auc,
        'pr_auc': pr_auc,
        'tn': int(tn), 'fp': int(fp), 'fn': int(fn), 'tp': int(tp),
    }


def run_benchmark(tag=None, dedupe='global'):
    df, X, y = load_dataset(dedupe)
    models = build_models()

    print(f"数据集（dedupe={dedupe}）：{len(df)} 行 × {X.shape[1]} 个特征，"
          f"钓鱼 {int((y == 1).sum())} / 合法 {int((y == 0).sum())} "
          f"（正类占比 {(y == 1).mean() * 100:.1f}%）")
    print(f"协议：hold-out {int((1 - TEST_SIZE) * 100)}/{int(TEST_SIZE * 100)} + "
          f"{N_FOLDS} 折分层交叉验证，random_state={SEED}\n")

    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=TEST_SIZE, random_state=SEED, stratify=y)

    skf = StratifiedKFold(n_splits=N_FOLDS, shuffle=True, random_state=SEED)
    folds = list(skf.split(X, y))

    rows = []
    for abbr, (full_name, factory) in models.items():
        print(f"  正在评估 {abbr:<4} {full_name} ...", end='', flush=True)

        model = factory()
        t0 = time.perf_counter()
        model.fit(X_tr, y_tr)
        fit_time = time.perf_counter() - t0
        t0 = time.perf_counter()
        hold = evaluate(model, X_te, y_te)
        predict_time = time.perf_counter() - t0

        cv = {m: [] for m in CV_METRICS}
        cm = np.zeros(4, dtype=int)
        cv_fit, cv_pred = [], []
        for tr_idx, te_idx in folds:
            m = factory()
            t0 = time.perf_counter()
            m.fit(X.iloc[tr_idx], y.iloc[tr_idx])
            cv_fit.append(time.perf_counter() - t0)
            t0 = time.perf_counter()
            res = evaluate(m, X.iloc[te_idx], y.iloc[te_idx])
            cv_pred.append(time.perf_counter() - t0)
            for k in CV_METRICS:
                cv[k].append(res[k])
            cm += np.array([res['tn'], res['fp'], res['fn'], res['tp']])

        row = {
            'model': abbr,
            'model_name': full_name,
            'fit_seconds_mean': float(np.mean(cv_fit)),
            'predict_seconds_mean': float(np.mean(cv_pred)),
            'holdout_fit_seconds': fit_time,
            'holdout_predict_seconds': predict_time,
            'holdout_accuracy': hold['accuracy'],
            'holdout_balanced_accuracy': hold['balanced_accuracy'],
            'holdout_precision': hold['precision'],
            'holdout_recall': hold['recall'],
            'holdout_f1': hold['f1'],
            'holdout_roc_auc': hold['roc_auc'],
            'holdout_pr_auc': hold['pr_auc'],
            'cv_tn': int(cm[0]), 'cv_fp': int(cm[1]),
            'cv_fn': int(cm[2]), 'cv_tp': int(cm[3]),
        }
        for k in CV_METRICS:
            row[f'{k}_mean'] = float(np.nanmean(cv[k]))
            row[f'{k}_std'] = float(np.nanstd(cv[k]))
        rows.append(row)
        print(f" 完成  acc={row['accuracy_mean']:.4f}  f1={row['f1_mean']:.4f}  "
              f"平衡准确率={row['balanced_accuracy_mean']:.4f}  pr_auc={row['pr_auc_mean']:.4f}")

    result = pd.DataFrame(rows)
    # 主排序指标：F1（对不平衡更敏感），accuracy 只作参考
    result = result.sort_values(['f1_mean', 'accuracy_mean'], ascending=False).reset_index(drop=True)
    result.insert(0, 'rank', np.arange(1, len(result) + 1))

    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    run_id = f"{stamp}_{tag}" if tag else stamp

    result.insert(0, 'run_id', run_id)
    result.insert(1, 'timestamp', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    result.insert(2, 'dedupe', dedupe)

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
        'dedupe': dedupe,
        'dataset': {
            'rows': int(len(df)),
            'features': int(X.shape[1]),
            'phishing': int((y == 1).sum()),
            'legitimate': int((y == 0).sum()),
            'positive_rate': round(float((y == 1).mean()), 4),
        },
        'protocol': {
            'seed': SEED,
            'test_size': TEST_SIZE,
            'cv_folds': N_FOLDS,
            'cv': 'StratifiedKFold(shuffle=True)',
            'holdout': 'train_test_split(stratify=y)',
            'primary_metric': 'f1_mean',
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

    show = result[['rank', 'model', 'model_name', 'accuracy_mean', 'balanced_accuracy_mean',
                   'precision_mean', 'recall_mean', 'f1_mean', 'roc_auc_mean', 'pr_auc_mean',
                   'holdout_f1', 'fit_seconds_mean']].copy()
    show.columns = ['排名', '模型', '名称', '准确率', '平衡准确率', '精确率', '召回率',
                    'F1', 'AUC', 'PR-AUC', '留出集F1', '训练耗时(s)']
    print("\n" + "=" * 110)
    print(f"基准测试结果（run_id = {run_id}，dedupe={dedupe}）")
    print("=" * 110)
    fmt = '{:.4f}'.format
    print(show.to_string(index=False,
                         formatters={'准确率': fmt, '平衡准确率': fmt, '精确率': fmt,
                                     '召回率': fmt, 'F1': fmt, 'AUC': fmt,
                                     'PR-AUC': fmt, '留出集F1': fmt,
                                     '训练耗时(s)': '{:.2f}'.format}))
    print("\n结果已保存：")
    print(f"  明细     : {csv_path}")
    print(f"  元数据   : {json_path}")
    print(f"  最新一份 : {latest_path}")
    print(f"  历史汇总 : {history_path}")
    print("\n优化算法后重新运行本脚本，然后用 --compare 对比两次结果。")


def compare(file_a, file_b):
    """对比两次基准测试的结果，输出各项指标的变化量。"""
    a = pd.read_csv(file_a).set_index('model')
    b = pd.read_csv(file_b).set_index('model')

    if 'dedupe' in a.columns and 'dedupe' in b.columns and a['dedupe'].iloc[0] != b['dedupe'].iloc[0]:
        print(f"⚠ 警告：两次测试的去重方式不同（{a['dedupe'].iloc[0]} vs {b['dedupe'].iloc[0]}），数字不可直接比较！\n")

    common = [m for m in b.index if m in a.index]
    if not common:
        print("两个文件没有相同的模型，无法对比。")
        return

    metrics = ['f1_mean', 'balanced_accuracy_mean', 'accuracy_mean',
               'precision_mean', 'recall_mean', 'roc_auc_mean', 'pr_auc_mean']
    out = pd.DataFrame(index=common)
    for m in metrics:
        if m in a.columns and m in b.columns:
            out[m.replace('_mean', '') + '_before'] = a.loc[common, m]
            out[m.replace('_mean', '') + '_after'] = b.loc[common, m]
            out[m.replace('_mean', '') + '_delta'] = b.loc[common, m] - a.loc[common, m]

    if 'fit_seconds_mean' in a.columns and 'fit_seconds_mean' in b.columns:
        out['fit_seconds_before'] = a.loc[common, 'fit_seconds_mean']
        out['fit_seconds_after'] = b.loc[common, 'fit_seconds_mean']
        out['fit_seconds_delta'] = b.loc[common, 'fit_seconds_mean'] - a.loc[common, 'fit_seconds_mean']

    order_col = 'f1_delta' if 'f1_delta' in out.columns else out.columns[0]
    out = out.sort_values(order_col, ascending=False)

    print(f"对比：{os.path.basename(file_a)}  ->  {os.path.basename(file_b)}")
    print("（delta = after - before，正数表示变好）\n")
    print(out.to_string(float_format=lambda v: f'{v:+.4f}'))

    out_path = os.path.join(OUT_DIR, 'compare_result.csv')
    out.to_csv(out_path, encoding='utf-8-sig')
    print(f"\n对比结果已保存：{out_path}")


def main():
    parser = argparse.ArgumentParser(description='所有模型的统一基准测试')
    parser.add_argument('--tag', default=None, help='给这次结果加个标签，例如 baseline / tuned')
    parser.add_argument('--dedupe', default='global', choices=['global', 'per_label', 'none'],
                        help='去重方式：global(默认) / per_label / none')
    parser.add_argument('--compare', nargs=2, metavar=('BEFORE', 'AFTER'),
                        help='对比两次基准测试的 CSV 结果')
    args = parser.parse_args()

    if args.compare:
        compare(*args.compare)
    else:
        run_benchmark(tag=args.tag, dedupe=args.dedupe)


if __name__ == '__main__':
    main()
