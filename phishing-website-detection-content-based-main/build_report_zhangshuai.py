"""成员2（张帅，网页内容与 URL 特征工程）个人版大作业报告。

前三部分与小组统一文本一致（直接复用 build_report_docx.build_body_common），
第四至第六部分按成员2的分工重写，重点描述特征工程。
"""

import os

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Inches, Pt

import build_report_docx as base
from build_report_docx import (BODY, H1, add_figure, add_page_number_footer,
                               add_table, bullet, h1, h2, para, set_run)

OUT = os.path.join(base.BASE, 'docs', '课程作业报告_张帅_成员2_特征工程.docx')
FIG_IMP = os.path.join(base.BASE, 'docs', '图_特征重要性.png')


def build_cover(doc):
    for _ in range(3):
        doc.add_paragraph()

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run('课 程 作 业 报 告')
    set_run(r, east=H1, size=26, bold=True)
    p.paragraph_format.space_after = Pt(24)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run('基于机器学习的钓鱼网站检测系统')
    set_run(r, east=H1, size=22, bold=True)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run('个人报告：网页内容与 URL 特征工程')
    set_run(r, east=H1, size=15, bold=False)

    for _ in range(3):
        doc.add_paragraph()

    for label, value in (('姓    名', '张 帅'), ('学    号', '____________'),
                         ('专业班级', '____________'),
                         ('小组分工', '成员2 · 网页内容与 URL 特征工程'),
                         ('指导教师', '____________'), ('提交日期', '____________')):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(9)
        r = p.add_run(f'{label}：{value}')
        set_run(r, east=BODY, size=14)

    doc.add_page_break()


