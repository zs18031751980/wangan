"""验证数据增强的效果：真实深层链接的误报率下降了多少，同时确认原数据性能没有退化。

对比两个模型：
    A. 原训练集（26585 行）
    B. 原训练集 + 增强的合法深层链接（augmented_legit.csv，按 URL 哈希 8:2 划分，仅用 80% 训练）

评估：
    1) 在留出的 20% 增强合法样本上，误报率（FPR）变化；
    2) 在原数据留出集（20%）上，F1 是否退化；
    3) 实测国家税务总局发票查验页的钓鱼概率。

用法：
    .venv/bin/python verify_augmentation.py
"""

import hashlib
import os
import warnings

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import f1_score, precision_score, recall_score
from sklearn.model_selection import train_test_split

from url_features import add_url_features, url_feature_vector, URL_FEATURE_NAMES

warnings.filterwarnings('ignore')

SEED = 42
DATA_DIR = os.path.dirname(os.path.abspath(__file__))
TAX_URL = 'https://inv-veri.chinatax.gov.cn/fpcygzfw/national-invoice-check'


def build(df):
    df = add_url_features(df)
    feats = [c for c in df.columns if c not in ('URL', 'label')]
    return df, df[feats], df['label']


def main():
    legit = pd.read_csv(os.path.join(DATA_DIR, 'structured_data_legitimate.csv'))
    phish = pd.read_csv(os.path.join(DATA_DIR, 'structured_data_phishing.csv'))
    orig = pd.concat([legit, phish], ignore_index=True)

    aug = pd.read_csv(os.path.join(DATA_DIR, 'augmented_legit.csv'))
    aug['_bucket'] = aug['URL'].map(
        lambda u: int(hashlib.md5(str(u).encode()).hexdigest(), 16) % 10)
    aug_train = aug[aug['_bucket'] < 8].drop(columns='_bucket')
    aug_test = aug[aug['_bucket'] >= 8].drop(columns='_bucket')

    # 原数据留出集（两个模型用同一划分，保证可比）
    orig_tr, orig_te = train_test_split(
        orig, test_size=0.2, random_state=SEED, stratify=orig['label'])

    _, X_tr, y_tr = build(orig_tr)
    _, X_te, y_te = build(orig_te)
    _, X_aug_tr, y_aug_tr = build(aug_train)
    _, X_aug_te, _ = build(aug_test)

    cols = list(X_tr.columns)
    X_aug_tr = X_aug_tr[cols]
    X_aug_te = X_aug_te[cols]

    def fit(X, y, n=200):
        m = RandomForestClassifier(n_estimators=n, random_state=SEED, n_jobs=-1)
        m.fit(X, y)
        return m

    print(f'原数据：{len(orig)} 行 | 增强样本：{len(aug)} 行'
          f'（训练 {len(aug_train)} / 留出测试 {len(aug_test)}）\n')

    model_a = fit(X_tr, y_tr)
    model_b = fit(pd.concat([X_tr, X_aug_tr]), pd.concat([y_tr, y_aug_tr]))

    # 1) 深层合法链接的误报率
    def fpr(model):
        p = model.predict_proba(X_aug_te[cols])[:, 1]
        return float((p >= 0.5).mean())

    # 2) 原数据性能
    def metrics(model):
        p = model.predict_proba(X_te[cols])[:, 1]
        pred = (p >= 0.5).astype(int)
        return (f1_score(y_te, pred, zero_division=0),
                precision_score(y_te, pred, zero_division=0),
                recall_score(y_te, pred, zero_division=0))

    # 3) 官方查验页（内容为空，用 0 填充内容特征）
    tax_row = {c: 0 for c in cols}
    tax_row.update(dict(zip(URL_FEATURE_NAMES, url_feature_vector(TAX_URL))))
    tax_X = pd.DataFrame([tax_row])[cols]

    rows = []
    for name, m in [('A 原训练集', model_a), ('B 原 + 增强', model_b)]:
        f1, p, r = metrics(m)
        rows.append({
            '模型': name,
            '深层合法链接误报率': fpr(m),
            '原数据 F1': f1,
            '原数据 精确率': p,
            '原数据 召回率': r,
            '税务查验页钓鱼概率': float(m.predict_proba(tax_X)[0, 1]),
        })

    out = pd.DataFrame(rows)
    pd.set_option('display.width', 200)
    print(out.to_string(index=False, float_format=lambda v: f'{v:.4f}'))
    out.to_csv(os.path.join(DATA_DIR, 'results', 'augmentation_check.csv'),
               index=False, encoding='utf-8-sig')
    print('\n结果已保存：results/augmentation_check.csv')


if __name__ == '__main__':
    main()
