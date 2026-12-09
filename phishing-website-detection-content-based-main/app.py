import json
import os

import matplotlib
import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st
from matplotlib import font_manager

import config

# 让图表中的中文正常显示
for _font in ('Noto Sans CJK SC', 'WenQuanYi Zen Hei', 'Source Han Sans SC',
              'Microsoft YaHei', 'SimHei', 'Droid Sans Fallback', 'PingFang SC'):
    if any(f.name == _font for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams['font.sans-serif'] = [_font]
        break
matplotlib.rcParams['axes.unicode_minus'] = False

st.set_page_config(page_title='钓鱼网站检测', page_icon='🛡️', layout='wide')


@st.cache_resource(show_spinner='正在加载模型（离线训练产物）……')
def get_predictor():
    from predictor import Predictor
    return Predictor()


@st.cache_data(show_spinner=False)
def load_raw_data():
    legit = pd.read_csv(config.DATA_LEGIT)
    phish = pd.read_csv(config.DATA_PHISH)
    aug = pd.read_csv(config.DATA_AUGMENT) if os.path.exists(config.DATA_AUGMENT) else None
    return legit, phish, aug


@st.cache_data(show_spinner=False)
def load_meta():
    with open(config.META_FILE, encoding='utf-8') as f:
        return json.load(f)


st.title('基于机器学习的钓鱼网站检测')
st.write('本应用为教学演示系统：抓取网页 → 提取 **43 个内容特征 + 24 个 URL 特征** → '
         '7 个模型打分 → 概率校准与风险分级。点击 _"项目详情"_ 查看方法、数据与评估结果。')

legit_df, phish_df, aug_df = load_raw_data()

with st.expander('项目详情'):
    st.subheader('方法')
    st.write('采用监督学习区分钓鱼网站与合法网站，特征由两部分组成：'
             '43 个网页内容特征（HTML 结构统计）+ 24 个 URL/域名特征'
             '（长度、子域层级、可疑顶级域、受限顶级域、免费托管平台、子域随机度等）。')
    st.write('采集与推理分离：训练离线完成并保存模型文件；在线服务只加载模型，'
             '采集经过 SSRF 防护、证书校验与资源限制。')

    st.subheader('数据集')
    st.write(f'原始数据：合法 **{len(legit_df)}** 条 / 钓鱼 **{len(phish_df)}** 条'
             '（PhishTank + Tranco，2022 年）。')
    if aug_df is not None:
        st.write(f'补充采集：**{len(aug_df)}** 条 2026 年真实合法站点（含深层链接），用于修正'
                 '“合法样本只有裸域名首页”的偏差。')

    labels = '钓鱼网站', '合法网站'
    phishing_rate = int(len(phish_df) / (len(phish_df) + len(legit_df)) * 100)
    sizes = [phishing_rate, 100 - phishing_rate]
    fig, ax = plt.subplots()
    ax.pie(sizes, explode=(0.1, 0), labels=labels, shadow=True, startangle=90, autopct='%1.1f%%')
    ax.axis('equal')
    st.pyplot(fig)

    number = st.slider('选择要显示的合法样本行数', 0, 100)
    st.dataframe(legit_df.head(number))
    st.download_button('下载数据集 (CSV)',
                       data=pd.concat([legit_df, phish_df]).to_csv(index=False).encode('utf-8'),
                       file_name='phishing_structured_data.csv', mime='text/csv')

    st.subheader('特征')
    st.write('• **43 个内容特征**：表单/密码框/iframe/脚本数量、文本长度等（已修复 `<img>` 与 `<image>` 口径不一致的问题）。')
    st.write('• **24 个 URL 特征**：长度、路径深度、可疑/受限顶级域、免费托管平台、子域熵等。')
    st.caption('训练与预测使用同一份特征规范（feature_spec.py），维度固定为 67，'
               '特征版本不匹配时拒绝加载模型。')

    st.subheader('评估结果（独立测试集，按域名分组，未参与任何选择）')
    try:
        meta = load_meta()
        metrics = meta.get('metrics', {})
        rows = []
        for abbr, m in metrics.items():
            rows.append({
                '模型': abbr,
                'F1': m.get('test_f1@thr'),
                '精确率': m.get('test_precision'),
                '召回率': m.get('test_recall'),
                'PR-AUC': m.get('test_pr_auc'),
                'ROC-AUC': m.get('test_roc_auc'),
            })
        res = pd.DataFrame(rows).set_index('模型').round(4)
        st.dataframe(res, width='stretch')
        st.bar_chart(res['F1'], height=300)
        split = meta.get('split', {})
        st.caption(f"训练 {split.get('train_rows')} 行 / 测试 {split.get('test_rows')} 行，"
                   f"域名重叠 {split.get('overlap_domains')}；"
                   f"模型版本 {meta.get('model_version')}，特征版本 {meta.get('feature_version')}。")
    except Exception as exc:  # 元数据缺失时不影响主功能
        st.info(f'尚未找到训练元数据：{exc}')

with st.expander('网址示例：'):
    st.write('_https://www.baidu.com/_')
    st.write('_https://www.xauat.site/_')
    st.write('_https://inv-veri.chinatax.gov.cn/fpcygzfw/national-invoice-check_')
    st.caption('提示：钓鱼网页生命周期很短，示例需定期更新。')

# ------------------------------------------------------------------ #
# 检测区
# ------------------------------------------------------------------ #
try:
    predictor = get_predictor()
except Exception as exc:
    st.error(f'模型加载失败：{exc}')
    st.stop()

url = st.text_input('请输入要检测的网址')
if st.button('开始检测'):
    if not url.strip():
        st.warning('请先输入一个网址。')
    else:
        with st.status('正在检测中……', expanded=True) as status:
            status.update(label='① 安全采集网页（校验地址、证书与响应大小）')
            result = predictor.predict(url.strip())
            if result.error:
                status.update(label=f'检测失败：{result.error}', state='error')
            else:
                status.update(label='② 提取 67 维特征并计算模型概率')
                status.update(label='③ 概率校准、规则检查与风险分级')
                status.update(label='检测完成', state='complete', expanded=False)

        if result.error:
            st.error(f'无法完成检测：{result.error}')
        else:
            prob = result.probability
            label_map = {'high': ('高风险', '钓鱼可能性'), 'low': ('低风险', '钓鱼可能性'),
                         'uncertain': ('不确定', '钓鱼可能性')}
            level_text, _ = label_map[result.risk_level]

            c1, c2, c3, c4 = st.columns(4)
            c1.metric('风险等级', level_text)
            c2.metric('钓鱼可能性（校准）', f'{prob * 100:.1f}%')
            c3.metric('网站可信度', f'{(1 - prob) * 100:.1f}%')
            basis_text = '完整特征' if result.basis == 'full' else '仅 URL 特征'
            if result.used_renderer:
                basis_text += '（已渲染）'
            c4.metric('判定依据', basis_text)

            st.progress(min(max(prob, 0.0), 1.0),
                        text=f'校准后的钓鱼概率：{prob * 100:.1f}%')

            if result.risk_level == 'high':
                st.error(f'该网站高度可疑，钓鱼可能性约 {prob * 100:.1f}%。')
                st.snow()
            elif result.risk_level == 'low':
                st.success(f'未发现明显钓鱼特征，钓鱼可能性约 {prob * 100:.1f}%。')
                st.balloons()
            else:
                if result.conflict:
                    st.warning(
                        f'证据冲突，无法确定：页面视角判定为 {prob * 100:.1f}%，'
                        f'域名视角仅 {result.url_probability * 100:.1f}%。建议人工复核。')
                else:
                    st.warning(f'证据不足，无法确定。钓鱼可能性约 {prob * 100:.1f}%，建议人工复核。')

            # 风险依据
            reasons = list(result.rule_reasons)
            if result.cert_age_days is not None and result.cert_age_days <= 3:
                reasons.append(f'TLS 证书仅 {result.cert_age_days} 天前签发')
            if result.redirects:
                reasons.append(f'发生 {result.redirects} 次重定向，最终地址：{result.final_url}')
            if reasons:
                st.markdown('**风险依据**')
                for r in reasons:
                    st.write(f'- {r}')

            st.info(f'安全建议：{result.advice}')

            with st.expander('各模型结果（原始分数 / 校准概率 / 阈值）'):
                st.dataframe(pd.DataFrame(result.model_rows), width='stretch', hide_index=True)

            with st.expander(f'特征贡献（{"SHAP" if result.explanation_method == "shap" else "近似"}，前 8 项）'):
                if result.explanations:
                    exp = pd.DataFrame(
                        [(n, round(c, 4), round(v, 4)) for n, c, v in result.explanations],
                        columns=['特征', '贡献', '当前值'])
                    st.dataframe(exp, width='stretch', hide_index=True)
                    st.caption('贡献为正表示该特征推高了"钓鱼"概率，为负则相反。')
                else:
                    st.write('解释不可用。')

            with st.expander('规则与外部信号明细'):
                sig = result.signals or {}
                st.write({
                    '托管在免费平台': '是' if sig.get('platform_hosted') else '否',
                    '含密码输入框': '是' if sig.get('has_password') else '否',
                    '表单提交到其他域名': '是' if sig.get('cross_domain_form') else '否',
                    '页面含品牌词但域名不符': '是' if sig.get('brand_mismatch') else '否',
                    'TLS 证书签发天数': result.cert_age_days if result.cert_age_days is not None else '获取失败',
                    '域名视角概率(%)': round(result.url_probability * 100, 1)
                    if result.url_probability == result.url_probability else '未计算',
                })
                if result.rule_reasons:
                    st.error('规则命中：' + '；'.join(result.rule_reasons))
                else:
                    st.caption('规则层未发现结构性风险特征。')
                st.caption(f'耗时约 {result.elapsed_ms} ms；最终地址 {result.final_url}')
