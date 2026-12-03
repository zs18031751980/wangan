"""运行时规则层：用页面内容里的"结构性强信号"补充模型。

为什么需要：
    时间维度验证发现，漏检的钓鱼页大多寄生在免费建站平台（github.io / vercel.app / gitbook.io 等）。
    这些域名的 URL 结构完全正常，模型只能依赖内容特征；
    但内容特征（43 个统计量）粒度有限，识别不了"表单提交到别的域名""页面挂着品牌 logo 但域名不符"。

    这些问题无法加入训练特征（原始 2022 数据集没有 HTML，无法回溯计算），
    因此做成**运行时规则**：抓取页面后即时计算，与模型结论并行展示，不参与训练。

用法：
    from risk_rules import page_signals, rule_check
    sig = page_signals(soup, url)
    hit, reasons = rule_check(sig)
"""

import re
from urllib.parse import urljoin, urlsplit

# 与 url_features 保持一致
HOSTING_PLATFORMS = (
    '.pages.dev', '.vercel.app', '.github.io', '.gitbook.io', '.web.app',
    '.firebaseapp.com', '.blogspot.com', '.netlify.app', '.glitch.me',
    '.herokuapp.com', '.azurewebsites.net', '.workers.dev', '.surge.sh',
    '.onrender.com', '.fly.dev', '.duckdns.org', '.no-ip.org', '.ngrok.io',
    '.trycloudflare.com', '.weebly.com', '.wixsite.com', '.godaddysites.com',
    '.sharepoint.com', '.notion.site', '.mystrikingly.com', '.webflow.io',
    '.repl.co', '.gitlab.io', '.bitbucket.io', '.readthedocs.io',
)

# 被仿冒概率最高的品牌关键词（出现在页面文本里、但不在域名中，即为可疑）
BRAND_WORDS = (
    'paypal', 'microsoft', 'office365', 'outlook', 'apple', 'icloud', 'google',
    'amazon', 'netflix', 'facebook', 'instagram', 'whatsapp', 'telegram',
    'alipay', 'taobao', 'wechat', 'weixin', 'unionpay', 'icbc', 'ccb', 'abchina',
    'bank', 'netbank', 'dhl', 'fedex', 'ups', 'steam', 'battlenet', 'binance',
    'coinbase', 'metamask', 'okx', 'huobi',
)

# 常见二级后缀，用于取"可注册域名"
_MULTI_SUFFIX = ('com.cn', 'net.cn', 'org.cn', 'gov.cn', 'edu.cn', 'co.uk',
                 'org.uk', 'com.tw', 'com.hk', 'co.jp', 'com.au', 'com.br')


def registrable_domain(host):
    host = (host or '').lower().strip('.')
    parts = host.split('.')
    if len(parts) < 2:
        return host
    last2 = '.'.join(parts[-2:])
    if last2 in _MULTI_SUFFIX and len(parts) >= 3:
        return '.'.join(parts[-3:])
    return last2


def is_platform_host(host):
    host = (host or '').lower()
    return any(host.endswith(p) for p in HOSTING_PLATFORMS)


def page_signals(soup, url):
    """从已解析的页面提取规则信号（全部为 0/1）。"""
    host = (urlsplit(url).hostname or '').lower()
    sig = {
        'platform_hosted': int(is_platform_host(host)),
        'has_password': int(soup.find('input', {'type': 'password'}) is not None),
        'cross_domain_form': 0,
        'brand_in_text': 0,
        'brand_mismatch': 0,
    }

    reg = registrable_domain(host)
    for form in soup.find_all('form'):
        action = (form.get('action') or '').strip()
        if not action or action.startswith(('javascript:', '#')):
            continue
        try:
            target_host = (urlsplit(urljoin(url, action)).hostname or '').lower()
        except Exception:
            continue
        if target_host and registrable_domain(target_host) != reg:
            sig['cross_domain_form'] = 1
            break

    title = soup.title.string if (soup.title and soup.title.string) else ''
    text = (title + ' ' + soup.get_text(' ', strip=True)[:8000]).lower()
    hits = [b for b in BRAND_WORDS if b in text]
    if hits:
        sig['brand_in_text'] = 1
        host_has = any(b in host for b in hits)
        sig['brand_mismatch'] = int(not host_has)

    return sig


def rule_check(sig):
    """根据信号给出规则层结论：(是否命中高风险, 命中的理由列表)。"""
    reasons = []
    if sig['platform_hosted'] and sig['has_password']:
        reasons.append('免费托管平台 + 密码输入框')
    if sig['platform_hosted'] and sig['brand_mismatch']:
        reasons.append('免费托管平台 + 页面含品牌词但域名不符')
    if sig['cross_domain_form'] and (sig['has_password'] or sig['brand_mismatch']):
        reasons.append('表单提交到其他域名，且页面含登录框/品牌词')
    if sig['brand_mismatch'] and sig['has_password']:
        reasons.append('页面含品牌词但域名不符 + 密码输入框')
    return bool(reasons), reasons
