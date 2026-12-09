"""【历史基线脚本】数据加载、特征构造、7 个模型的训练与评估。

注意：线上服务已改为 training.py（离线训练）+ predictor.py（在线推理）的分离架构，
本文件保留用于复现 v2~v6 的历史基准（benchmark.py / time_validation.py 仍会引用）。


本版本在原项目基础上做了三处改动（原文件备份在 backup_原始版本_20261201/）：
1. 增加 URL 特征（url_features.py，20 个），解决"1 万条钓鱼页只有 323 种特征向量"的塌缩问题；
2. 用 5 折交叉验证的 out-of-fold 概率，为每个模型选出 F1 最优的判定阈值（model_thresholds）；
3. 用 F1 作为权重、对数几率（logit）平均得到综合分数，并同样给出最优阈值（ensemble_threshold）。
"""

import os

import numpy as np
import pandas as pd
from sklearn import svm, tree
from sklearn.ensemble import AdaBoostClassifier, RandomForestClassifier
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, f1_score,
                             precision_score, recall_score)
from sklearn.model_selection import StratifiedKFold
from sklearn.naive_bayes import GaussianNB
from sklearn.neighbors import KNeighborsClassifier
from sklearn.neural_network import MLPClassifier

from url_features import URL_FEATURE_NAMES, add_url_features

SEED = 42
K = 5


# --------------------------------------------------------------------------- #
# Step 1 读取数据，拼接、打乱、去重
# --------------------------------------------------------------------------- #
legitimate_df = pd.read_csv("structured_data_legitimate.csv")
phishing_df = pd.read_csv("structured_data_phishing.csv")

df = pd.concat([legitimate_df, phishing_df], axis=0)

# 可选：并入"真实合法深层链接"增强样本（由 augment_legit_data.py 生成）
AUGMENT_FILE = "augmented_legit.csv"
augmented_rows = 0
if os.path.exists(AUGMENT_FILE):
    _aug = pd.read_csv(AUGMENT_FILE)
    _aug = _aug[[c for c in df.columns if c in _aug.columns]]
    _aug = _aug.reindex(columns=df.columns)
    df = pd.concat([df, _aug], axis=0, ignore_index=True)
    augmented_rows = len(_aug)

df = df.sample(frac=1, random_state=SEED)      # 固定种子，结果可复现
df = df.drop_duplicates()                      # 同 URL 同内容的重复抓取只保留一条
df = add_url_features(df)                      # 追加 URL 特征
df = df.reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Step 2 构造 X / Y
# --------------------------------------------------------------------------- #
X = df.drop(columns=['URL', 'label'])
Y = df['label'].reset_index(drop=True)
FEATURE_NAMES = list(X.columns)                # 顺序即模型输入顺序（app 端必须一致）


# --------------------------------------------------------------------------- #
# Step 3 模型定义（与 benchmark.py 保持一致）
# --------------------------------------------------------------------------- #
MODEL_FACTORIES = {
    'NB': lambda: GaussianNB(),
    'SVM': lambda: svm.LinearSVC(random_state=SEED),
    'DT': lambda: tree.DecisionTreeClassifier(random_state=SEED),
    'RF': lambda: RandomForestClassifier(n_estimators=60, random_state=SEED, n_jobs=-1),
    'AB': lambda: AdaBoostClassifier(random_state=SEED),
    'NN': lambda: MLPClassifier(alpha=1, random_state=SEED),
    'KN': lambda: KNeighborsClassifier(n_jobs=-1),
}

model_full_names = {
    'NB': 'Gaussian Naive Bayes',
    'SVM': 'Support Vector Machine',
    'DT': 'Decision Tree',
    'RF': 'Random Forest',
    'AB': 'AdaBoost',
    'NN': 'Neural Network',
    'KN': 'K-Neighbours',
}


# --------------------------------------------------------------------------- #
# 工具函数
# --------------------------------------------------------------------------- #
def model_proba(model, X_data):
    """统一取"钓鱼概率"：有 predict_proba 就用，否则对 decision_function 做 sigmoid。"""
    if hasattr(model, 'predict_proba'):
        return model.predict_proba(X_data)[:, 1]
    decision = model.decision_function(X_data)
    return 1.0 / (1.0 + np.exp(-decision))


def best_threshold(y_true, proba, lo=0.02, hi=0.98, step=0.01):
    """在 0~1 上扫描阈值，返回使 F1 最大的阈值及其 F1。"""
    best_t, best_f1 = 0.5, -1.0
    for t in np.arange(lo, hi + 1e-9, step):
        score = f1_score(y_true, (proba >= t).astype(int), zero_division=0)
        if score > best_f1:
            best_t, best_f1 = float(t), score
    return best_t, best_f1


def logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


# --------------------------------------------------------------------------- #
# Step 4 5 折交叉验证：计算指标 + 收集 out-of-fold 概率（用于定阈值）
# --------------------------------------------------------------------------- #
skf = StratifiedKFold(n_splits=K, shuffle=True, random_state=SEED)
folds = list(skf.split(X, Y))

models, oof_proba, model_thresholds = {}, {}, {}
rows = []