def section4(doc):
    h1(doc, '四、研究方法与技术路线')
    h2(doc, '4.1 研究方法')
    para(doc, '本人在小组中为成员2，负责网页内容与 URL 特征工程，主要文件为 features.py、'
              'url_features.py 和 feature_spec.py。特征部分按“梳理原有特征 → 分析可用的 URL 信号 → '
              '设计并验证新特征 → 剔除无效特征 → 固化特征规范”的顺序展开，具体方法如下。')
    bullet(doc, '（1）代码走读与数据统计。通读原项目的 features.py 与 feature_extraction.py，整理 43 个'
                '内容特征的清单；对 26,585 条原始样本逐项统计非零比例、正负样本均值与相关性，确认每个'
                '特征是否真正起作用，而不是只看函数名。')
    bullet(doc, '（2）URL 信号分析。钓鱼页面在 URL 上有一些可观察的规律：子域层数多、子域字符随机、'
                '路径较深、使用可疑或受限顶级域、托管在免费建站平台等。按这些规律把特征分成长度与结构、'
                '字符统计、风险标记、子域四类，每一类给出对应的 URL 解析规则。')
    bullet(doc, '（3）对照实验。在小组统一的按域名分组测试集上比较“仅内容特征”与“内容 + URL 特征”；'
                '对疑似伪特征做剔除前后的对比；对新增的子域特征做增量对比；指标用 F1、PR-AUC、召回率'
                '与混淆矩阵，只看同一划分下的结果。')
    bullet(doc, '（4）特征规范化。用 feature_spec.py 统一 67 维特征的名称、顺序与版本；训练和在线预测'
                '都从同一份 ALL_FEATURE_NAMES 构造输入，模型元数据保存特征版本，加载时校验。')
    bullet(doc, '（5）历史数据兼容。原始 CSV 已经抽好的内容特征不能重算，因此用 repair_legacy_features '
                '对图片特征做一次性修复（幂等）；URL 特征不依赖 CSV 里已有的列，历史数据和新增数据都用'
                '同一函数重新计算。')

    h2(doc, '4.2 技术路线')
    para(doc, '特征工程在系统中的位置如图 1 所示。原项目只有“HTML → 43 个内容特征”一条链路；'
              '本次在它旁边加了一条“最终 URL → 24 个 URL 特征”的链路，最后由 feature_spec 合并成 67 维特征。')
    add_figure(doc, base.FIG_ROUTE, '图 1  系统技术路线示意图', width_in=6.3)
    para(doc, '具体流程如下：')
    bullet(doc, '（1）内容特征：抓取到的 HTML 经 BeautifulSoup 解析，由 features.py 中的函数统计 43 个'
                '特征，再由 feature_extraction.create_vector 按固定顺序拼成列表。')
    bullet(doc, '（2）URL 特征：以重定向后的最终 URL 为输入，经 urlsplit 解析出主机、路径和查询串，'
                '再由 url_features.url_features 计算 24 个特征。')
    bullet(doc, '（3）合并：feature_spec.ALL_FEATURE_NAMES 为内容 43 维加 URL 24 维，共 67 维。离线训练由 '
                'dataset.load_dataset 合并原始与增强 CSV、修复图片列、补算 URL 特征、按 URL 去重后调用 '
                'assert_schema 校验列名和顺序。')
    bullet(doc, '（4）在线推理由 predictor 先做安全采集，拿到最终 URL 后调用 feature_spec.build_feature_frame '
                '按同一顺序生成一行特征；模型文件中保存 feature_names 与特征版本（当前为 v7），与代码'
                '不一致时拒绝加载。')
    add_table(doc, '表 1  67 维特征体系构成',
              ['类别', '数量', '包含的特征'],
              [['内容特征', '43', '表单、输入框、按钮、iframe、图片、脚本、文本长度等 HTML 统计'],
               ['URL 长度与结构', '8', 'url_len、host_len、path_len、host_dots、host_labels、'
                                       'n_query_params、path_depth、tld_len'],
               ['URL 字符统计', '5', 'host_hyphens、host_digits、url_hyphens、digit_ratio、host_entropy'],
               ['风险标记', '7', 'tld_suspicious、tld_restricted、is_ip_host、has_punycode、has_at、'
                                'sensitive_words、hosting_platform'],
               ['子域特征', '4', 'sub_len、sub_entropy、sub_digit_ratio、sub_common'],
               ['合计', '67', '训练与推理共用 feature_spec.ALL_FEATURE_NAMES']],
              widths=[2.6, 1.4, 11.0])

    h2(doc, '4.3 数据与实验方案')
    para(doc, '特征实验使用的数据集为 2022 年原始数据（16,061 条合法、10,524 条钓鱼）与 2026 年补充的 '
              '1,218 条合法样本，合计 27,803 行、16,288 个可注册域名、67 维特征。内容特征直接从 CSV 读取'
              '（旧数据先执行 repair_legacy_features），URL 特征由 URL 列统一重算，训练集与测试集使用'
              '同一个计算函数。')
    para(doc, '数据划分采用小组统一的 GroupShuffleSplit（test_size=0.2，seed=42），按可注册域名划分：'
              '训练 22,146 行、13,030 个域名，测试 5,657 行、3,258 个域名，域名重叠为 0。评价指标为 F1、'
              'PR-AUC、ROC-AUC、精确率、召回率与混淆矩阵，阈值与概率校准只在训练集内部的 out-of-fold '
              '预测上选择。')
    para(doc, '特征实验按以下四组进行：')
    bullet(doc, '（1）特征组对比：仅 43 个内容特征与内容 + URL 特征，确认 URL 特征的贡献；')
    bullet(doc, '（2）伪特征对照：剔除 is_https、brand_in_host 前后比较指标，并在真实站点上检查误判概率；')
    bullet(doc, '（3）子域特征增量：比较加入 sub_len、sub_entropy、sub_digit_ratio、sub_common 前后 '
                '7 个模型的 F1；')
    bullet(doc, '（4）单项特征核查：统计图片特征、tld_restricted、hosting_platform 在两类样本中的分布，'
                '并在实时样本上检查覆盖情况。')


