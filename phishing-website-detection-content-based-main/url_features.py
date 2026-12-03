"""URL / 域名层面的特征提取（24 个）。

背景：原来的 43 个特征全是"网页内容"特征（有没有表单、div 数量等），
粒度太粗，10524 条钓鱼页只对应 323 种不同的特征向量，模型几乎无法区分。
这里从 URL 本身再提取 24 个特征，只依赖 CSV 里已有的 URL 列，无需重新抓取网页。

注意：这里**没有**使用 `is_https` 和 `brand_in_host` 两个特征，原因如下：
  * is_https：本数据集里合法的 tranco 站点都以 http:// 存储，https 样本只有 602 条且 100% 是钓鱼。
    这是采集方式造成的假特征，会把所有现代 https 网站误判为钓鱼（实测 xauat.site 从 15% 升到 75%）。
  * brand_in_host：本数据集的合法样本恰好都是知名品牌站点，导致"主机名含品牌词"反而指向合法，
    学到的是数据集的采样偏差而不是真实规律。若要做，应与官方域名白名单比对。
去掉这两个特征后，交叉验证 F1 几乎不变（0.9979 vs 0.9981）。

用法：
    from url_features import url_features, add_url_features, URL_FEATURE_NAMES
    feats = url_features("http://www.eki-net.con-xxx.qfuhtb.top/jp.php")
    df = add_url_features(df)          # df 需要有 'URL' 列
"""

import re
from urllib.parse import urlsplit

import numpy as np
import pandas as pd

# 钓鱼站点高频使用的顶级域
SUSPICIOUS_TLDS = {
    'top', 'xyz', 'tk', 'ml', 'ga', 'cf', 'gq', 'work', 'click', 'link', 'live',
    'online', 'buzz', 'icu', 'cam', 'rest', 'fun', 'monster', 'sbs', 'cfd',
    'shop', 'vip', 'win', 'loan', 'men', 'review', 'country', 'stream', 'support',
    'website', 'space', 'host', 'press', 'cyou', 'buzz',
}

# 登录/验证类敏感词
SENSITIVE_WORDS = {
    'login', 'signin', 'verify', 'secure', 'account', 'update', 'confirm',
    'password', 'wallet', 'auth', 'banking', 'unlock', 'billing', 'invoice',
    'recovery', 'support', 'service',
}

COMMON_SUBDOMAINS = {
    'www', 'm', 'mobile', 'wap', 'api', 'cdn', 'static', 'img', 'image', 'images',
    'assets', 'media', 'blog', 'shop', 'mail', 'app', 'admin', 'login', 'passport',
    'news', 'video', 'docs', 'help', 'support', 'download', 'open', 'dev', 'test',
}

IP_RE = re.compile(r'^\d{1,3}(?:\.\d{1,3}){3}$')

# 受限顶级域：注册需要资质审核，现实中极少被直接用于钓鱼（但站点被入侵后仍可能被利用，故只做特征、不做硬规则）
# 常见免费建站 / 静态托管平台：钓鱼常寄生于此（域名本身信誉高，仅靠 URL 结构难以识别）
HOSTING_PLATFORMS = (
    '.pages.dev', '.vercel.app', '.github.io', '.gitbook.io', '.web.app',
    '.firebaseapp.com', '.blogspot.com', '.netlify.app', '.glitch.me',
    '.herokuapp.com', '.azurewebsites.net', '.workers.dev', '.surge.sh',
    '.onrender.com', '.fly.dev', '.duckdns.org', '.no-ip.org', '.ngrok.io',
    '.trycloudflare.com', '.weebly.com', '.wixsite.com', '.godaddysites.com',
    '.sharepoint.com', '.notion.site', '.mystrikingly.com', '.webflow.io',
    '.repl.co', '.gitlab.io', '.bitbucket.io', '.readthedocs.io',
)

RESTRICTED_SUFFIXES = (
    '.gov', '.edu', '.mil', '.gov.cn', '.edu.cn', '.mil.cn',
    '.gov.tw', '.edu.tw', '.gov.hk', '.edu.hk', '.gov.mo', '.edu.mo',
)

