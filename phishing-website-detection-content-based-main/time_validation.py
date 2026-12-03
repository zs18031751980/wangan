"""时间维度验证：用"当前真实钓鱼源"和"当前真实合法站点"检验模型的泛化能力。

背景：
    训练集来自 2022 年（phishtank + tranco 快照）。前面的基准都是同分布评估，
    无法回答"面对 2026 年的新钓鱼站点还能不能认出来"。

做法：
    1. 钓鱼样本：从 OpenPhish 公共 feed 拉取当前在线钓鱼 URL（实时更新）；
    2. 合法样本：使用 augment_legit_data.py 于 2026 年抓取的真实合法站点（augmented_legit.csv）；
    3. 对每个 URL 走与 App 相同的判定路径：
         - 能抓到有效 HTML → 完整模型（43 内容 + 19 URL 特征）
         - JS 页面 / 抓取失败 → 仅 URL 兜底模型
    4. 统计：钓鱼检出率（召回）、合法误报率（FPR）。

用法：
    .venv/bin/python time_validation.py                    # 默认 200 条
    .venv/bin/python time_validation.py --limit 300 --workers 8
    .venv/bin/python time_validation.py --feed /path/to/feed.txt
"""

import argparse
import concurrent.futures as futures
import os
import warnings
from collections import Counter
from urllib.parse import urlsplit

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup
from urllib3 import disable_warnings
from urllib3.exceptions import InsecureRequestWarning

import feature_extraction as fe
from external_signals import cert_age_days
from risk_rules import page_signals, rule_check
from url_features import url_feature_vector, URL_FEATURE_NAMES

warnings.filterwarnings('ignore')
disable_warnings(InsecureRequestWarning)

DATA_DIR = os.path.dirname(os.path.abspath(__file__))
OPENPHISH = 'https://openphish.com/feed.txt'

HEADERS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'),
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
}


def load_feed(path=None, limit=200):
    if path:
        with open(path, encoding='utf-8', errors='ignore') as f:
            urls = [ln.strip() for ln in f if ln.strip()]
    else:
        r = requests.get(OPENPHISH, headers=HEADERS, timeout=25)
        r.raise_for_status()
        urls = [ln.strip() for ln in r.text.splitlines() if ln.strip()]
    urls = [u for u in urls if u.startswith(('http://', 'https://'))]
    # 去重并做确定性抽样，保证可复现
    urls = sorted(set(urls))
    if len(urls) > limit:
        step = len(urls) / limit
        urls = [urls[int(i * step)] for i in range(limit)]
    return urls


def fetch(url, timeout=10, max_bytes=2_000_000):
    try:
        with requests.Session() as s:
            s.headers.update(HEADERS)
            r = s.get(url, timeout=timeout, verify=False, allow_redirects=True)
            ctype = (r.headers.get('Content-Type') or '').lower()
            if r.status_code != 200 or ('html' not in ctype and 'xml' not in ctype):
                return None
            return r.content[:max_bytes]
    except Exception:
        return None