for abbr, factory in MODEL_FACTORIES.items():
    proba = np.zeros(len(Y))
    accs, bas, ps, rs, f1s = [], [], [], [], []

    for tr_idx, te_idx in folds:
        m = factory()
        m.fit(X.iloc[tr_idx], Y.iloc[tr_idx])
        p = model_proba(m, X.iloc[te_idx])
        proba[te_idx] = p

        y_true, y_pred = Y.iloc[te_idx], (p >= 0.5).astype(int)
        accs.append(accuracy_score(y_true, y_pred))
        bas.append(balanced_accuracy_score(y_true, y_pred))
        ps.append(precision_score(y_true, y_pred, zero_division=0))
        rs.append(recall_score(y_true, y_pred, zero_division=0))
        f1s.append(f1_score(y_true, y_pred, zero_division=0))

    oof_proba[abbr] = proba
    model_thresholds[abbr] = best_threshold(Y, proba)[0]

    rows.append({
        'accuracy': float(np.mean(accs)),
        'balanced_accuracy': float(np.mean(bas)),
        'precision': float(np.mean(ps)),
        'recall': float(np.mean(rs)),
        'f1': float(np.mean(f1s)),
    })

    # 用全部数据重新训练，供应用端真正预测使用
    m_full = factory()
    m_full.fit(X, Y)
    models[abbr] = m_full

df_results = pd.DataFrame(rows, index=list(MODEL_FACTORIES))


# --------------------------------------------------------------------------- #
# Step 5 综合判断：按 F1 加权 + logit 平均，并选出综合阈值
# --------------------------------------------------------------------------- #
order = list(models)
raw_weights = np.array([max(df_results.loc[a, 'f1'], 0.01) for a in order])
ensemble_weights = dict(zip(order, (raw_weights / raw_weights.sum()).tolist()))

ensemble_logit = sum(ensemble_weights[a] * logit(oof_proba[a]) for a in order)
ensemble_proba = 1.0 / (1.0 + np.exp(-ensemble_logit))
ensemble_threshold, ensemble_f1 = best_threshold(Y, ensemble_proba)

_ens_pred = (ensemble_proba >= ensemble_threshold).astype(int)
ensemble_metrics = {
    'accuracy': accuracy_score(Y, _ens_pred),
    'balanced_accuracy': balanced_accuracy_score(Y, _ens_pred),
    'precision': precision_score(Y, _ens_pred, zero_division=0),
    'recall': recall_score(Y, _ens_pred, zero_division=0),
    'f1': ensemble_f1,
}


# --------------------------------------------------------------------------- #
# Step 6 兜底：仅用 URL 特征的模型
# 适用场景：目标页面是 JS 动态渲染的 SPA，或被反爬拦截，抓到的 HTML 里没有有效内容，
# 此时 43 个内容特征全为 0，用完整模型判断会严重误判（实测税务查验平台被判 100% 钓鱼）。
# --------------------------------------------------------------------------- #
URL_ONLY_FEATURES = [c for c in FEATURE_NAMES if c in URL_FEATURE_NAMES]
_x_url = X[URL_ONLY_FEATURES]

_url_proba = np.zeros(len(Y))
for _tr, _te in folds:
    _m = RandomForestClassifier(n_estimators=200, random_state=SEED, n_jobs=-1)
    _m.fit(_x_url.iloc[_tr], Y.iloc[_tr])
    _url_proba[_te] = _m.predict_proba(_x_url.iloc[_te])[:, 1]

url_only_threshold, url_only_f1 = best_threshold(Y, _url_proba)
_url_pred = (_url_proba >= url_only_threshold).astype(int)
url_only_metrics = {
    'accuracy': accuracy_score(Y, _url_pred),
    'balanced_accuracy': balanced_accuracy_score(Y, _url_pred),
    'precision': precision_score(Y, _url_pred, zero_division=0),
    'recall': recall_score(Y, _url_pred, zero_division=0),
    'f1': url_only_f1,
}

url_only_model = RandomForestClassifier(n_estimators=200, random_state=SEED, n_jobs=-1)
url_only_model.fit(_x_url, Y)



# --------------------------------------------------------------------------- #
# 打印训练摘要
# --------------------------------------------------------------------------- #
if __name__ == '__main__':
    pd.set_option('display.width', 200)
    print(f"数据：{len(df)} 行 × {len(FEATURE_NAMES)} 个特征"
          f"（含补充采集的真实合法样本 {augmented_rows} 条）"
          f"（内容 43 + URL {len(FEATURE_NAMES) - 43}），"
          f"钓鱼 {int((Y == 1).sum())} / 合法 {int((Y == 0).sum())}")
    print(df_results.round(4).to_string())
    print('各模型最优判定阈值：', {k: round(v, 2) for k, v in model_thresholds.items()})
    print('综合权重：', {k: round(v, 3) for k, v in ensemble_weights.items()})
    print(f'综合阈值：{ensemble_threshold:.2f}  综合 F1：{ensemble_f1:.4f}')
    print(f'仅 URL 兜底模型：阈值 {url_only_threshold:.2f}  F1 {url_only_f1:.4f}')