URL_FEATURE_NAMES = [
    'url_len',          # URL 总长度
    'host_len',         # 主机名长度
    'path_len',         # 路径长度
    'host_dots',        # 主机名中点的个数
    'host_hyphens',     # 主机名中连字符个数
    'host_digits',      # 主机名中数字个数
    'host_labels',      # 主机名层级数（子域层数 + 2）
    'is_ip_host',       # 主机名是否为 IP
    'n_query_params',   # 查询参数个数
    'path_depth',       # 路径层级
    'tld_len',          # 顶级域长度
    'tld_suspicious',   # 顶级域是否属于可疑 TLD
    'has_punycode',     # 是否包含 xn--（同形异义域名）
    'has_at',           # URL 中是否包含 @
    'sensitive_words',  # URL 中出现的登录/验证类敏感词个数
    'digit_ratio',      # URL 中数字字符占比
    'url_hyphens',      # 整个 URL 中连字符个数
    'host_entropy',     # 主机名字符熵（随机域名通常更高）
    'tld_restricted',   # 是否受限顶级域（gov/edu/mil）
    'hosting_platform', # 是否托管在免费建站/云平台上（pages.dev / vercel.app / github.io 等）
    'sub_len',          # 子域部分（去掉可注册域名）的长度
    'sub_entropy',      # 子域字符熵（随机生成的子域更高）
    'sub_digit_ratio',  # 子域中数字占比
    'sub_common',       # 是否为常见子域（www / m / api / static 等）
]



def _empty():
    return dict.fromkeys(URL_FEATURE_NAMES, 0)


def _entropy(text):
    if not text:
        return 0.0
    n = len(text)
    return float(-sum((text.count(c) / n) * np.log2(text.count(c) / n) for c in set(text)))


def url_features(url):
    """从单个 URL 提取特征，返回 dict（键顺序与 URL_FEATURE_NAMES 一致）。"""
    u = str(url).strip()
    if not u or u.lower() == 'nan':
        return _empty()
    if '://' not in u:
        u = 'http://' + u

    try:
        sp = urlsplit(u)
        host = (sp.hostname or '').lower()
        path = sp.path or ''
        query = sp.query or ''
    except Exception:
        return _empty()

    labels = host.split('.') if host else []
    tld = labels[-1] if len(labels) >= 2 else ''
    sub = '.'.join(labels[:-2]) if len(labels) > 2 else ''
    sub_first = sub.split('.')[0] if sub else ''
    lower_u = u.lower()

    return {
        'url_len': len(u),
        'host_len': len(host),
        'path_len': len(path),
        'host_dots': host.count('.'),
        'host_hyphens': host.count('-'),
        'host_digits': sum(ch.isdigit() for ch in host),
        'host_labels': len(labels),
        'is_ip_host': int(bool(IP_RE.match(host))),
        'n_query_params': len([q for q in query.split('&') if q]),
        'path_depth': len([p for p in path.split('/') if p]),
        'tld_len': len(tld),
        'tld_suspicious': int(tld in SUSPICIOUS_TLDS),
        'has_punycode': int('xn--' in host),
        'has_at': int('@' in u),
        'sensitive_words': sum(1 for w in SENSITIVE_WORDS if w in lower_u),
        'digit_ratio': sum(ch.isdigit() for ch in u) / max(len(u), 1),
        'url_hyphens': u.count('-'),
        'host_entropy': round(_entropy(host), 4),
        'tld_restricted': int(any(host.endswith(sfx) for sfx in RESTRICTED_SUFFIXES)),
        'hosting_platform': int(any(host.endswith(p) for p in HOSTING_PLATFORMS)),
        'sub_len': len(sub),
        'sub_entropy': round(_entropy(sub), 4),
        'sub_digit_ratio': (sum(ch.isdigit() for ch in sub) / len(sub)) if sub else 0.0,
        'sub_common': int(sub_first in COMMON_SUBDOMAINS) if sub else 0,
    }



def add_url_features(df, url_col='URL'):
    """给 DataFrame 追加 24 个 URL 特征列（返回新对象，不修改入参）。"""
    feats = pd.DataFrame([url_features(u) for u in df[url_col]],
                         index=df.index, columns=URL_FEATURE_NAMES)
    return pd.concat([df, feats], axis=1)


def url_feature_vector(url):
    """按 URL_FEATURE_NAMES 顺序返回特征值列表（供模型直接推理用）。"""
    f = url_features(url)
    return [f[n] for n in URL_FEATURE_NAMES]
