import streamlit as st
from streamlit import cache_resource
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

choice = st.selectbox("请选择机器学习模型",
                 [
                     'Gaussian Naive Bayes', 'Support Vector Machine', 'Decision Tree', 'Random Forest',
                     'AdaBoost', 'Neural Network', 'K-Neighbours'
                 ]
                )

model = ml.nb_model

if choice == 'Gaussian Naive Bayes':
    model = ml.nb_model
    st.write('已选择 GNB 模型！')
elif choice == 'Support Vector Machine':
    model = ml.svm_model
    st.write('已选择 SVM 模型！')
elif choice == 'Decision Tree':
    model = ml.dt_model
    st.write('已选择 DT 模型！')
elif choice == 'Random Forest':
    model = ml.rf_model
    st.write('已选择 RF 模型！')
elif choice == 'AdaBoost':
    model = ml.ab_model
    st.write('已选择 AB 模型！')
elif choice == 'Neural Network':
    model = ml.nn_model
    st.write('已选择 NN 模型！')
else:
    model = ml.kn_model
    st.write('已选择 KN 模型！')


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
        verdict = None
        # 处理过程实时显示：获取网页 -> 提取特征 -> 模型预测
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
                    vector = [fe.create_vector(soup)]  # it should be 2d array, so I added []

                    status.update(label='③ 正在使用所选模型进行预测……')
                    verdict = int(model.predict(vector)[0])

                    status.update(label='检测完成', state='complete', expanded=False)

            except re.exceptions.Timeout:
                status.update(label='检测失败：请求超时', state='error')
                st.error('请求超时：目标网站响应太慢，或网址无法访问。请稍后重试，或确认网址是否正确。')
            except re.exceptions.RequestException as e:
                status.update(label='检测失败：请求异常', state='error')
                st.error(f'请求失败：{e}')

        if verdict is not None:
            if verdict == 0:
                st.success("该网页看起来是合法网站！")
                st.balloons()
            else:
                st.warning("警告！该网页可能是钓鱼网站！")
                st.snow()
