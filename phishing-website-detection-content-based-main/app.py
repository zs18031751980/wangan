import streamlit as st
from streamlit import cache_resource
import math
import pandas as pd
import feature_extraction as fe
from url_features import url_feature_vector, url_features, URL_FEATURE_NAMES
from risk_rules import page_signals, rule_check
from external_signals import cert_age_days
from bs4 import BeautifulSoup
import requests as re
import matplotlib
import matplotlib.pyplot as plt
from matplotlib import font_manager
from urllib3.exceptions import InsecureRequestWarning
from urllib3 import disable_warnings


# 首次启动需要读取数据集并训练 7 个模型（约 20 秒），这里只在这一步显示进度提示
@cache_resource(show_spinner='正在加载数据集并训练模型，首次启动约需 20 秒，请稍候……')
def load_ml_package():
    import machine_learning
    return machine_learning


ml = load_ml_package()

# 让图表中的中文正常显示，否则中文会变成方框（Glyph missing from font(s) DejaVu Sans）
for _font in ('Noto Sans CJK SC', 'WenQuanYi Zen Hei', 'Source Han Sans SC',
              'Microsoft YaHei', 'SimHei', 'Droid Sans Fallback', 'PingFang SC'):
    if any(f.name == _font for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams['font.sans-serif'] = [_font]
        break
matplotlib.rcParams['axes.unicode_minus'] = False  # 负号正常显示

# 关闭 verify=False 产生的 InsecureRequestWarning 警告刷屏
disable_warnings(InsecureRequestWarning)

# 用浏览器请求头，避免被反爬直接 403（很多站点只认浏览器 UA）
BROWSER_HEADERS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'),
    'Accept': ('text/html,application/xhtml+xml,application/xml;q=0.9,'
               'image/avif,image/webp,*/*;q=0.8'),
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
    'Upgrade-Insecure-Requests': '1',
}


def http_error_hint(code):
    """把常见 HTTP 状态码翻译成用户能看懂的原因。"""
    return {
        400: '请求格式有误',
        401: '需要登录才能访问',
        403: '站点拒绝自动访问，可能有反爬或验证码保护',
        404: '页面不存在',
        405: '该地址不接受直接访问',
        429: '请求过于频繁，被站点限流',
        500: '目标站点内部错误',
        502: '目标站点网关错误',
        503: '目标站点暂时不可用',
        504: '目标站点响应超时',
    }.get(code, '目标站点返回了异常状态')


st.title('基于机器学习的钓鱼网站检测')
st.write('本应用基于机器学习开发，仅用于教学演示。目标是通过网页内容特征 + URL 特征来检测钓鱼网站。'
         '点击下方的 _"项目详情"_ 可查看所用方法、数据集与特征集的说明。')


