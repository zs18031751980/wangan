"""特征规范：统一训练与预测的特征名称、顺序、维度，并修复历史数据的图片特征口径。

约定
----
* 顺序固定为：43 个内容特征（与原始 CSV 表头一致）+ 24 个 URL 特征（url_features.URL_FEATURE_NAMES）；
* 任何阶段（离线训练 / 在线预测）都必须通过本模块构造特征，禁止手写列表；
* 版本号见 config.FEATURE_VERSION，模型元数据中会记录，不匹配则拒绝加载。

历史数据修复
------------
2022 年的数据是用旧版函数抽取的，`has_image` / `number_of_images` 统计的是 `<image>` 标签，
而真实网页几乎只用 `<img>`，导致这两个特征在 26585 条样本里只有 0.92%（has_image）和 1.56%（number_of_images）非零，而含 <img> 的样本占 54.5%。
由于原始 HTML 已不可得，这里用同表里的 `number_of_img`（统计正确）回填，保持语义一致。
"""

from __future__ import annotations

import csv

import pandas as pd

import config
import feature_extraction as fe
from url_features import URL_FEATURE_NAMES as URL_FEATURES


def _read_content_feature_names():
    with open(config.DATA_LEGIT, newline="", encoding="utf-8") as f:
        header = next(csv.reader(f))
    names = [c for c in header if c not in ("URL", "label")]
    if len(names) != 43:
        raise RuntimeError(f"内容特征数量异常：期望 43，实际 {len(names)}")
    return names


CONTENT_FEATURE_NAMES = _read_content_feature_names()
URL_FEATURE_NAMES = list(URL_FEATURES)
ALL_FEATURE_NAMES = CONTENT_FEATURE_NAMES + URL_FEATURE_NAMES          # 43 + 24 = 67

LEGACY_IMAGE_FIXES = ("has_image", "number_of_images")


def build_content_values(soup):
    values = list(fe.create_vector(soup))
    if len(values) != len(CONTENT_FEATURE_NAMES):
        raise RuntimeError(f"内容特征数量不一致：{len(values)} != {len(CONTENT_FEATURE_NAMES)}")
    return values


def build_feature_row(soup, url):
    """构造一行特征（dict），键顺序为 ALL_FEATURE_NAMES。"""
    from url_features import url_features

    content = build_content_values(soup)
    url_feats = url_features(url)
    row = dict(zip(CONTENT_FEATURE_NAMES, content))
    row.update({name: url_feats[name] for name in URL_FEATURE_NAMES})
    return row


def build_feature_frame(soup, url):
    row = build_feature_row(soup, url)
    return pd.DataFrame([[row[n] for n in ALL_FEATURE_NAMES]], columns=ALL_FEATURE_NAMES)


def repair_legacy_features(df: pd.DataFrame) -> pd.DataFrame:
    """把旧数据里失效的图片特征按 number_of_img 回填（幂等）。"""
    df = df.copy()
    has_img_col = "number_of_img"
    if has_img_col not in df.columns:
        return df
    if "has_image" in df.columns:
        df["has_image"] = (df[has_img_col] > 0).astype(int)
    if "number_of_images" in df.columns:
        # 旧口径只数 <image>；用 img 数量回填，并保留原有 <image>/<meta> 的计数
        df["number_of_images"] = df[has_img_col] + df["number_of_images"].fillna(0).astype(int)
    return df


def assert_schema(columns, *, strict_order=True):
    """校验特征列与规范一致，防止训练/推理特征错位。"""
    cols = list(columns)
    if len(cols) != len(ALL_FEATURE_NAMES):
        raise AssertionError(f"特征维度不一致：{len(cols)} != {len(ALL_FEATURE_NAMES)}")
    if strict_order and cols != ALL_FEATURE_NAMES:
        mismatched = [i for i, (a, b) in enumerate(zip(cols, ALL_FEATURE_NAMES)) if a != b]
        raise AssertionError(f"特征顺序不一致，首个差异位置：{mismatched[:5]}")
    return True
