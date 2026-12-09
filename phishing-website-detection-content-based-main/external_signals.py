"""运行时外部信号：TLS 证书年龄。

背景：
    时间维度验证发现，漏检集中在免费托管平台，这类站点 URL 结构正常、内容又是 JS 前端。
    真实反钓鱼系统常用"域名/证书年龄"作为补充信号——新签发的证书在钓鱼站点中更常见。

现状：
    * TLS 证书年龄：本机可直接握手获取，可用（本模块实现）。
    * 域名注册年龄（RDAP）：在当前网络环境下 rdap.org 返回代理错误/404，暂不可用，故未实现。

说明：
    证书年龄**不参与模型训练**（2022 年的数据集无法回溯获取当时的证书），
    只在 App 里作为参考信息展示；同时"证书新签发 + 免费平台托管 + 密码框"会提高风险提示等级。
"""

import datetime
import os
import socket
import ssl
import tempfile
from functools import lru_cache


@lru_cache(maxsize=256)
def cert_age_days(host, timeout=6):
    """返回证书签发至今的天数；获取失败返回 None（不影响主流程）。"""
    host = (host or '').strip().lower()
    if not host:
        return None
    try:
        pem = ssl.get_server_certificate((host, 443), timeout=timeout)
        with tempfile.NamedTemporaryFile('w', suffix='.pem', delete=False) as f:
            f.write(pem)
            path = f.name
        try:
            info = ssl._ssl._test_decode_cert(path)
        finally:
            os.unlink(path)
        not_before = datetime.datetime.strptime(info['notBefore'], '%b %d %H:%M:%S %Y %Z')
        return max((datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - not_before).days, 0)
    except Exception:
        return None


def cert_signal(host):
    """把证书年龄转成 0/1/2 三档（0=未知, 1=新签发<30天, 2=较老）。"""
    days = cert_age_days(host)
    if days is None:
        return None, 0
    return days, (1 if days < 30 else 2)
