"""数据集构建：合并原始/增强样本、修复历史特征、生成域名分组。

对外接口
--------
load_dataset() -> (df, X, y, groups)
    df      : 含 URL / label / 全部特征的 DataFrame
    groups  : 可注册域名（用于域名分组交叉验证，避免同一网站跨集合泄漏）
"""

from __future__ import annotations

import pandas as pd

import config
from feature_spec import ALL_FEATURE_NAMES, assert_schema, repair_legacy_features
from risk_rules import registrable_domain
from url_features import add_url_features


def _read(path):
    return pd.read_csv(path)


def host_of(url):
    text = str(url).strip().lower()
    if "://" in text:
        text = text.split("://", 1)[1]
    return text.split("/", 1)[0].split(":", 1)[0]


def load_dataset(*, use_augment=True, repair=True):
    legit = _read(config.DATA_LEGIT)
    phish = _read(config.DATA_PHISH)
    df = pd.concat([legit, phish], ignore_index=True)

    if use_augment:
        try:
            aug = pd.read_csv(config.DATA_AUGMENT)
            df = pd.concat([df, aug.reindex(columns=df.columns)], ignore_index=True)
        except FileNotFoundError:
            pass

    if repair:
        df = repair_legacy_features(df)

    df = add_url_features(df)
    df = df.drop_duplicates(subset=["URL"]).reset_index(drop=True)

    missing = [c for c in ALL_FEATURE_NAMES if c not in df.columns]
    if missing:
        raise RuntimeError(f"缺少特征列：{missing[:5]}")

    X = df[ALL_FEATURE_NAMES]
    y = df["label"].astype(int)
    groups = df["URL"].map(lambda u: registrable_domain(host_of(u)))

    assert_schema(X.columns)
    return df, X, y, groups


def describe(df):
    return {
        "rows": int(len(df)),
        "phishing": int((df["label"] == 1).sum()),
        "legitimate": int((df["label"] == 0).sum()),
        "domains": int(df["URL"].map(lambda u: registrable_domain(host_of(u))).nunique()),
        "features": int(len(ALL_FEATURE_NAMES)),
    }