def section5(doc):
    h1(doc, '五、研究过程与结果分析')
    h2(doc, '5.1 研究过程')
    para(doc, '本部分按实际工作顺序说明：先核查原有 43 个内容特征，再设计并迭代 URL 特征，最后做规范化。')
    para(doc, '（1）梳理原有 43 个内容特征', indent=False, size=12, bold=True)
    para(doc, '43 个内容特征覆盖标题与文本（has_title、has_h1～has_h3、length_of_title、length_of_text）、'
              '表单与输入（has_form、has_input、has_submit、has_password、has_email_input、has_text_input、'
              'has_text_area、number_of_inputs、number_of_buttons、number_of_option）、页面元素'
              '（has_image、number_of_images、number_of_img、has_audio、has_video、has_link、number_of_script、'
              'number_of_a、number_of_div、number_of_span、number_of_table、number_of_TH、number_of_TR、'
              'number_of_href、number_of_list、number_of_paragraph、number_of_clickable_button、'
              'has_clickable_button、has_hidden_element）与其他结构信息。这些特征的定义和顺序按原项目保留。')
    para(doc, '逐项统计后，发现两类问题。第一是图片标签统计不对：旧代码的 has_image 和 number_of_images '
              '使用 soup.find_all("image")，而网页里用的是 <img>。在 26,585 条样本中，has_image 非零只有 '
              '245 条（0.92%），number_of_images 非零 415 条（1.56%）；同一批数据里 number_of_img（统计 '
              '<img>）非零 14,491 条（54.5%），合法样本中 88.2% 含 <img>，钓鱼样本只有 3.1%。修复方式是'
              '三者统一按 img + image 统计，并用同表的 number_of_img 回填历史数据，修复后 has_image 的'
              '非零比例为 54.5%，与 number_of_img 一致。')
    para(doc, '第二是采集方式带来的伪特征。is_https 在数据中只有 602 条样本，且全部是钓鱼——合法的 '
              'tranco 站点都以 http:// 存储，这会让模型把所有现代 https 网站判为可疑；实测 xauat.site 的'
              '钓鱼概率因此从 15% 被抬到 75%，剔除后 F1 基本不变（0.9981 → 0.9979）。brand_in_host 则是'
              '另一个方向：464 条主机名含品牌词的样本中钓鱼只占 23.7%，低于整体的 39.6%，因为合法样本'
              '恰好都是品牌站点。两个特征反映的是采集偏差而不是页面性质，v2 时被剔除。')

    para(doc, '（2）URL 与域名特征设计', indent=False, size=12, bold=True)
    para(doc, 'v2 先设计 18 个 URL 特征，分三类：长度与结构 8 个（url_len、host_len、path_len、host_dots、'
              'host_labels、n_query_params、path_depth、tld_len）、字符统计 5 个（host_hyphens、host_digits、'
              'url_hyphens、digit_ratio、host_entropy）、风险标记 5 个（tld_suspicious、is_ip_host、'
              'has_punycode、has_at、sensitive_words）。之后按阶段补了 6 个：v4 的 tld_restricted、v5 的 '
              'hosting_platform、v6 的 sub_len、sub_entropy、sub_digit_ratio、sub_common。24 个特征的'
              '含义见表 2。')
    add_table(doc, '表 2  24 个 URL / 域名特征',
              ['类别', '特征', '含义'],
              [['长度与结构', 'url_len', 'URL 总长度'],
               ['', 'host_len', '主机名长度'],
               ['', 'path_len', '路径长度'],
               ['', 'host_dots', '主机名中点的个数'],
               ['', 'host_labels', '主机名层级数（子域层数 + 2）'],
               ['', 'n_query_params', '查询参数个数'],
               ['', 'path_depth', '路径层级数'],
               ['', 'tld_len', '顶级域长度'],
               ['字符统计', 'host_hyphens', '主机名中连字符个数'],
               ['', 'host_digits', '主机名中数字个数'],
               ['', 'url_hyphens', '整个 URL 中连字符个数'],
               ['', 'digit_ratio', 'URL 中数字字符占比'],
               ['', 'host_entropy', '主机名字符熵'],
               ['风险标记', 'tld_suspicious', '顶级域是否属于可疑 TLD 列表'],
               ['', 'tld_restricted', '是否属于受限顶级域（gov/edu/mil 及其国别组合）'],
               ['', 'is_ip_host', '主机名是否为 IP 地址'],
               ['', 'has_punycode', '主机名是否含 xn--（punycode）'],
               ['', 'has_at', 'URL 中是否含 @'],
               ['', 'sensitive_words', 'URL 中出现的登录、验证类敏感词个数'],
               ['', 'hosting_platform', '是否托管在 30 个免费建站或静态托管平台'],
               ['子域', 'sub_len', '子域部分（去掉可注册域名）的长度'],
               ['', 'sub_entropy', '子域字符熵'],
               ['', 'sub_digit_ratio', '子域中数字占比'],
               ['', 'sub_common', '是否为 www、m、api、static 等常见子域']],
              widths=[1.8, 3.0, 10.2])

    para(doc, '这些特征在两类样本上的分布差异明显，表 3 列出几个代表。')
    add_table(doc, '表 3  关键 URL 特征在两类样本上的分布',
              ['指标', '合法样本', '钓鱼样本'],
              [['path_len 均值', '0.00', '11.00'],
               ['path_len = 0 的比例', '100%', '0.49%'],
               ['host_labels 均值', '2.07', '4.64'],
               ['url_len 均值', '18.83', '53.03'],
               ['sub_entropy 均值', '0.157', '3.078'],
               ['tld_suspicious 均值', '0.006', '0.935'],
               ['tld_restricted 占比', '4.4%（706 条）', '0%'],
               ['hosting_platform 样本数', '0 条', '180 条（1.71%）']],
              widths=[5.0, 5.0, 5.0])
    para(doc, '可疑顶级域的效果最直接：tld_suspicious 为 1 的 9,942 条样本中有 99.0% 是钓鱼，'
              'tld_suspicious 为 0 的样本中钓鱼只占 4.1%。path_len 在 100% 的合法样本中为 0，钓鱼样本'
              '只有 0.49% 为 0；host_labels 合法均值 2.07、钓鱼 4.64；url_len 合法均值 18.83、钓鱼 '
              '53.03；sub_entropy 合法 0.157、钓鱼 3.078。')
    para(doc, 'v4 的 tld_restricted 是受限顶级域标记，覆盖 .gov、.edu、.mil 以及 .gov.cn、.edu.cn、'
              '.gov.tw、.edu.tw、.gov.hk、.edu.hk 等组合。数据中合法样本 706 条属于受限顶级域，钓鱼样本 '
              '0 条。它作为特征而不是硬规则，是因为政府或学校站点被入侵后同样可能承载钓鱼页面。')
    para(doc, 'v5 的 hosting_platform 识别 30 个免费建站与静态托管平台（pages.dev、vercel.app、github.io、'
              'gitbook.io、web.app、firebaseapp.com、blogspot.com、netlify.app、glitch.me 等）。训练数据中'
              '合法样本 0 条、钓鱼样本 180 条（1.71%）；在 200 条实时钓鱼样本中有 157 条（78.5%）托管在'
              '这类平台，说明真实环境里这个信号比训练集更常见。')
    para(doc, 'v6 的 4 个子域特征用来刻画随机子域：sub_len（子域长度）、sub_entropy（子域字符熵）、'
              'sub_digit_ratio（数字占比）、sub_common（是否为 www、m、api 等常见子域）。例如 '
              '02fcw-9ws-qzkz-e3nea.pages.dev 的子域熵为 3.78，而 www.baidu.com 为 0。把 4 个特征加入后，'
              '7 个模型的 F1 变化见表 4。')
    add_table(doc, '表 4  加入 4 个子域特征前后各模型的 F1',
              ['模型', '加入前（v5）', '加入后（v6）', '变化'],
              [['NB', '0.9269', '0.9485', '+0.0216'],
               ['SVM', '0.9699', '0.9808', '+0.0109'],
               ['DT', '0.9848', '0.9318', '-0.0530'],
               ['RF', '0.9914', '0.9917', '+0.0003'],
               ['AB', '0.9881', '0.9877', '-0.0004'],
               ['NN', '0.9801', '0.9818', '+0.0017'],
               ['KN', '0.9774', '0.9791', '+0.0017']],
              widths=[2.6, 4.1, 4.1, 4.2])
    para(doc, 'SVM 从 0.9699 升到 0.9808，NB 从 0.9269 升到 0.9485，NN、KN 略有提升，RF 基本持平'
              '（0.9914 → 0.9917），DT 则从 0.9848 降到 0.9318。树模型对新增连续特征更敏感，深度树容易'
              '在训练集上拟合这些新切分点，指标反而下降；最终主模型仍是 RF，4 个子域特征保留，因为'
              '集成和仅 URL 兜底模型都在使用它们。')

    para(doc, '（3）特征规范化', indent=False, size=12, bold=True)
    para(doc, 'feature_spec.py 负责三件事。一是定义名称：CONTENT_FEATURE_NAMES 从原始 CSV 表头读取并'
              '断言为 43 个，URL_FEATURE_NAMES 来自 url_features，ALL_FEATURE_NAMES 为两者拼接的 67 个。'
              '二是校验顺序：assert_schema 在训练前检查列数和列名顺序，不一致直接报错。三是版本：'
              'config.FEATURE_VERSION 当前为 v7，模型元数据保存 feature_names 与 feature_version，'
              'predictor 加载模型时逐项比对，版本或顺序不一致就拒绝加载（tests/test_predictor.py 中有'
              '对应测试）。')
    para(doc, '固定顺序的原因是 sklearn 模型按列位置读取特征。列顺序错了不会报错，但模型会在错误的列上'
              '做判断。训练时 DataFrame 追加或重排列、推理时手工拼列表，都可能造成这种错位；固定名单加'
              '断言可以在两端同时发现。')
    para(doc, '历史数据通过 repair_legacy_features 修复，函数只依赖 number_of_img 与原有的图片列，'
              '重复执行结果不变。在线预测通过 build_feature_frame 统一生成一行 67 维数据，列名与训练时'
              '完全一致。')

    para(doc, '（4）最终 URL 与 URL 特征', indent=False, size=12, bold=True)
    para(doc, '在线预测时，URL 特征使用 safe_fetch 返回的最终 URL，不是用户输入的原始地址；训练数据中的 '
              'URL 本来就是抓取时的最终地址。这一点对 tld_suspicious、hosting_platform、host_labels 等'
              '特征影响很大：短链或跳转页面如果在跳转前计算，得到的顶级域和主机都与实际页面不符。')

    h2(doc, '5.2 结果与分析')
    para(doc, '特征体系的版本演进见表 5。v1 原版为 43 维；v2 加入 18 个 URL 特征并去掉两个伪特征，'
              '变为 61 维；v4、v5、v6 依次加入 tld_restricted、hosting_platform 和 4 个子域特征，'
              '最终为 67 维；v7 修复图片特征并固定特征规范与版本，维度不变。')
    add_table(doc, '表 5  特征维度与版本演进',
              ['版本', '特征改动', '维度'],
              [['v1 原版', '43 个内容特征', '43'],
               ['v2', '新增 18 个 URL 特征；去掉 is_https、brand_in_host', '61'],
               ['v4', '新增 tld_restricted', '62'],
               ['v5', '新增 hosting_platform', '63'],
               ['v6', '新增 4 个子域特征（sub_len、sub_entropy、sub_digit_ratio、sub_common）', '67'],
               ['v7', '修复 has_image、number_of_images；建立 feature_spec 与版本校验（维度不变）', '67']],
              widths=[1.8, 10.2, 3.0])
    doc.add_page_break()
    para(doc, '表 6 把几组关键实验放在一起。需要说明的是，前两行用的是按特征去重的等权协议（61 维），'
              '第三行是当前 67 维在域名分组独立测试集上的结果，两套协议的数字不能直接对比。')
    add_table(doc, '表 6  特征相关实验的结果',
              ['方案', 'F1', '说明'],
              [['仅内容特征（43 维）', '0.4637', '等权协议，随机森林'],
               ['内容 + URL 特征（61 维）', '0.9919', '等权协议，随机森林；URL 特征是主要提升来源'],
               ['当前 67 维（独立测试集）', '0.9935', '域名分组独立测试，随机森林；7 模型集成 0.9885'],
               ['剔除 is_https、brand_in_host', '0.9981 → 0.9979', '同分布 F1 基本不变；xauat.site 误判概率 75% → 15%']],
              widths=[5.0, 3.2, 6.8])
    para(doc, '特征重要性和模型使用情况可以直接验证这些特征是否在起作用。图 2 是随机森林在当前 67 维'
              '上的特征重要性前 18 项：URL 特征合计 0.758，内容特征合计 0.242。排在前五的是 sub_len'
              '（0.212）、tld_suspicious（0.095）、host_dots（0.093）、url_len（0.087）、host_labels'
              '（0.080），全部是 URL 特征；内容特征里最高的是 length_of_text（0.049）、number_of_meta'
              '（0.046）和 has_title（0.041）。修复后的 has_image、number_of_images 分别为 0.014 和 '
              '0.013，重新进入模型的特征贡献列表。')
    add_figure(doc, FIG_IMP, '图 2  随机森林特征重要性 Top 18（蓝色为 URL 特征，灰色为内容特征）',
               width_in=6.2)
    para(doc, '从结果看，URL 特征承担了主要判别工作：只加 18 个 URL 特征，等权协议下 F1 就从 0.4637 '
              '升到 0.9919；在域名分组的独立测试集上，随机森林 F1 为 0.9935，精确率 0.9953、召回率 '
              '0.9916、PR-AUC 0.9994。伪特征剔除后同分布 F1 基本不变，但真实站点上的误判明显减少：'
              'xauat.site 的钓鱼概率从 75% 降到 15%；财政部发票查验页这类受限顶级域的页面在只使用 URL '
              '特征时也被判为低风险（钓鱼概率约 23%）。')
    para(doc, '平台托管特征的覆盖情况需要单独看。训练数据中 hosting_platform 只有 180 条钓鱼、0 条合法，'
              '占比 1.71%，模型对它的使用有限；但在 200 条 2026 年实时钓鱼样本中，有 157 条（78.5%）'
              '托管在 pages.dev、vercel.app、github.io 等平台，这项特征在真实分布里非常常见。因此除了'
              '把它作为模型特征，另外在运行时加了一条规则（平台托管加密码框、跨域表单、品牌词不符等）。')


