import streamlit as st
from streamlit import cache_resource
import math
import pandas as pd
import feature_extraction as fe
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

# col1, col2 = st.columns([1, 3])

st.title('基于机器学习的钓鱼网站检测')
st.write('本应用基于机器学习开发，仅用于教学演示。目标是通过网页内容数据（而非 URL）来检测钓鱼网站。'
         '点击下方的 _"项目详情"_ 可查看所用方法、数据集与特征集的说明。')


with st.expander("项目详情"):
    st.subheader('方法')
    st.write('采用_监督学习_对钓鱼网站与合法网站进行分类。'
             '整体基于内容的方法，重点关注网站的 HTML 内容。'
             '机器学习模型使用 scikit-learn 实现。'
             )
    st.write('本项目的数据集由作者自行构建，特征一部分来自文献，一部分基于人工分析。'
             '数据采集使用 requests 库，HTML 解析与特征提取使用 BeautifulSoup。')
    st.write('源码与数据集见下方 GitHub 链接：')
    st.write('_https://github.com/zs18031751980/wangan_')

    st.subheader('数据集')
    st.write('数据来源为 _"phishtank.org"_ 与 _"tranco-list.eu"_。')
    st.write('共 26584 个网站 ==> **_16060_ 个合法**网站 | **_10524_ 个钓鱼**网站')
    st.write('数据集构建于 2022 年 10 月。')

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
    st.write('仅使用基于内容的特征，未使用 URL 长度等基于 URL 的特征。'
             '大部分特征是在解析 HTML 后，通过 BeautifulSoup 的 find_all() 方法提取的。')

    st.subheader('结果')
    st.write('使用 scikit-learn 提供的 7 种分类器，并以 k 折交叉验证进行测试：'
             '先得到混淆矩阵，再计算各模型的 accuracy、precision、recall 指标。'
             '对比如下表：')
    st.table(ml.df_results)
    st.write('各模型的交叉验证准确率（accuracy）对比：')
    st.bar_chart(ml.df_results['accuracy'], height=320)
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

choice = st.selectbox("请选择主判定模型", list(MODEL_OPTIONS.keys()), index=3)
selected_abbr = MODEL_OPTIONS[choice]
model = ml.models[selected_abbr]
selected_accuracy = float(ml.df_results.loc[selected_abbr, 'accuracy'])
st.write(f'已选择 {selected_abbr}（{ml.model_full_names[selected_abbr]}）作为主判定模型，'
         f'该模型 5 折交叉验证准确率约 **{selected_accuracy * 100:.2f}%**。')


def phishing_score(model_instance, vector):
    """返回某个模型给出的“钓鱼可能性”，取值 0~1（越大越可疑）。"""
    if hasattr(model_instance, 'predict_proba'):
        proba = model_instance.predict_proba(vector)[0]
        classes = list(model_instance.classes_)
        return float(proba[classes.index(1)]) if 1 in classes else float(proba[-1])
    # LinearSVC 没有 predict_proba，这里把决策值经 sigmoid 映射到 0~1
    decision = float(model_instance.decision_function(vector)[0])
    return 1.0 / (1.0 + math.exp(-decision))


