"""数据增强：抓取真实合法网站的"深层链接"样本，修正训练集中合法样本只有裸域名首页的偏差。

背景：
    tranco 列表里的合法 URL 全是 `http://domain.com` 这种裸域名首页（path_len 恒为 0），
    而钓鱼样本 99.5% 带路径。模型因此学到"带路径/多级子域 = 钓鱼"，
    真实网站的深层链接（如发票查验页）会被大幅误判。

做法：
    1. 从 tranco_list.csv 取前 N 个域名；
    2. 抓首页，解析出同一站点内的可点击链接，取 1~2 个深层链接；
    3. 对每条 URL 用现有 feature_extraction 提取 43 个内容特征；
    4. 保存为 augmented_legit.csv（与原始 CSV 同列，label=0），不改动原始数据。

用法：
    .venv/bin/python augment_legit_data.py --domains 200 --links 2 --workers 8
    .venv/bin/python augment_legit_data.py --domains 400 --out augmented_legit.csv
"""

import argparse
import concurrent.futures as futures
import os
import re
import sys
import threading
import time
from urllib.parse import urljoin, urlsplit

import pandas as pd
import requests
from bs4 import BeautifulSoup

from urllib3.exceptions import InsecureRequestWarning
from urllib3 import disable_warnings

import feature_extraction as fe

disable_warnings(InsecureRequestWarning)

DATA_DIR = os.path.dirname(os.path.abspath(__file__))

HEADERS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'),
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
}

SKIP_DOMAIN_HINTS = ('gtld-servers', 'nic.', 'iana.org', 'akamai', 'cloudflare',
                     'doubleclick', 'googleapis', 'gstatic')

_lock = threading.Lock()
_stats = {'ok': 0, 'fail': 0, 'links': 0}


def fetch(url, timeout=8, max_bytes=3_000_000):
    """抓取网页，返回 (html, final_url) 或 (None, None)。"""
    try:
        with requests.Session() as s:
            s.headers.update(HEADERS)
            r = s.get(url, timeout=timeout, verify=False, allow_redirects=True)
            if r.status_code != 200:
                return None, None
            ctype = (r.headers.get('Content-Type') or '').lower()
            if 'html' not in ctype and 'xml' not in ctype:
                return None, None
            content = r.content[:max_bytes]
            if len(content) < 200:
                return None, None
            return content, r.url
    except Exception:
        return None, None


def pick_internal_links(html, base_url, domain, limit=2):
    """从首页 HTML 里挑选同一站点内的深层链接。"""
    try:
        soup = BeautifulSoup(html, 'html.parser')
    except Exception:
        return []
    out, seen = [], set()
    for a in soup.find_all('a', href=True):
        href = a['href'].strip()
        if not href or href.startswith(('#', 'javascript:', 'mailto:', 'tel:')):
            continue
        try:
            full = urljoin(base_url, href)
            sp = urlsplit(full)
        except Exception:
            continue
        if sp.scheme not in ('http', 'https'):
            continue
        host = (sp.hostname or '').lower()
        if not host.endswith(domain):
            continue
        path = sp.path or '/'
        if path in ('', '/'):
            continue
        # 过滤明显的静态资源
        if re.search(r'\.(jpg|jpeg|png|gif|svg|css|js|pdf|zip|rar|mp4|mp3|ico|woff2?)$', path.lower()):
            continue
        clean = f'{sp.scheme}://{host}{path}'
        if clean in seen:
            continue
        seen.add(clean)
        out.append(clean)
        if len(out) >= limit:
            break
    return out


def crawl_domain(domain):
    """返回该域名下采集到的 (url, html) 列表：首页 + 若干深层链接。"""
    results = []
    home_html, home_url = fetch(f'https://{domain}')
    if home_html is None:
        home_html, home_url = fetch(f'http://{domain}')
    if home_html is None:
        with _lock:
            _stats['fail'] += 1
        return results

    results.append((home_url or f'https://{domain}', home_html))
    with _lock:
        _stats['ok'] += 1

    for link in pick_internal_links(home_html, home_url or f'https://{domain}', domain):
        html, final = fetch(link)
        if html is None:
            continue
        results.append((final or link, html))
        with _lock:
            _stats['links'] += 1
    return results


def build_rows(pairs, feature_cols):
    rows = []
    for url, html in pairs:
        try:
            soup = fe.create_soup(html.decode('utf-8', errors='ignore') if isinstance(html, bytes) else html)
            values = fe.create_vector(soup)
        except Exception:
            continue
        if len(values) != len(feature_cols):
            continue
        row = dict(zip(feature_cols, values))
        row['URL'] = url
        row['label'] = 0
        rows.append(row)
    return rows


def main():
    ap = argparse.ArgumentParser(description='抓取真实合法网站的深层链接样本')
    ap.add_argument('--domains', type=int, default=200, help='使用 tranco 前多少个域名')
    ap.add_argument('--links', type=int, default=2, help='每个域名最多再取几个深层链接')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--suffix', default=None,
                    help='只采集指定后缀的域名，逗号分隔，例如 gov.cn,edu.cn')
    ap.add_argument('--offset', type=int, default=0, help='跳过前 N 个域名（用于分批采集）')
    ap.add_argument('--out', default='augmented_legit.csv')
    args = ap.parse_args()

    tranco = pd.read_csv(os.path.join(DATA_DIR, 'tranco_list.csv'))
    tranco.columns = [c.strip() for c in tranco.columns]
    domains = [d.strip().lower() for d in tranco.iloc[:, 1].astype(str)]
    domains = [d for d in domains if d and not any(h in d for h in SKIP_DOMAIN_HINTS)]

    if args.suffix:
        suffixes = tuple(x.strip().lower() for x in args.suffix.split(',') if x.strip())
        domains = [d for d in domains if d.endswith(suffixes)]
        print(f'按后缀 {suffixes} 过滤后共 {len(domains)} 个域名')

    domains = domains[args.offset:args.offset + args.domains]

    legit = pd.read_csv(os.path.join(DATA_DIR, 'structured_data_legitimate.csv'))
    feature_cols = [c for c in legit.columns if c not in ('URL', 'label')]

    print(f'准备抓取 {len(domains)} 个域名，每个最多 {args.links} 个内链，并发 {args.workers}')

    all_pairs = []
    t0 = time.time()
    with futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(crawl_domain, d): d for d in domains}
        done = 0
        for fut in futures.as_completed(futs):
            done += 1
            try:
                all_pairs.extend(fut.result())
            except Exception:
                pass
            if done % 50 == 0:
                print(f'  进度 {done}/{len(domains)}，已获得 {len(all_pairs)} 个页面，'
                      f'耗时 {time.time() - t0:.0f}s', flush=True)

    print(f'抓取完成：成功域名 {_stats["ok"]}，失败 {_stats["fail"]}，'
          f'深层链接 {_stats["links"]}，共 {len(all_pairs)} 个页面')

    rows = build_rows(all_pairs, feature_cols)
    df = pd.DataFrame(rows).drop_duplicates(subset='URL')

    out_path = os.path.join(DATA_DIR, args.out)
    df.to_csv(out_path, index=False, encoding='utf-8-sig')

    depths = df['URL'].map(lambda u: len([p for p in urlsplit(str(u)).path.split('/') if p]))
    print(f'已保存 {len(df)} 条合法样本（其中带路径的深层链接 {int((depths > 0).sum())} 条，'
          f'平均路径深度 {depths.mean():.2f}）-> {out_path}')
    print(f'总耗时 {time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