def section6(doc):
    h1(doc, '六、结论与展望')
    h2(doc, '6.1 主要结论')
    para(doc, '围绕特征工程的分工，得到以下结论：')
    bullet(doc, '（1）保留并核实了原项目的 43 个内容特征；修复了 has_image、number_of_images 统计 '
                '<image> 的问题（原非零比例只有 0.92% 和 1.56%，而含 <img> 的样本占 54.5%），修复后两个'
                '特征重新具备判别力；剔除了 is_https、brand_in_host 两个由采集分布造成的伪特征。')
    bullet(doc, '（2）新增 24 个 URL/域名特征，覆盖长度与结构、字符统计、风险标记、子域四类，形成 67 维'
                '特征体系。等权协议下随机森林 F1 由 0.4637 提升到 0.9919；在域名分组独立测试集上 F1 为 '
                '0.9935、PR-AUC 为 0.9994。随机森林的特征重要性中 URL 特征合计占 0.758。')
    bullet(doc, '（3）按版本积累特征：v2 加入 18 个 URL 特征（61 维），v4 加 tld_restricted（62 维），'
                'v5 加 hosting_platform（63 维），v6 加 4 个子域特征（67 维），v7 修复图片特征并建立'
                '特征规范与版本校验。')
    bullet(doc, '（4）用 feature_spec.py 固定了 67 维特征的名称、顺序与版本，训练与在线预测共用同一份'
                '定义；模型元数据记录 feature_names 与 feature_version，版本不一致时拒绝加载；'
                'URL 特征基于重定向后的最终 URL 计算。')

    h2(doc, '6.2 不足与展望')
    para(doc, '特征部分的不足：')
    bullet(doc, '（1）平台托管钓鱼在训练集中只占 1.71%（180 条），而在 200 条实时钓鱼样本中占 78.5%；'
                '模型对这一类样本的学习不足，目前主要依赖运行时规则补充。')
    bullet(doc, '（2）新的内容类特征（表单 action 是否跨域、页面与品牌页面的相似度、Logo 匹配等）需要'
                '原始 HTML，而历史数据集只有抽好的 43 列特征，无法回溯计算，本次没有纳入。')
    bullet(doc, '（3）URL 特征依赖 2022 年数据的分布，可疑顶级域等信号会随钓鱼手法变化；tld_restricted '
                '对“合法站点被入侵后挂马”的情况无效，只能作为参考特征。')
    bullet(doc, '（4）当前没有做系统的特征选择与重要性排序，部分在数据中占比很小的特征（is_ip_host、'
                'has_punycode 等）贡献有限，可以保留但值得做进一步的消融确认。')
    para(doc, '后续可以做的方向：补充平台托管、受限顶级域、域名年龄等特征的正负样本；增加证书、CT 日志、'
              'DNS 首次出现时间等外部情报特征；在能够重新抓取 HTML 的前提下补充表单提交目标、页面结构'
              '相似度等新内容特征；对现有 67 维做特征消融与排序，去掉贡献很小的列，减少冗余。')