with st.expander("项目详情"):
    st.subheader('方法')
    st.write('采用_监督学习_对钓鱼网站与合法网站进行分类。'
             f'特征由两部分组成：43 个网页内容特征（HTML 结构统计）+ {len(URL_FEATURE_NAMES)} 个 URL/域名特征。'
             '机器学习模型使用 scikit-learn 实现。'
             )
    st.write('本项目的数据集由作者自行构建，特征一部分来自文献，一部分基于人工分析。'
             '数据采集使用 requests 库，HTML 解析与特征提取使用 BeautifulSoup。')
    st.write('源码与数据集见下方 GitHub 链接：')
    st.write('_https://github.com/emre-kocyigit/phishing-website-detection-content-based_')

    st.subheader('数据集')
    st.write('数据来源为 _"phishtank.org"_ 与 _"tranco-list.eu"_。')
    st.write('共 26584 个网站 ==> **_16060_ 个合法**网站 | **_10524_ 个钓鱼**网站')
    st.write('数据集构建于 2022 年 10 月。')
    if getattr(ml, 'augmented_rows', 0):
        st.write(f'另补充采集了 **{ml.augmented_rows}** 条真实合法网站（含深层链接）的样本，标签为合法，'
                 '用于修正“合法样本都是裸域名首页”带来的偏差。')

    # ----- FOR THE PIE CHART ----- #
    labels = '钓鱼网站', '合法网站'
    phishing_rate = int(ml.phishing_df.shape[0] / (ml.phishing_df.shape[0] + ml.legitimate_df.shape[0]) * 100)
    legitimate_rate = 100 - phishing_rate
    sizes = [phishing_rate, legitimate_rate]
    explode = (0.1, 0)
    fig, ax = plt.subplots()
    ax.pie(sizes, explode=explode, labels=labels, shadow=True, startangle=90, autopct='%1.1f%%')
    ax.axis('equal')
    st.pyplot(fig)
    # ----- !!!!! ----- #

    st.write('特征 + URL + label ==> DataFrame')
    st.markdown('其中 label 为 1 表示钓鱼网站，为 0 表示合法网站')
    number = st.slider("选择要显示的行数", 0, 100)
    st.dataframe(ml.legitimate_df.head(number))


    @st.cache_data
    def convert_df(df):
        # IMPORTANT: Cache the conversion to prevent computation on every rerun
        return df.to_csv().encode('utf-8')

    csv = convert_df(ml.df)

    st.download_button(
        label="下载数据集 (CSV)",
        data=csv,
        file_name='phishing_legitimate_structured_data.csv',
        mime='text/csv',
    )

    st.subheader('特征')
    st.write(f'共 {len(ml.FEATURE_NAMES)} 个特征：')
    st.write('• **43 个内容特征** —— 解析 HTML 后通过 BeautifulSoup 的 find_all() 等方法统计'
             '（有无表单/密码框、div 数量、文本长度等）。')
    st.write(f'• **{len(URL_FEATURE_NAMES)} 个 URL 特征** —— 直接由 URL 计算（长度、子域层级、可疑顶级域、'
             '是否 IP 主机、是否 punycode、连字符与数字占比等）。')
    st.caption('加入 URL 特征的原因：原有的 43 个内容特征粒度过粗，10524 条钓鱼页只对应 '
               '323 种不同的特征向量，模型无法区分；加入 URL 特征后每条样本都可区分。')

    st.subheader('结果')
    st.write('使用 scikit-learn 提供的 7 种分类器，以 5 折交叉验证测试，'
             '并用 out-of-fold 概率扫描判定阈值，取 F1 最优的阈值。'
             '对比如下表：')
    st.table(ml.df_results)
    st.write('各模型交叉验证 F1 对比：')
    st.bar_chart(ml.df_results['f1'], height=320)
    st.write('NB --> Gaussian Naive Bayes')
    st.write('SVM --> Support Vector Machine')
    st.write('DT --> Decision Tree')
    st.write('RF --> Random Forest')
    st.write('AB --> AdaBoost')
    st.write('NN --> Neural Network')
    st.write('KN --> K-Neighbours')

with st.expander('网址示例：'):
    st.write('_https://baike.xauat.site/zh/wiki/home_')
    st.write('_https://www.xauat.site/_')
    st.write('_https://gpt.xauat.site/chat_')
    st.caption('提示：钓鱼网页的生命周期很短，因此这些示例网址需要及时更新。')

MODEL_OPTIONS = {
    'Gaussian Naive Bayes': 'NB',
    'Support Vector Machine': 'SVM',
    'Decision Tree': 'DT',
    'Random Forest': 'RF',
    'AdaBoost': 'AB',
    'Neural Network': 'NN',
    'K-Neighbours': 'KN',
}

# 默认选 F1 最高的模型
_default_key = max(ml.df_results['f1'].to_dict(), key=ml.df_results['f1'].to_dict().get)
_default_index = list(MODEL_OPTIONS.values()).index(_default_key)

choice = st.selectbox("请选择主判定模型", list(MODEL_OPTIONS.keys()), index=_default_index)
selected_abbr = MODEL_OPTIONS[choice]
model = ml.models[selected_abbr]
selected_f1 = float(ml.df_results.loc[selected_abbr, 'f1'])
selected_thr = float(ml.model_thresholds[selected_abbr])
st.write(f'已选择 {selected_abbr}（{ml.model_full_names[selected_abbr]}）作为主判定模型，'
         f'该模型 5 折交叉验证 F1 约 **{selected_f1 * 100:.2f}%**，判定阈值 **{selected_thr:.2f}**。')


def phishing_score(model_instance, vector):
    """返回某个模型给出的“钓鱼可能性”，取值 0~1（越大越可疑）。"""
    if hasattr(model_instance, 'predict_proba'):
        proba = model_instance.predict_proba(vector)[0]
        classes = list(model_instance.classes_)
        return float(proba[classes.index(1)]) if 1 in classes else float(proba[-1])
    # LinearSVC 没有 predict_proba，这里把决策值经 sigmoid 映射到 0~1
    decision = float(model_instance.decision_function(vector)[0])
    return 1.0 / (1.0 + math.exp(-decision))


def logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def risk_label(p, threshold):
    """根据概率与判定阈值给出风险等级。"""
    if p >= max(threshold, 0.8):
        return '高风险'
    if p >= threshold:
        return '中风险'
    if p >= threshold * 0.5:
        return '低风险'
    return '极低风险'


def build_feature_vector(soup, url):
    """拼出与训练完全一致的特征：43 个内容特征 + URL 特征。"""
    values = list(fe.create_vector(soup)) + list(url_feature_vector(url))
    if len(values) != len(ml.FEATURE_NAMES):
        raise ValueError(f'特征数量不一致：得到 {len(values)}，模型需要 {len(ml.FEATURE_NAMES)}')
    return pd.DataFrame([values], columns=ml.FEATURE_NAMES)


url = st.text_input('请输入要检测的网址')
# check the url is valid or not
if st.button('开始检测'):
    target = url.strip()
    if not target:
        st.warning('请先输入一个网址。')
    else:
        # 没写协议时默认补 https，避免 MissingSchema，并减少一次跳转带来的延迟
        if not target.startswith(('http://', 'https://')):
            target = 'https://' + target

        rows = []
        scores = {}
        page_note = None
        content_ok = True
        rule_hit = False
        rule_reasons = []
        _url_feat = url_features(target)
        _host = (target.split('//')[-1].split('/')[0]).split(':')[0].lower()
        _cert_days = cert_age_days(_host)
        # 训练集的合法样本都是"裸域名首页"（无路径、2 级域名），深层链接/多级子域可能被偏严地判为钓鱼
        deep_url = _url_feat['path_depth'] > 0 or _url_feat['host_labels'] > 2
        # 处理过程实时显示：获取网页 -> 提取特征 -> 7 个模型分别预测 -> 汇总
        with st.status('正在检测中……', expanded=True) as status:
            try:
                status.update(label=f'① 正在获取网页内容：{target}')
                response = re.get(target, headers=BROWSER_HEADERS, verify=False, timeout=15)

                if response.status_code != 200:
                    hint = http_error_hint(response.status_code)
                    status.update(label=f'获取失败：HTTP {response.status_code}（{hint}）', state='error')
                    st.error(f'无法获取网页内容：HTTP {response.status_code} —— {hint}。')
                else:
                    status.update(label=f'② 正在解析 HTML，提取 43 个内容特征 + {len(URL_FEATURE_NAMES)} 个 URL 特征……')
                    soup = BeautifulSoup(response.content, "html.parser")
                    vector = build_feature_vector(soup, target)

                    _sig = page_signals(soup, target)
                    rule_hit, rule_reasons = rule_check(_sig)

                    visible_text = soup.get_text(' ', strip=True)
                    if len(visible_text) < 200 and not soup.find_all(['form', 'input', 'table']):
                        content_ok = False
                        page_note = (f'该页面正文仅 {len(visible_text)} 个字符，且没有表单元素，'
                                     '很可能是 JavaScript 动态渲染的单页应用；'
                                     '此时内容特征基本为空，结论主要由 URL 特征决定。')

                    status.update(label='③ 正在用 7 个模型分别进行预测……')
                    for abbr, model_obj in ml.models.items():
                        p = phishing_score(model_obj, vector)
                        scores[abbr] = p
                        thr = float(ml.model_thresholds[abbr])
                        rows.append({
                            '模型': abbr,
                            '模型名称': ml.model_full_names[abbr],
                            '钓鱼可能性(%)': p * 100,
                            '判定阈值(%)': thr * 100,
                            '判定': '钓鱼' if p >= thr else '合法',
                            '交叉验证F1(%)': float(ml.df_results.loc[abbr, 'f1']) * 100,
                        })

                    status.update(label='④ 正在汇总各模型结果……')
                    status.update(label='检测完成', state='complete', expanded=False)

            except re.exceptions.Timeout:
                status.update(label='检测失败：请求超时', state='error')
                st.error('请求超时：目标网站响应太慢，或网址无法访问。请稍后重试，或确认网址是否正确。')
            except re.exceptions.RequestException as e:
                status.update(label='检测失败：请求异常', state='error')
                st.error(f'请求失败：{e}')

        if rows:
            result_df = pd.DataFrame(rows).set_index('模型')
            p_main = scores[selected_abbr]
            verdict_main = p_main >= selected_thr
            phishing_votes = int((result_df['判定'] == '钓鱼').sum())

            # ----- 内容特征不可用：改用仅 URL 特征的兜底模型 ----- #
            if not content_ok:
                url_df = pd.DataFrame([url_feature_vector(target)], columns=URL_FEATURE_NAMES)
                p_url = float(ml.url_only_model.predict_proba(url_df)[0, 1])
                url_thr = float(ml.url_only_threshold)
                verdict_url = p_url >= url_thr

                st.warning(f'⚠ 内容特征不可用：{page_note}')

                col1, col2, col3, col4 = st.columns(4)
                col1.metric('判定依据', '仅 URL 特征')
                col2.metric('钓鱼可能性', f'{p_url * 100:.1f}%')
                col3.metric('网站可信度', f'{(1 - p_url) * 100:.1f}%')
                col4.metric('该模型F1', f'{ml.url_only_f1 * 100:.2f}%')
                st.progress(min(max(p_url, 0.0), 1.0),
                            text=f'风险评分：{p_url * 100:.1f}%（{risk_label(p_url, url_thr)}，'
                                 f'判定阈值 {url_thr:.2f}）')

                if verdict_url:
                    st.warning(f'警告！该网页可能是钓鱼网站，钓鱼可能性约 {p_url * 100:.1f}%'
                               f'（超过仅 URL 模型的判定阈值 {url_thr:.2f}）。')
                    st.snow()
                    if deep_url:
                        st.caption('注意：训练集中的合法样本都是“裸域名首页”（无路径、2 级域名），'
                                   '该网址包含路径或子域，模型可能把“非首页 URL”误判为钓鱼，建议人工复核。')
                else:
                    st.success(f'该网页看起来是合法网站，可信度约 {(1 - p_url) * 100:.1f}%'
                               f'（未达到仅 URL 模型的判定阈值 {url_thr:.2f}）。')
                    st.balloons()
                    if _cert_days is not None and _cert_days <= 3:
                        st.warning(f'外部信号：该站点 TLS 证书仅 {_cert_days} 天前签发。'
                                   '2026 年实时钓鱼样本中 53% 的证书不足 3 天，合法站点仅 1.4%，建议人工复核。')

                st.caption(
                    f'仅 URL 模型（Random Forest，{len(URL_FEATURE_NAMES)} 个 URL 特征）的 5 折交叉验证：'
                    f'F1 {ml.url_only_f1 * 100:.2f}%、'
                    f'准确率 {ml.url_only_metrics["accuracy"] * 100:.2f}%、'
                    f'召回率 {ml.url_only_metrics["recall"] * 100:.2f}%。'
                    '由于拿不到页面内容，下面的 7 模型结果不作为结论。'
                )
            else:
                # ----- 主判定模型：量化结果 ----- #
                col1, col2, col3, col4 = st.columns(4)
                col1.metric('主判定模型', selected_abbr)
                col2.metric('钓鱼可能性', f'{p_main * 100:.1f}%')
                col3.metric('网站可信度', f'{(1 - p_main) * 100:.1f}%')
                col4.metric('该模型F1', f'{selected_f1 * 100:.2f}%')
                st.progress(min(max(p_main, 0.0), 1.0),
                            text=f'风险评分：{p_main * 100:.1f}%（{risk_label(p_main, selected_thr)}，'
                                 f'判定阈值 {selected_thr:.2f}）')

                if verdict_main:
                    st.warning(f"警告！该网页可能是钓鱼网站，钓鱼可能性约 {p_main * 100:.1f}%"
                               f"（超过该模型判定阈值 {selected_thr:.2f}）。")
                    st.snow()
                    if deep_url:
                        st.caption('注意：训练集中的合法样本都是“裸域名首页”（无路径、2 级域名），'
                                   '该网址包含路径或子域，模型可能把“非首页 URL”误判为钓鱼，建议人工复核。')
                else:
                    st.success(f"该网页看起来是合法网站，可信度约 {(1 - p_main) * 100:.1f}%"
                               f"（未达到该模型判定阈值 {selected_thr:.2f}）。")
                    st.balloons()
                    if rule_hit:
                        st.warning('但规则层发现可疑结构，模型结论可能偏乐观，建议人工复核：'
                                   + '；'.join(rule_reasons) + '。')
                    if _cert_days is not None and _cert_days <= 3:
                        st.warning(f'外部信号：该站点 TLS 证书仅 {_cert_days} 天前签发。'
                                   '2026 年实时钓鱼样本中 53% 的证书不足 3 天，合法站点仅 1.4%，建议人工复核。')

                with st.expander('规则层 / 外部信号（与模型并行，不参与训练）'):
                    _s = _sig
                    st.write({'TLS 证书签发天数': f'{_cert_days} 天' if _cert_days is not None else '获取失败'})
                    if _cert_days is not None and _cert_days < 30:
                        st.caption('证书 30 天内新签发。钓鱼站点常使用新证书，但正规站点（如 Let\'s Encrypt 自动续期）也常见，'
                                   '仅作参考，不作为判定依据。')
                    st.write({
                        '托管在免费平台': '是' if _s['platform_hosted'] else '否',
                        '含密码输入框': '是' if _s['has_password'] else '否',
                        '表单提交到其他域名': '是' if _s['cross_domain_form'] else '否',
                        '页面含品牌词但域名不符': '是' if _s['brand_mismatch'] else '否',
                    })
                    if rule_hit:
                        st.error('规则命中：' + '；'.join(rule_reasons))
                    else:
                        st.caption('规则层未发现结构性风险特征。')

            # ----- 各模型判断效果对比 ----- #
            st.subheader('各模型判断效果对比')
            st.dataframe(
                result_df,
                width='stretch',
                column_config={
                    '钓鱼可能性(%)': st.column_config.ProgressColumn(
                        '钓鱼可能性(%)', format='%.1f%%', min_value=0, max_value=100),
                    '判定阈值(%)': st.column_config.NumberColumn('判定阈值(%)', format='%.0f%%'),
                    '交叉验证F1(%)': st.column_config.ProgressColumn(
                        '交叉验证F1(%)', format='%.2f%%', min_value=0, max_value=100),
                },
            )
            if not content_ok:
                st.caption('注意：本次内容特征为空，上表中 7 个模型的数值不可信，仅作参考。')
            st.caption(
                '说明：SVM 为线性 SVM，本身不输出概率，其“钓鱼可能性”由决策值经 sigmoid 映射得到；'
                '“判定阈值”是使该模型 F1 最高的阈值（用 5 折交叉验证的 out-of-fold 概率扫描得到），'
                '不是固定的 0.5。'
            )

            # ----- 综合判断：F1 加权 + logit 平均（仅在内容特征可用时给出） ----- #
            if content_ok:
                weights = ml.ensemble_weights
                combined_logit = sum(weights[a] * logit(scores[a]) for a in weights)
                combined = 1.0 / (1.0 + math.exp(-combined_logit))
                ens_thr = float(ml.ensemble_threshold)
                verdict_ens = combined >= ens_thr

                st.subheader('综合判断（F1 加权 + 对数几率平均）')
                sum1, sum2, sum3 = st.columns(3)
                sum1.metric('加权钓鱼可能性', f'{combined * 100:.1f}%')
                sum2.metric('综合网站可信度', f'{(1 - combined) * 100:.1f}%')
                sum3.metric('综合判定', '钓鱼' if verdict_ens else '合法')
                st.progress(min(max(combined, 0.0), 1.0),
                            text=f'综合可疑度：{combined * 100:.1f}%'
                                 f'（{risk_label(combined, ens_thr)}，综合判定阈值 {ens_thr:.2f}）')
                st.info(
                    f'7 个模型中有 **{phishing_votes}** 个判为钓鱼网站；'
                    f'按各模型 F1 加权、对数几率平均后，该网站为钓鱼网站的可能性约 '
                    f'**{combined * 100:.1f}%**（综合判定阈值 {ens_thr:.2f}）。'
                )
            if content_ok:
                with st.expander('查看综合权重与各模型贡献'):
                    w_df = pd.DataFrame({
                        '模型': list(weights.keys()),
                        '权重': [w * 100 for w in weights.values()],
                        '钓鱼可能性(%)': [scores[a] * 100 for a in weights],
                    })
                    st.dataframe(w_df, width='stretch', hide_index=True,
                                 column_config={
                                     '权重': st.column_config.ProgressColumn(
                                         '权重(%)', format='%.2f%%', min_value=0, max_value=100),
                                     '钓鱼可能性(%)': st.column_config.NumberColumn(
                                         '钓鱼可能性(%)', format='%.1f%%'),
                                 })
                    st.caption('权重来自各模型 5 折交叉验证的 F1（个别模型 F1 很低时按 0.01 兜底），'
                               '近似均匀是因为绝大多数模型的 F1 都在 0.98 以上。')