def risk_level(score):
    """把 0~1 的可疑度换算成风险等级。"""
    if score >= 0.8:
        return '高风险'
    if score >= 0.5:
        return '中风险'
    if score >= 0.2:
        return '低风险'
    return '极低风险'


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
        # 处理过程实时显示：获取网页 -> 提取特征 -> 7 个模型分别预测 -> 汇总
        with st.status('正在检测中……', expanded=True) as status:
            try:
                status.update(label=f'① 正在获取网页内容：{target}')
                response = re.get(target, verify=False, timeout=15)

                if response.status_code != 200:
                    status.update(label=f'获取失败：HTTP 状态码 {response.status_code}', state='error')
                    st.error(f"无法获取网页内容：HTTP 状态码 {response.status_code}")
                else:
                    status.update(label='② 正在解析 HTML 并提取页面特征……')
                    soup = BeautifulSoup(response.content, "html.parser")
                    # 用 DataFrame 传入，列名与训练时一致，避免 sklearn 的特征名警告
                    vector = pd.DataFrame([fe.create_vector(soup)], columns=ml.X.columns)

                    status.update(label='③ 正在用 7 个模型分别进行预测……')
                    for abbr, model_obj in ml.models.items():
                        p = phishing_score(model_obj, vector)
                        scores[abbr] = p
                        rows.append({
                            '模型': abbr,
                            '模型名称': ml.model_full_names[abbr],
                            '判定': '钓鱼' if p >= 0.5 else '合法',
                            '钓鱼可能性(%)': p * 100,
                            '交叉验证准确率(%)': float(ml.df_results.loc[abbr, 'accuracy']) * 100,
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

            # ----- 主判定模型：量化结果 ----- #
            col1, col2, col3, col4 = st.columns(4)
            col1.metric('主判定模型', selected_abbr)
            col2.metric('钓鱼可能性', f'{p_main * 100:.1f}%')
            col3.metric('网站可信度', f'{(1 - p_main) * 100:.1f}%')
            col4.metric('该模型准确率', f'{selected_accuracy * 100:.2f}%')
            st.progress(min(max(p_main, 0.0), 1.0),
                        text=f'风险评分：{p_main * 100:.1f}%（{risk_level(p_main)}，越接近 100% 越可疑）')
            if selected_accuracy < 0.8:
                st.caption(f'提示：{selected_abbr} 的交叉验证准确率仅 {selected_accuracy * 100:.2f}%，'
                           f'单看它的结论可靠性有限，建议参考下方的综合判断。')

            if p_main < 0.5:
                st.success(f"该网页看起来是合法网站，可信度约 {(1 - p_main) * 100:.1f}%。")
                st.balloons()
            else:
                st.warning(f"警告！该网页可能是钓鱼网站，钓鱼可能性约 {p_main * 100:.1f}%。")
                st.snow()

            # ----- 各模型判断效果对比 ----- #
            st.subheader('各模型判断效果对比')
            st.dataframe(
                result_df,
                width='stretch',
                column_config={
                    '钓鱼可能性(%)': st.column_config.ProgressColumn(
                        '钓鱼可能性(%)', format='%.1f%%', min_value=0, max_value=100),
                    '交叉验证准确率(%)': st.column_config.ProgressColumn(
                        '交叉验证准确率(%)', format='%.2f%%', min_value=0, max_value=100),
                },
            )
            phishing_votes = int((result_df['判定'] == '钓鱼').sum())
            st.caption(
                '说明：SVM 为线性 SVM，本身不输出概率，其“钓鱼可能性”由决策值经 sigmoid 映射得到，数值仅供参考；'
                '“交叉验证准确率”是该模型在 5 折交叉验证下的历史准确率，可用来判断这条结论有多可信。'
            )

            # ----- 综合判断：按各模型准确率加权 ----- #
            weights = result_df['交叉验证准确率(%)'].to_numpy(dtype=float) / 100
            probas = result_df['钓鱼可能性(%)'].to_numpy(dtype=float) / 100
            combined = float((probas * weights).sum() / weights.sum())

            st.subheader('综合判断（按各模型准确率加权）')
            sum1, sum2 = st.columns(2)
            sum1.metric('加权平均钓鱼可能性', f'{combined * 100:.1f}%')
            sum2.metric('综合网站可信度', f'{(1 - combined) * 100:.1f}%')
            st.progress(min(max(combined, 0.0), 1.0),
                        text=f'综合可疑度：{combined * 100:.1f}%（{risk_level(combined)}）')
            st.info(
                f'7 个模型中有 **{phishing_votes}** 个判为钓鱼网站；'
                f'按各模型交叉验证准确率加权后，该网站为钓鱼网站的可能性约 **{combined * 100:.1f}%**，'
                f'综合风险等级为 **{risk_level(combined)}**。'
            )