def build_vector(content_bytes, url):
    """返回 (特征行, 内容是否可用)。"""
    soup = BeautifulSoup(content_bytes, 'html.parser')
    text = soup.get_text(' ', strip=True)
    content_ok = not (len(text) < 200 and not soup.find_all(['form', 'input', 'table']))
    values = list(fe.create_vector(soup)) + list(url_feature_vector(url))
    return values, content_ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=200)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--feed', default=None, help='本地 feed 文件（默认拉取 OpenPhish）')
    ap.add_argument('--legit-fetch', type=int, default=120,
                    help='额外抓取多少条近期合法站点，用于评估规则层误报')
    ap.add_argument('--out', default=os.path.join(DATA_DIR, 'results', 'time_validation.csv'))
    args = ap.parse_args()

    urls = load_feed(args.feed, args.limit)
    print(f'钓鱼样本：{len(urls)} 条（OpenPhish 当前 feed）')

    print('正在加载模型（首次约 20 秒）……')
    import machine_learning as ml

    feats = ml.FEATURE_NAMES
    rf_thr = float(ml.model_thresholds['RF'])
    url_thr = float(ml.url_only_threshold)
    rf = ml.models['RF']

    def host_of(u):
        return (urlsplit(u).hostname or '').lower()

    def judge(url):
        content = fetch(url)
        if content is None:
            # 抓不到页面：退回仅 URL 模型（与 App 行为一致）
            row = pd.DataFrame([url_feature_vector(url)], columns=URL_FEATURE_NAMES)
            p = float(ml.url_only_model.predict_proba(row)[0, 1])
            return {'url': url, 'fetched': 0, 'content_ok': 0, 'mode': 'url_only',
                    'prob': p, 'threshold': url_thr, 'verdict': int(p >= url_thr),
                    'rule_hit': 0, 'rule_reasons': '',
                    'cert_age_days': cert_age_days(host_of(url))}
        try:
            values, content_ok = build_vector(content, url)
        except Exception:
            return {'url': url, 'fetched': 1, 'content_ok': 0, 'mode': 'error',
                    'prob': np.nan, 'threshold': np.nan, 'verdict': 0,
                    'rule_hit': 0, 'rule_reasons': '', 'cert_age_days': None}

        # 规则层（与 App 一致）
        try:
            soup = BeautifulSoup(content, 'html.parser')
            sig = page_signals(soup, url)
            rule_hit, reasons = rule_check(sig)
        except Exception:
            rule_hit, reasons = False, []
        rule_hit = int(rule_hit)

        if content_ok:
            p = float(rf.predict_proba(pd.DataFrame([values], columns=feats))[0, 1])
            thr = rf_thr
            mode = 'full'
        else:
            row = pd.DataFrame([url_feature_vector(url)], columns=URL_FEATURE_NAMES)
            p = float(ml.url_only_model.predict_proba(row)[0, 1])
            thr = url_thr
            mode = 'url_only'
        cert_days = cert_age_days(host_of(url))
        return {'url': url, 'fetched': 1, 'content_ok': int(content_ok), 'mode': mode,
                'prob': p, 'threshold': thr, 'verdict': int(p >= thr),
                'rule_hit': rule_hit, 'rule_reasons': '；'.join(reasons),
                'cert_age_days': cert_days}

    rows = []
    with futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for i, res in enumerate(pool.map(judge, urls), 1):
            rows.append(res)
            if i % 50 == 0:
                print(f'  已处理 {i}/{len(urls)}', flush=True)

    phish = pd.DataFrame(rows)
    phish['verdict_any'] = ((phish['verdict'] == 1) | (phish['rule_hit'] == 1)).astype(int)
    phish.to_csv(args.out, index=False, encoding='utf-8-sig')

    # ---------- 近期合法样本（2026 年抓取） ----------
    aug = pd.read_csv(os.path.join(DATA_DIR, 'augmented_legit.csv'))
    aug = aug.sample(n=min(400, len(aug)), random_state=42)
    # 已有内容特征 + URL 特征，走完整模型
    from url_features import add_url_features
    aug_feat = add_url_features(aug)
    X_aug = aug_feat[feats]
    p_aug = rf.predict_proba(X_aug)[:, 1]
    legit_fpr = float((p_aug >= rf_thr).mean())

    # ---------- 近期合法样本的规则层误报 ----------
    legit_rule_fpr = float('nan')
    legit_rule_n = 0
    if args.legit_fetch > 0:
        legit_urls = aug['URL'].dropna().sample(
            n=min(args.legit_fetch, len(aug)), random_state=7).tolist()

        def check_legit(u):
            c = fetch(u, timeout=8)
            if c is None:
                return None
            try:
                soup = BeautifulSoup(c, 'html.parser')
                return int(rule_check(page_signals(soup, u))[0])
            except Exception:
                return None

        with futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            res = [x for x in pool.map(check_legit, legit_urls) if x is not None]
        if res:
            legit_rule_n = len(res)
            legit_rule_fpr = float(np.mean(res))

        legit_certs = [d for d in (cert_age_days(host_of(u)) for u in legit_urls) if d is not None]
        legit_cert_median = float(np.median(legit_certs)) if legit_certs else float('nan')
        legit_cert_new = float(np.mean([d < 30 for d in legit_certs])) if legit_certs else float('nan')

    certs = [d for d in phish.get('cert_age_days', []) if pd.notna(d)]
    cert_median = float(np.median(certs)) if certs else float('nan')
    cert_new_ratio = float(np.mean([d < 30 for d in certs])) if certs else float('nan')

    # ---------- 统计 ----------
    reachable = phish[phish['fetched'] == 1]
    summary = {
        '钓鱼样本总数': len(phish),
        '成功抓取页面': int((phish['fetched'] == 1).sum()),
        '内容可用(full)': int((phish['mode'] == 'full').sum()),
        '退回仅URL(url_only)': int((phish['mode'] == 'url_only').sum()),
        '检出率(全部样本)': float(phish['verdict'].mean()),
        '检出率(成功抓取)': float(reachable['verdict'].mean()) if len(reachable) else float('nan'),
        '检出率(完整模型)': float(phish[phish['mode'] == 'full']['verdict'].mean())
        if (phish['mode'] == 'full').any() else float('nan'),
        '规则层单独检出率': float(phish['rule_hit'].mean()),
        '模型+规则 检出率': float(phish['verdict_any'].mean()),
        '近期合法样本数': len(aug_feat),
        '近期合法误报率(模型)': legit_fpr,
        '近期合法规则层样本数': legit_rule_n,
        '近期合法误报率(规则层)': legit_rule_fpr,
        '钓鱼证书样本数': len(certs),
        '钓鱼证书年龄中位数(天)': cert_median,
        '钓鱼证书<30天占比': cert_new_ratio,
        '合法证书年龄中位数(天)': legit_cert_median if args.legit_fetch > 0 else float('nan'),
        '合法证书<30天占比': legit_cert_new if args.legit_fetch > 0 else float('nan'),
    }

    print('\n' + '=' * 60)
    for k, v in summary.items():
        print(f'{k:<20} {v:.4f}' if isinstance(v, float) else f'{k:<20} {v}')

    pd.DataFrame([summary]).to_csv(
        os.path.join(DATA_DIR, 'results', 'time_validation_summary.csv'),
        index=False, encoding='utf-8-sig')
    print(f'\n明细：{args.out}')
    print('汇总：results/time_validation_summary.csv')


if __name__ == '__main__':
    main()