def references(doc):
    h1(doc, '七、参考文献')
    refs = [
        '[1] APWG. Phishing Activity Trends Report[R]. Anti-Phishing Working Group, 2024.',
        '[2] Sahingoz O K, Buber E, Demir O, Diri B. Machine learning based phishing detection from URLs[J]. '
        'Expert Systems with Applications, 2019, 117: 345-357.',
        '[3] Jain A K, Gupta B B. Towards detection of phishing websites on client-side using machine learning '
        'based approach[J]. Telecommunication Systems, 2018, 68(4): 687-700.',
        '[4] Khonji M, Iraqi Y, Jones A. Phishing detection: a literature survey[J]. IEEE Communications '
        'Surveys & Tutorials, 2013, 15(4): 2091-2121.',
        '[5] Gupta B B, Arachchilage N A G, Psannis K E. Defending against phishing attacks: taxonomy of '
        'methods, current issues and future directions[J]. Telecommunication Systems, 2018, 67(2): 247-267.',
        '[6] Le H, Pham Q, Sahoo D, Hoi S C H. URLNet: Learning a URL representation with deep learning for '
        'malicious URL detection[EB/OL]. arXiv:1802.03162, 2018.',
        '[7] Abdelnabi S, Krombholz K, Fritz M. VisualPhishNet: Zero-day phishing website detection by visual '
        'similarity[C]//Proceedings of the 2020 ACM SIGSAC Conference on Computer and Communications Security. '
        '2020: 1681-1698.',
        '[8] Lundberg S M, Lee S I. A unified approach to interpreting model predictions[C]//Advances in '
        'Neural Information Processing Systems (NeurIPS). 2017: 4765-4774.',
        '[9] Lundberg S M, Erion G, Chen H, et al. From local explanations to global understanding with '
        'explainable AI for trees[J]. Nature Machine Intelligence, 2020, 2(1): 56-67.',
        '[10] Niculescu-Mizil A, Caruana R. Predicting good probabilities with supervised learning[C]//'
        'Proceedings of the 22nd International Conference on Machine Learning (ICML). 2005: 625-632.',
        '[11] Fawcett T. An introduction to ROC analysis[J]. Pattern Recognition Letters, 2006, 27(8): 861-874.',
        '[12] Saito T, Rehmsmeier M. The precision-recall plot is more informative than the ROC plot when '
        'evaluating binary classifiers on imbalanced datasets[J]. PLoS ONE, 2015, 10(3): e0118432.',
        '[13] Pochat V L, Van Goethem N, Tajalizadehkhoob S, Korczynski M, Jansen W. Tranco: A research-oriented '
        'top sites ranking hardened against manipulation[C]//Proceedings of the 2019 Network and Distributed '
        'System Security Symposium (NDSS). 2019.',
        '[14] Pedregosa F, Varoquaux G, Gramfort A, et al. Scikit-learn: Machine learning in Python[J]. '
        'Journal of Machine Learning Research, 2011, 12: 2825-2830.',
        '[15] Internet Engineering Task Force. Registration Data Access Protocol (RDAP) [S]. RFC 7480, '
        'RFC 9082, RFC 9083, 2015-2021.',
        '[16] emre-kocyigit. phishing-website-detection-content-based[CP/OL]. GitHub. '
        'https://github.com/emre-kocyigit/phishing-website-detection-content-based',
    ]
    for ref in refs:
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.line_spacing = 1.5
        pf.space_after = Pt(2)
        pf.left_indent = Pt(21)
        pf.first_line_indent = Pt(-21)
        r = p.add_run(ref)
        set_run(r, east=BODY, size=10.5)


def build(pages=None, out_path=OUT):
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.54)
    sec.bottom_margin = Cm(2.54)
    sec.left_margin = Cm(3.0)
    sec.right_margin = Cm(3.0)

    normal = doc.styles['Normal']
    from docx.oxml.ns import qn
    normal.font.name = base.ASCII
    normal.font.size = Pt(12)
    normal._element.rPr.rFonts.set(qn('w:eastAsia'), BODY)

    add_page_number_footer(sec)
    sec.different_first_page_header_footer = True

    build_cover(doc)
    base.build_toc(doc, pages)
    base.build_body_common(doc)
    section4(doc)
    section5(doc)
    section6(doc)
    references(doc)
    doc.save(out_path)
    return out_path


def main():
    import tempfile
    tmp = os.path.join(tempfile.gettempdir(), 'report_zhangshuai_pass1.docx')
    build(pages=None, out_path=tmp)
    pages = base.find_pages(None, tmp)
    print('目录页码:', pages)
    build(pages=pages, out_path=OUT)
    print('已生成:', OUT)


if __name__ == '__main__':
    main()
