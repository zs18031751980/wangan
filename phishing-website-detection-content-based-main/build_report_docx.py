"""生成课程作业报告（Word / docx），按给定目录结构编写。

用法：.venv/bin/python build_report_docx.py
输出：docs/课程作业报告_钓鱼网站检测.docx

两遍生成：
  1) 先用占位页码生成 → 转 PDF → 用 pdftotext 找每章所在页；
  2) 用真实页码重建目录，保证目录页码与正文一致。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, 'docs', '课程作业报告_钓鱼网站检测.docx')
FIG_ROUTE = os.path.join(BASE, 'docs', '图_技术路线.png')
FIG_CMP = os.path.join(BASE, 'docs', '图_v1_v8对比.png')

H1 = '黑体'
BODY = '宋体'
ASCII = 'Times New Roman'

TOC_ENTRIES = [
    ('一、选题背景与意义', 1),
    ('1.1 选题背景', 2),
    ('1.2 研究意义', 2),
    ('二、研究目标与内容', 1),
    ('2.1 研究目标', 2),
    ('2.2 研究内容', 2),
    ('三、国内外研究现状（文献综述）', 1),
    ('四、研究方法与技术路线', 1),
    ('4.1 研究方法', 2),
    ('4.2 技术路线', 2),
    ('4.3 数据与实验方案', 2),
    ('五、研究过程与结果分析', 1),
    ('5.1 研究过程', 2),
    ('5.2 结果与分析', 2),
    ('六、结论与展望', 1),
    ('6.1 主要结论', 2),
    ('6.2 不足与展望', 2),
    ('七、参考文献', 1),
]


# --------------------------------------------------------------------------- #
# 基础排版工具
# --------------------------------------------------------------------------- #
def set_run(run, *, east=BODY, size=12, bold=False, ascii_font=ASCII):
    run.font.name = ascii_font
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None:
        rFonts = OxmlElement('w:rFonts')
        rPr.append(rFonts)
    rFonts.set(qn('w:eastAsia'), east)
    rFonts.set(qn('w:ascii'), ascii_font)
    rFonts.set(qn('w:hAnsi'), ascii_font)


def para(doc, text, *, size=12, east=BODY, bold=False, indent=True,
         align=WD_ALIGN_PARAGRAPH.JUSTIFY, space_after=0, line=1.5):
    p = doc.add_paragraph()
    p.alignment = align
    pf = p.paragraph_format
    pf.line_spacing = line
    pf.space_after = Pt(space_after)
    pf.space_before = Pt(0)
    if indent:
        pf.first_line_indent = Pt(size * 2)
    if '**' in text:
        for i, seg in enumerate(text.split('**')):
            if not seg:
                continue
            r = p.add_run(seg)
            set_run(r, east=east, size=size, bold=(bold or i % 2 == 1))
    else:
        r = p.add_run(text)
        set_run(r, east=east, size=size, bold=bold)
    return p


def h1(doc, text):
    p = doc.add_paragraph(style='Heading 1')
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.line_spacing = 1.4
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    set_run(r, east=H1, size=16, bold=True)
    return p


def h2(doc, text):
    p = doc.add_paragraph(style='Heading 2')
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.4
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    set_run(r, east=H1, size=14, bold=True)
    return p


def bullet(doc, text, *, size=12):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.left_indent = Pt(size * 2)
    pf.first_line_indent = Pt(-size * 2)
    pf.line_spacing = 1.5
    pf.space_after = Pt(0)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    r = p.add_run(text)
    set_run(r, east=BODY, size=size)
    return p


def caption(doc, text, *, before=2, after=8, keep_next=False):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf = p.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = 1.2
    pf.keep_with_next = keep_next
    r = p.add_run(text)
    set_run(r, east=BODY, size=10.5, bold=True)
    return p


def add_figure(doc, path, cap, width_in=6.2):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.add_run().add_picture(path, width=Inches(width_in))
    caption(doc, cap, before=0, after=10)


def shade(cell, hex_color):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), hex_color)
    tcPr.append(shd)


def add_table(doc, cap, headers, rows, *, widths=None, size=10.0, align_center=True):
    caption(doc, cap, before=6, after=3, keep_next=True)
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = 'Table Grid'
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    tblPr = table._tbl.tblPr
    layout = OxmlElement('w:tblLayout')
    layout.set(qn('w:type'), 'fixed')
    tblPr.append(layout)

    for j, h in enumerate(headers):
        cell = table.rows[0].cells[j]
        cell.text = ''
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(h)
        set_run(r, east=BODY, size=size, bold=True)
        shade(cell, 'DCE6F2')

    for i, row in enumerate(rows, 1):
        for j, val in enumerate(row):
            cell = table.rows[i].cells[j]
            cell.text = ''
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if (align_center and j > 0) else WD_ALIGN_PARAGRAPH.LEFT
            r = p.add_run(str(val))
            set_run(r, east=BODY, size=size)

    if widths:
        for j, w in enumerate(widths):
            table.columns[j].width = Cm(w)
            for row in table.rows:
                row.cells[j].width = Cm(w)

    # 表格尽量不跨页：除最后一行外，单元格段落与下一段同页
    for row in table.rows[:-1]:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.keep_with_next = True

    # 表后留空
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return table


def add_page_number_footer(section):
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    set_run(run, size=10.5)
    fld1 = OxmlElement('w:fldChar'); fld1.set(qn('w:fldCharType'), 'begin')
    instr = OxmlElement('w:instrText'); instr.set(qn('xml:space'), 'preserve'); instr.text = ' PAGE '
    fld2 = OxmlElement('w:fldChar'); fld2.set(qn('w:fldCharType'), 'end')
    run._r.append(fld1); run._r.append(instr); run._r.append(fld2)


# --------------------------------------------------------------------------- #
# 封面与目录
# --------------------------------------------------------------------------- #
def build_cover(doc):
    for _ in range(3):
        doc.add_paragraph()

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run('课 程 作 业 报 告'); set_run(r, east=H1, size=26, bold=True)
    p.paragraph_format.space_after = Pt(30)

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run('基于机器学习的钓鱼网站检测系统'); set_run(r, east=H1, size=22, bold=True)
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run('基于开源项目的二次开发与实现'); set_run(r, east=H1, size=15, bold=False)
    for _ in range(4):
        doc.add_paragraph()

    for label in ('姓    名', '学    号', '专业班级', '指导教师', '提交日期'):
        p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(10)
        r = p.add_run(f'{label}：____________________')
        set_run(r, east=BODY, size=14)

    doc.add_page_break()


def build_toc(doc, pages):
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(16)
    r = p.add_run('目  录'); set_run(r, east=H1, size=18, bold=True)

    for text, level in TOC_ENTRIES:
        page = pages.get(text, '') if pages else ''
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.line_spacing = 1.5
        pf.space_after = Pt(0)
        pf.left_indent = Pt(0 if level == 1 else 24)
        # 制表位到右边界并带点线
        pPr = p._p.get_or_add_pPr()
        tabs = OxmlElement('w:tabs')
        tab = OxmlElement('w:tab')
        tab.set(qn('w:val'), 'right')
        tab.set(qn('w:pos'), '8300')
        tab.set(qn('w:leader'), 'dot')
        tabs.append(tab)
        pPr.append(tabs)

        size = 12 if level == 1 else 11
        r = p.add_run(text + '\t' + str(page))
        set_run(r, east=(H1 if level == 1 else BODY), size=size, bold=(level == 1))
    doc.add_page_break()


# --------------------------------------------------------------------------- #
# 正文
# --------------------------------------------------------------------------- #
def build_body(doc):
    # ============================ 一 ============================
    h1(doc, '一、选题背景与意义')
    h2(doc, '1.1 选题背景')
    para(doc, '钓鱼网站通过仿冒银行、电商、支付平台、政务和高校的登录页面，诱导用户输入账号密码、'
              '短信验证码或银行卡信息。APWG 的统计显示，这类攻击的数量和仿冒行业都在增加[1]。'
              '常见的仿冒主题有发票查验、医保社保、快递、校园统一认证等，页面通常只上线几天，'
              '模板批量复制，和正常页面差别很小，靠人工举报和静态黑名单很难及时覆盖。')
    para(doc, '常见的检测方法有四类：黑名单与信誉库（PhishTank、OpenPhish、浏览器安全浏览）准确，'
              '但收录有延迟；启发式规则用 URL 长度、特殊字符、IP 主机、WHOIS 和证书等信息，'
              '实现简单，也容易被绕过；机器学习用 URL 词法特征做分类[2,3]；还有基于网页内容、'
              'DOM 结构或截图相似度的方法[7]。')
    para(doc, '本次作业的代码基于 GitHub 开源项目 emre-kocyigit/phishing-website-detection-content-based'
              '（https://github.com/emre-kocyigit/phishing-website-detection-content-based.git）二次开发[16]。'
              '原项目用 BeautifulSoup 解析 HTML，提取 43 个统计特征，训练 7 个 scikit-learn 分类器，'
              '并用 Streamlit 做演示界面；数据集、特征提取和模型训练代码都来自原项目。本文保留这些基础，'
              '对评估、特征、样本、界面和服务端做了修改和补充。')
    para(doc, '相比原项目，本文新增或修改的内容有：')
    bullet(doc, '（1）运行环境与启动方式：补了虚拟环境、requirements-py313.txt 和 Streamlit 启动配置，'
                '解决原项目在新版 Python 上依赖装不上、用 python app.py 启动不了的问题。')
    bullet(doc, '（2）界面与交互：界面改为中文，7 个模型同屏对比，显示百分比可信度、风险等级、判定依据、'
                '安全建议和特征贡献，并增加处理进度提示。')
    bullet(doc, '（3）特征工程：新增 24 个 URL 特征（总特征 67 维）；修复 has_image 和 number_of_images '
                '统计 <image> 而不是 <img> 的错误；去掉 is_https、brand_in_host 两个采集伪特征；'
                '用 feature_spec 固定特征名称与顺序。')
    bullet(doc, '（4）数据：从 Tranco 与 gov.cn、edu.cn 域名抓取 1,218 条 2026 年合法样本（含 195 条'
                '政府/教育站点），去重方式改为按 URL。')
    bullet(doc, '（5）评估：按可注册域名分组划分独立测试集，阈值与概率校准只在训练集内部选择；指标增加 '
                'PR-AUC、ROC-AUC、平衡准确率与混淆矩阵；集成方式改为 F1 加权 logit 平均。')
    bullet(doc, '（6）模型与解释：新增仅 URL 特征的兜底模型、每个模型的 isotonic 概率校准、三档风险与'
                '冲突降级、SHAP 特征贡献、规则层（平台托管、跨域表单、品牌词不符、密码框）、TLS 证书'
                '年龄与 RDAP 域名情报。')
    bullet(doc, '（7）采集安全：新增 fetcher 模块，做 SSRF 防护、强制 TLS 校验、固定 IP 建连（保留 SNI '
                '与 Host）、重定向逐跳校验和超时/大小/类型限制；新增 Playwright 按需渲染和 Docker '
                '沙箱参数。')
    bullet(doc, '（8）服务与运维：新增 FastAPI 接口（/predict、/scan、/health、/feedback）、限流、缓存、'
                '有界队列、健康检查与轮转日志；新增反馈收集与人工审核、模型注册表与上线门禁、信号落库；'
                '测试从 0 增加到 81 项。')
    bullet(doc, '（9）训练与部署：训练改为离线执行并保存模型、阈值、校准器和版本元数据，在线只加载产物，'
                '启动时间从约 20 秒降到 2 秒以内。')
    para(doc, '我按原项目的说明把它跑了一遍，发现三个问题。第一，43 个内容特征的区分度不够：'
              '10,524 条钓鱼样本去重后只对应 323 种特征向量，正类占 2.1%。第二，原项目用随机划分'
              '和固定 0.5 阈值评估：随机森林 accuracy 有 98.2%，F1 只有 0.34，SVM 一个钓鱼样本'
              '也没判出来。第三，Tranco 提供的合法 URL 全是裸域名首页（路径长度为 0 的占 100%），'
              '而 99.5% 的钓鱼 URL 带路径，模型实际上学到了“带路径就是钓鱼”，正常网站的深层链接'
              '会被误判。代码里还有 verify=False、没有 SSRF 防护、阈值写死、每次启动重新训练等问题。')
    para(doc, '这次作业保留了原来的内容特征和多分类器路线，主要工作分四步：先修好评估口径和特征，'
              '再补真实合法样本，然后做概率校准、风险分档、解释和安全采集，最后补上服务接口与反馈流程。')

    h2(doc, '1.2 研究意义')
    para(doc, '这次作业花了不少时间在评估上：按域名分组划分、留独立测试集、阈值和校准只在训练集里选，'
              '再用另一时间的实时样本验证。这一套做法让我更清楚模型在真实数据上的位置，'
              '对以后做类似的小项目也有参考作用。')
    para(doc, '原项目只是一个实验脚本加演示页面。这次把它拆成离线训练和在线服务两部分，'
              '补上了采集安全和接口治理（限流、缓存、队列、日志），也加了误报和漏报的反馈入口，'
              '使它能作为一个小型服务运行，并留下继续训练所需的数据。')

    # ============================ 二 ============================
    h1(doc, '二、研究目标与内容')
    h2(doc, '2.1 研究目标')
    para(doc, '本文在 emre-kocyigit 的开源项目基础上二次开发，保留其“内容特征 + 多分类器”路线，'
              '把系统改成结果可信、真实场景可用、采集安全、结构清晰的样子。具体目标如下：')
    bullet(doc, '（1）修好特征和评估：按可注册域名分组划出与训练集零重叠的测试集，阈值和校准只在训练集里选；')
    bullet(doc, '（2）把同一测试集上的 F1 从 0.9557 提到 0.9885，漏报从 162 个降到 39 个；')
    bullet(doc, '（3）补上采集安全：SSRF 防护、强制 TLS 校验、固定 IP 建连、浏览器沙箱与渲染；')
    bullet(doc, '（4）补上服务能力：HTTP 接口、限流、缓存、队列、反馈审核和模型门禁；')
    bullet(doc, '（5）保证能复现：固定随机种子与版本元数据，编写自动化测试（最终 81 项）。')

    h2(doc, '2.2 研究内容')
    para(doc, '围绕上面的目标，主要做了五件事：')
    bullet(doc, '（1）数据与特征。原有 43 个内容特征，补充 24 个 URL 特征；修复图片特征统计 <image> '
                '而不是 <img> 的错误；去掉 is_https 和 brand_in_host 两个由采集方式造成的特征；'
                '补 1,218 条 2026 年抓取的合法样本。')
    bullet(doc, '（2）评估体系。按可注册域名分组，训练集 22,146 行、测试集 5,657 行，域名重叠为 0；'
                '指标用 Precision、Recall、F1、PR-AUC、ROC-AUC 和混淆矩阵；阈值和校准只看训练集'
                '内部的 out-of-fold 预测。')
    bullet(doc, '（3）模型与分档。7 个分类器加一个仅 URL 特征的兜底模型；F1 加权、logit 平均做集成；'
                'isotonic 校准；双阈值分位数确定“高 / 不确定 / 低”三档，页面视角与域名视角差异大时'
                '给“不确定”。')
    bullet(doc, '（4）安全采集。协议和地址校验、内网与保留地址拦截、端口和后缀限制、重定向逐跳校验、'
                '大小与类型限制、强制 verify=True；直连时先校验 IP 再连该 IP，TLS 用域名做 SNI，'
                'Host 头保持域名；另外提供 Docker 沙箱和按需 Playwright 渲染。')
    bullet(doc, '（5）服务与反馈。FastAPI 接口（同步检测、异步任务、健康检查、反馈）；令牌桶限流、'
                'TTL 缓存、有界队列、轮转日志；反馈人工审核后导出，模型经过注册表和门禁后上线。')

    # ============================ 三 ============================
    h1(doc, '三、国内外研究现状（文献综述）')
    para(doc, '（1）黑名单与规则方法。PhishTank、OpenPhish 等公共钓鱼库依靠举报和爬取维护 URL 列表，'
              '浏览器厂商的安全浏览服务在客户端做实时比对。这类方法精度高、部署简单，但对新上线的'
              '站点有收录延迟，对只存活几小时的钓鱼页面帮助有限[1]。规则方法用 URL 长度、特殊字符、'
              'IP 主机、WHOIS 注册时间、证书等条件，速度快，也容易被针对性地改写绕过。')
    para(doc, '（2）基于 URL 的机器学习方法。Sahingoz 等用词法特征比较了 7 种算法，随机森林准确率约 '
              '97%[2]；Jain 和 Gupta 做了结合 URL、网页内容和第三方服务的客户端检测[3]。Khonji 等和 '
              'Gupta 等分别综述了钓鱼检测方法与攻防分类[4,5]。近年也有工作用字符级卷积网络从 URL '
              '直接学习表示，例如 URLNet[6]。这类方法依赖 URL 中可见的可疑模式，对托管在正常平台上'
              '的钓鱼页面不敏感。')
    para(doc, '（3）基于内容与视觉的方法。内容特征统计表单、密码框、iframe、脚本、隐藏元素和文本长度，'
              '不依赖黑名单，但对 JavaScript 渲染的单页应用不友好。视觉方法比较页面截图与品牌页面的'
              '相似度，例如 VisualPhishNet 用三元组网络学习页面表示[7]，能发现仿冒页面，代价是需要'
              '渲染和图像处理。')
    para(doc, '（4）可解释性、概率校准与阈值。SHAP 用加性特征贡献解释单个预测[8]，Tree SHAP 使它'
              '能高效用于树模型[9]。Niculescu-Mizil 和 Caruana 指出很多模型的输出分数不等于概率，'
              '需要 Platt 或 isotonic 校准[10]。类别不平衡时，PR 曲线比 ROC 曲线更能反映性能[11,12]。'
              '实际业务通常需要多档判断和按代价选阈值，而不是固定 0.5 二分。')
    para(doc, '（5）数据集与评测。PhishTank 和 Tranco 是内容类研究常用的钓鱼与合法来源，Tranco 对'
              '排名操纵做了加固[13]。已有工作里常见的问题有：随机划分让同一站点或同一模板跨集合、'
              '只报告 accuracy、在测试集上选阈值、忽略合法样本的形态偏差，这些会让结果比实际情况'
              '偏乐观。')
    para(doc, '（6）本文的工作。针对上述问题，这次作业修正了评估划分，补充了真实合法样本，'
              '用不同时间的实时样本做验证，并把采集安全和服务化实现出来。')

    # ============================ 四 ============================
    h1(doc, '四、研究方法与技术路线')
    h2(doc, '4.1 研究方法')
    bullet(doc, '（1）文献调研：查阅黑名单、URL 特征、内容与视觉方法、可解释性、概率校准和评测方式'
                '等方面的资料。')
    bullet(doc, '（2）数据统计：统计特征向量塌缩（10,524 条 → 323 种）、正类比例（2.1%）、'
                '合法 URL 的路径分布（path_len=0 占 100%）、https 样本的标签分布（602 条全部是钓鱼）。')
    bullet(doc, '（3）对照实验：同测试集对比 v1 与 v8；只更换阈值；内容特征对内容+URL；数据增强前后；'
                '剔除伪特征。')
    bullet(doc, '（4）分组交叉验证：用 GroupShuffleSplit 按可注册域名划分，训练集内用 GroupKFold '
                '得到 out-of-fold 概率，测试集最后只用一次。')
    bullet(doc, '（5）校准与阈值：isotonic 回归校准；双阈值分位数确定边界（上界控制漏检、下界控制误报），'
                '在近期样本上标定，代价比取漏报:误报 = 10:1。')
    bullet(doc, '（6）安全测试：对 SSRF、DNS TOCTOU、资源耗尽逐项设计用例并写单元测试'
                '（SSRF 用例 25 项、固定 IP 用例 7 项）。')
    bullet(doc, '（7）跨时间验证：用 OpenPhish 实时样本与 2026 年抓取的合法站点做评估。')

    h2(doc, '4.2 技术路线')
    para(doc, '系统分为离线训练、在线检测、服务与反馈三部分，如图 1 所示。')
    add_figure(doc, FIG_ROUTE, '图 1  系统技术路线示意图', width_in=6.3)
    para(doc, '离线部分（training.py）读取 2022 年原始数据与 2026 年补充样本，修复图片特征，构造 67 维特征，'
              '按域名划分，训练 7 个模型与仅 URL 模型，在训练集内部完成阈值选择和概率校准，保存模型与'
              '版本元数据。在线部分（predictor.py）负责采集、按需渲染、构造特征、集成与校准、风险分档'
              '以及规则和证书检查。服务层提供 HTTP 接口和界面，带限流、缓存与队列。用户反馈经人工审核后'
              '回流，定期重训，通过门禁后才上线。')

    h2(doc, '4.3 数据与实验方案')
    para(doc, '（1）数据来源与规模。原始数据是 PhishTank 钓鱼清单与 Tranco 合法域名榜（2022 年采集），'
              '共 16,061 条合法、10,524 条钓鱼。2026 年又从 Tranco 头部域名和 gov.cn、edu.cn 域名出发，'
              '抓取首页与站内链接，补充合法样本 1,218 条。合并并按 URL 去重后共 27,803 行、'
              '16,288 个可注册域名，见表 1。')
    add_table(doc, '表 1  数据集构成',
              ['数据子集', '来源', '样本数', '说明'],
              [['原始合法样本', 'Tranco（2022）', '16,061', '多为裸域名首页'],
               ['原始钓鱼样本', 'PhishTank（2022）', '10,524', '模板重复度高'],
               ['补充合法样本', 'Tranco + gov/edu（2026 抓取）', '1,218', '含深层链接，gov/edu 195 条'],
               ['合计', '—', '27,803', '16,288 个域名；67 维特征']],
              widths=[3.0, 5.0, 2.0, 5.0])
    para(doc, '（2）特征与划分。特征为 43 个内容特征加 24 个 URL 特征，共 67 维。按可注册域名使用 '
              'GroupShuffleSplit（test_size=0.2，随机种子 42）划分：训练集 22,146 行、13,030 个域名，'
              '测试集 5,657 行、3,258 个域名，两边域名没有重叠。')
    para(doc, '（3）评价指标。使用准确率、精确率、召回率、F1、PR-AUC、ROC-AUC 以及混淆矩阵'
              '（TP/FP/FN/TN）。类别不平衡时主要看 F1 与 PR-AUC。')
    para(doc, '（4）阈值与校准。所有阈值和校准器只在训练集的 out-of-fold 概率上拟合；三档边界用'
              '双阈值分位数确定，并用近期 265 条真实样本完成标定（高置信阈值 0.41、低风险边界 0.17）；'
              '训练集内部策略退化时自动回退并记录。')
    para(doc, '（5）跨时间验证。钓鱼样本取自 OpenPhish 实时 feed 的独立抽样，合法样本取自 2026 年'
              '抓取的站点，判定路径与线上一致：有可用内容时用完整模型，否则用仅 URL 模型。')
    para(doc, '（6）实现环境。Python 3.13，scikit-learn 1.9.1、pandas 3.1.2、streamlit 1.67.0、'
              'FastAPI 0.166.0、Playwright 1.65.3、SHAP 0.54.1；实验固定随机种子 42，并保存模型与'
              '评估元数据。')

    # ============================ 五 ============================
    h1(doc, '五、研究过程与结果分析')
    h2(doc, '5.1 研究过程')
    para(doc, '本次作业基于上游原项目二次开发。为便于叙述，下文把上游原版记为 v1，后续迭代记为 v2~v8。'
              '整个过程按“先诊断、再修正、后扩展”的顺序推进，分六个阶段：')
    bullet(doc, '阶段 0：环境与可运行性。修复 python 命令缺失、依赖版本与 Python 3.13 不兼容、'
                'Streamlit 应用启动方式等问题，补齐虚拟环境和依赖清单。')
    bullet(doc, '阶段 1：问题诊断。统计发现 10,524 条钓鱼页去重后只剩 323 种内容向量（2.1%）；'
                '随机划分下随机森林 accuracy 为 0.982 而 F1 仅 0.3409，SVM 召回为 0；'
                'Tranco 合法 URL 全是裸域名首页；https 样本只有 602 条且全部为钓鱼。')
    bullet(doc, '阶段 2：评估与特征修复。改用按域名分组的独立测试集，阈值与校准只在训练集选择；'
                '补充 24 个 URL 特征；修复 <image>/<img> 口径并迁移历史数据；去除 is_https 与 '
                'brand_in_host；建立 67 维特征规范与版本校验。')
    bullet(doc, '阶段 3：数据增强。两轮抓取真实合法站点（国际 1,015 条、gov/edu 203 条，共 1,218 条），'
                '深层合法链接误报率从 96.96% 降到 0.87%，税务查验页的钓鱼概率从 100% 降到 23%。')
    bullet(doc, '阶段 4：模型与策略。为 7 个模型分别做 isotonic 校准（高斯朴素贝叶斯的 F1 由 0.9357 '
                '提升到 0.9759）；加入仅 URL 特征兜底模型；用双阈值分位数给出三档边界；页面视角与'
                '域名视角冲突时判为“不确定”。')
    bullet(doc, '阶段 5：安全与服务化。实现 SSRF 防护、强制 TLS 校验、固定 IP 建连（保留 SNI 与 Host）、'
                'Docker 沙箱参数化、按需 Playwright 渲染、FastAPI 接口、限流缓存队列、反馈与模型注册表；'
                '测试累计 81 项。')

    para(doc, '为了把调整过程讲清楚，下面按版本把 v1 到 v8 的重点改动列出来（表 4），再分几个方面说明。')
    add_table(doc, '表 4  v1→v8 版本演进与主要调整',
              ['版本', '主要调整', '对应结果'],
              [['v1', '43 个内容特征；7 个分类器；随机 5 折、阈值 0.5；Streamlit 演示；verify=False、启动即训练',
                '随机划分下 F1 0.3409、accuracy 0.982；去重后正类仅 2.1%'],
               ['v2', '新增 18 个 URL 特征（剔除 is_https、brand_in_host）；按内容指纹分组评估；阈值改为训练集 OOF 扫描；F1 加权 logit 集成；界面中文化、多模型对比与百分比',
                '等权协议 F1 0.4637 → 0.9919；特征 43 → 61 维'],
               ['v3', '第一轮数据增强：Tranco 前 800 个域名抓首页与内链，得 1,015 条合法样本；采集侧加浏览器请求头、JS 页面识别与仅 URL 兜底',
                '深层合法链接误报率 96.96% → 1.65%'],
               ['v4', '第二轮增强：gov.cn/edu.cn 300 个域名得 203 条，合计 1,218 条；新增 tld_restricted 特征；去重改为按 URL',
                '误报率 1.65% → 0.87%；税务页 44.5% → 23.0%；特征 62 维'],
               ['v5', '新增 hosting_platform 特征（30 个免费托管平台）；运行时规则层（平台托管/跨域表单/品牌词/密码框）；OpenPhish 实时样本的时间维度验证',
                '特征 63 维；实时检出 91%–93%；规则层单独召回约 10%'],
               ['v6', '新增 4 个子域特征（sub_len、sub_entropy、sub_digit_ratio、sub_common）；新增 TLS 证书年龄外部信号',
                '特征 67 维；证书中位数 2 天 vs 合法 58 天；“<3 天”召回 53%、误报 1.4%'],
               ['v7', 'SSRF 防护与强制 TLS（fetcher）；按域名分组的独立测试集；图片特征修复与 67 维特征规范；Playwright 按需渲染；isotonic 校准；SHAP 解释；训练与预测分离、产物版本化；38 项测试',
                '独立测试 RF F1 0.9935；NB 校准 0.9357 → 0.9759；域名重叠 0'],
               ['v8', '固定 IP 建连（SNI/Host）；Docker 沙箱；FastAPI + 限流/缓存/队列/健康检查；数据驱动风险阈值（高 0.41、低 0.17）；RDAP 域名情报；信号落库；反馈审核与模型注册门禁；81 项测试',
                '独立样本检出 92.66%（@0.5）/ 94.50%（策略档），误报 0% / 3.57%']],
              widths=[1.2, 8.8, 5.0])
    para(doc, '（1）评估口径。v1 用随机划分与固定 0.5 阈值，正类只有 2.1%，随机森林 accuracy 0.982 而 '
              'F1 仅 0.3409，SVM 召回为 0。v2 改为按内容指纹分组的 GroupKFold，并用训练集 out-of-fold '
              '概率在 0.02~0.98 上扫描阈值、按 F1 选阈值，每个模型的判定门限不再固定为 0.5。v7 把分组'
              '粒度细化为可注册域名，并切出独立测试集，所有阈值和校准器只在训练集内部选择，测试集只在'
              '最后评估一次。v8 再用 265 条近期真实样本对风险档位做外部标定（高置信 0.41、低风险 0.17），'
              '训练集内阈值退化时自动回退。不同口径下的数字不能直接串起来比较：v1 原始协议下随机森林 F1 '
              '为 0.3409；按特征去重的等权协议下为 0.4637；加入 URL 特征后为 0.9919；在 v7 的域名分组'
              '独立测试集上为 0.9935。')
    para(doc, '（2）特征体系。特征从 43 维扩展到 67 维，分四次完成。v2 加入 18 个 URL 特征（长度、'
              '路径深度、主机点数、连字符与数字占比、可疑顶级域、punycode、敏感词等），同时剔除 '
              'is_https 与 brand_in_host 两个由采集方式造成的伪特征：数据中 https 样本只有 602 条且'
              '全部为钓鱼，剔除后 F1 基本不变（0.9981 → 0.9979），但 xauat.site 的误判概率由 75% 降到 '
              '15%。v4 加入 tld_restricted（gov/edu/mil 等需资质注册的顶级域，合法样本 706 条、钓鱼 0 条）。'
              'v5 加入 hosting_platform（30 个免费托管平台）。v6 加入 sub_len、sub_entropy、'
              'sub_digit_ratio、sub_common 四个子域特征。v7 修复 has_image 与 number_of_images 统计 '
              '<image> 而不是 <img> 的问题（原数据中这两个特征只有 0.016% 非零，修复后与 number_of_img '
              '一致），并用 feature_spec 固定 67 维的名称、顺序和版本。')
    para(doc, '（3）数据与样本。v1 只有 2022 年的 26,585 行，合法 URL 全是裸域名首页，带路径的正常'
              '链接会被判成钓鱼。v3 从 Tranco 前 800 个域名抓取首页与站内链接，补充 1,015 条合法样本；'
              'v4 又从 gov.cn、edu.cn 中取 300 个域名补了 203 条，合计 1,218 条，数据变为 27,803 行、'
              '16,288 个可注册域名。增强样本只进训练集，评估仍按域名分组。效果是深层合法链接误报率由 '
              '96.96% 降到 0.87%，同分布 F1 由 0.9983 降到 0.9928。从 v4 起去重方式由“按特征”改为'
              '“按 URL”，避免把 10,524 条钓鱼样本压到 2,912 条。')
    para(doc, '（4）模型与阈值。v1 固定 7 个分类器与 0.5 阈值；v2 引入每模型 OOF 阈值和 F1 加权 '
              'logit 集成；v3 起在内容不可用时使用仅 URL 特征的兜底模型，避免全零的内容特征被当成'
              '钓鱼信号；v7 为每个模型拟合 isotonic 校准器（高斯朴素贝叶斯 F1 由 0.9357 提升到 '
              '0.9759），综合概率改为校准后的输出，并在页面视角与域名视角差异超过 0.4 时判为“不确定”；'
              'v8 用双阈值分位数法替代写死的 0.25/0.65，阈值由 265 条近期样本标定。')
    para(doc, '（5）安全与工程。v1 使用 verify=False、没有 SSRF 防护，每次启动重新训练，也没有测试。'
              'v3 给采集加上浏览器请求头和 JS 页面识别，解决 403 和单页应用内容为空的问题。v7 把采集'
              '独立为 fetcher，加入协议、地址、端口、后缀校验、逐跳重定向校验、2 MB 与超时限制、强制 '
              'TLS 校验，同时补上 Playwright 按需渲染、特征规范、训练预测分离与产物版本化，测试 38 项。'
              'v8 把解析出的 IP 固定下来建连（TLS 用域名做 SNI、Host 头保持域名，每次重定向重新解析），'
              '加入 Docker 沙箱参数、FastAPI 接口、令牌桶限流、TTL 缓存、有界队列、健康检查与轮转日志、'
              'RDAP 域名情报、信号落库、反馈审核与模型注册门禁，测试扩展到 81 项。')
    para(doc, '（6）界面与输出。v1 是英文的 Streamlit 页面，只显示单一模型的二分类结果；v2 完成'
              '中文化并加入 7 模型对比表、百分比可信度、处理进度与风险等级；v7 改为显示风险三档、'
              '判定依据、规则原因、安全建议与 SHAP 特征贡献；v8 增加证书年龄等外部信号展示，并把'
              '检测能力封装为带缓存和异步任务的 HTTP 接口。')

    h2(doc, '5.2 结果与分析')
    para(doc, '5.2.1 独立测试集上的模型表现', indent=False, size=12, bold=True)
    para(doc, '在 5,657 行、3,258 个域名的测试集上（表 2），随机森林的 F1 最高（0.9935），PR-AUC 为 '
              '0.9994，ROC-AUC 为 0.9995；7 模型集成的 F1 为 0.9885；仅使用 URL 特征的集成 F1 为 '
              '0.9881。高斯朴素贝叶斯的原始概率过度自信，F1 只有 0.9357，做 isotonic 校准后提升到 '
              '0.9759，提高约 0.04。')
    add_table(doc, '表 2  独立测试集上各模型的表现（域名分组，训练/测试域名零重叠）',
              ['模型', '精确率', '召回率', 'F1', 'PR-AUC', 'ROC-AUC'],
              [['NB', '0.8929', '0.9828', '0.9357', '0.9732', '0.9877'],
               ['SVM', '0.9933', '0.9651', '0.9790', '0.9920', '0.9955'],
               ['DT', '0.9828', '0.9860', '0.9844', '0.9744', '0.9877'],
               ['RF', '0.9953', '0.9916', '0.9935', '0.9994', '0.9995'],
               ['AB', '0.9906', '0.9860', '0.9883', '0.9991', '0.9994'],
               ['NN', '0.9957', '0.9678', '0.9816', '0.9963', '0.9960'],
               ['KN', '0.9941', '0.9483', '0.9707', '0.9804', '0.9846'],
               ['集成（7 模型）', '0.9953', '0.9818', '0.9885', '0.9989', '0.9992'],
               ['仅 URL 集成（兜底）', '0.9925', '0.9837', '0.9881', '0.9983', '0.9986']],
              widths=[3.9, 2.2, 2.2, 2.2, 2.2, 2.2])

    para(doc, '5.2.2 与原始版本（v1）的同测试集对比', indent=False, size=12, bold=True)
    para(doc, '把 v1 的 43 个原始内容特征（保留未修复的图片特征）和 v8 的完整流程放在同一划分、'
              '同一测试集上比较，结果见表 3 与图 2。v1 的 F1 为 0.9557，漏报 162 个；v8 的 F1 为 '
              '0.9885，漏报 39 个，误报由 22 个降到 10 个。只更换阈值时，v1 的 F1 仅从 0.9557 变为 '
              '0.9568，提升主要来自特征和模型。')
    add_table(doc, '表 3  v1 与 v8 在同一测试集上的对比',
              ['版本', '准确率', '精确率', '召回率', 'F1', 'PR-AUC', 'FP', 'FN'],
              [['v1 原版', '0.9675', '0.9890', '0.9245', '0.9557', '0.9850', '22', '162'],
               ['v1 + 最优阈值', '0.9682', '0.9857', '0.9296', '0.9568', '0.9850', '29', '151'],
               ['v8（校准 0.5）', '0.9913', '0.9953', '0.9818', '0.9885', '0.9983', '10', '39'],
               ['v8（策略 0.41）', '0.9912', '0.9865', '0.9902', '0.9884', '0.9983', '29', '21'],
               ['v8（低风险 0.17）', '0.9784', '0.9518', '0.9935', '0.9722', '0.9983', '108', '14']],
              widths=[4.0, 1.8, 1.8, 1.8, 1.5, 1.9, 1.1, 1.1])
    add_figure(doc, FIG_CMP, '图 2  v1 与 v8 在同一测试集上的对比', width_in=6.2)
    para(doc, '表 3 的后两行是不同档位的取舍：阈值降到 0.41 时漏报 21 个、误报 29 个；降到 0.17 时'
              '漏报 14 个、误报 108 个。系统默认以 0.5 附近作为主判定，0.41 和 0.65 两个边界分别用于'
              '“高置信告警”和“不确定”提示。')

    para(doc, '5.2.3 消融实验与数据增强', indent=False, size=12, bold=True)
    para(doc, '为看清提升来自哪里，做了几组对照（表 5）。只用 43 个内容特征、按特征去重的等权协议下，'
              '随机森林 F1 为 0.4637；加入 24 个 URL 特征后提升到 0.9919。去掉 is_https 与 '
              'brand_in_host 两个伪特征后，整体 F1 几乎不变（0.9981 → 0.9979），但之前被误判的 '
              'xauat.site 钓鱼概率由 75% 降到 15%。')
    add_table(doc, '表 5  消融与数据增强效果',
              ['实验', '改动前', '改动后', '说明'],
              [['内容特征 vs 内容+URL（等权协议）', 'F1 0.4637', 'F1 0.9919', '随机森林，按特征去重'],
               ['剔除 is_https / brand_in_host', 'F1 0.9981', 'F1 0.9979', 'xauat 误判概率 75% → 15%'],
               ['深层合法链接误报率', '96.96%', '0.87%', '补充 1,218 条真实合法样本'],
               ['原数据 F1（同划分）', '0.9983', '0.9928', '增强后的同分布指标'],
               ['税务查验页钓鱼概率', '0.990', '0.725（完整模型）/ 23%（仅 URL）', '完整模型在 App 中改用仅 URL 兜底']],
              widths=[4.6, 2.8, 4.2, 3.4])
    para(doc, '数据增强分两轮：第一轮从 Tranco 前 800 个域名抓取首页与 1~3 个站内链接，得到 1,015 条'
              '合法样本；第二轮从 tranco 的 gov.cn、edu.cn 域名中取 300 个，得到 203 条（含 130 条'
              '深层链接）。增强样本按 URL 哈希 8:2 划分，80% 参与训练，在留出的 182 条深层链接上'
              '比较误报率：未增强为 96.96%，增强后为 0.87%。同分布 F1 从 0.9983 降到 0.9928。')

    para(doc, '5.2.4 跨时间验证', indent=False, size=12, bold=True)
    para(doc, '同分布测试集反映的是同一时期的性能。为了看模型在新样本上的表现，用另一批 OpenPhish '
              '实时样本（109 条可访问的钓鱼 URL）和 2026 年抓取的 56 条合法站点做评估，结果见表 6。'
              '检出率 92.66%（阈值 0.5）、94.50%（高置信 0.41），误报率 0%（0.5）和 3.57%（0.41），'
              '判为“不确定”的比例为 5.50%，平均单次耗时 3.43 秒。')
    add_table(doc, '表 6  实时样本（2026）上的验证结果',
              ['指标', '数值', '说明'],
              [['钓鱼样本数', '109', 'OpenPhish 实时 feed 抽样，均可访问'],
               ['合法样本数', '56', '2026 年抓取的真实站点'],
               ['检出率（阈值 0.5）', '92.66%', '校准概率 ≥ 0.5'],
               ['检出率（策略高置信档）', '94.50%', '阈值 0.41，目标漏检 ≤ 5%'],
               ['判为“不确定”比例', '5.50%', '未强行二分类'],
               ['误报率（阈值 0.5）', '0.00%', '56 条合法站点'],
               ['误报率（高置信档）', '3.57%', '接受约 3.6% 误报以换取更高召回'],
               ['平均单次耗时', '3.43 s', '含采集、证书握手与模型推理']],
              widths=[4.8, 2.4, 7.8])
    para(doc, '实时样本的检出率比同分布低 5 个百分点左右，和样本分布变化有关。')

    para(doc, '5.2.5 安全性与工程质量测试', indent=False, size=12, bold=True)
    para(doc, '项目共编写 81 项 pytest 测试（表 7）。安全用例覆盖协议限制、内网与保留地址、危险端口、'
              '内网后缀、URL 凭据、重定向逐跳校验、响应大小与类型限制和 TLS 校验（verify=True）；'
              '固定 IP 建连用单元测试检查“连接到校验过的 IP、TLS 使用域名做 SNI”等行为；服务层测试'
              '覆盖限流、缓存命中、队列上限与异步任务。接口实测中，向 /predict 提交内网地址返回 400 '
              '并说明原因，重复请求返回 X-Cache: HIT，超过限流阈值返回 429 与 Retry-After。')
    add_table(doc, '表 7  自动化测试分布',
              ['测试文件', '用例数', '覆盖内容'],
              [['test_fetcher.py', '25', 'SSRF（协议/地址/端口/后缀/凭据）、重定向、大小、类型、verify=True'],
               ['test_pinned_fetch.py', '7', '固定 IP 建连、SNI、Host、逐跳校验、截断、代理分支'],
               ['test_service.py', '10', '令牌桶限流、TTL 缓存、有界队列、缓存命中、异步'],
               ['test_api.py', '8', '健康检查、400/422/429、缓存头、异步任务、反馈'],
               ['test_sandbox_feedback.py', '5', 'Docker 参数、无 shell、降级、反馈流程'],
               ['test_registry.py', '5', '模型注册、门禁拒绝/晋升、旧版归档'],
               ['test_policy_intel.py', '8', '阈值标定、RDAP 多源、信号落库、解释器'],
               ['test_features.py / test_rules.py / test_predictor.py', '13', '特征口径、规则、推理输出与版本校验'],
               ['合计', '81', '全部通过']],
              widths=[6.0, 1.6, 7.4])
    para(doc, '真实站点上的结果：百度首页判为低风险（钓鱼概率约 0.1%，走完整特征）；国家税务总局发票'
              '查验页是 JavaScript 单页应用，走仅 URL 特征兜底，判为低风险（约 23%）；返回 403 的站点'
              '会给出具体原因；内网地址在采集入口被拦截。')

    para(doc, '5.2.6 误差分析', indent=False, size=12, bold=True)
    para(doc, '实时样本中的漏检主要有两类：一类托管在 github.io、vercel.app、gitbook.io、pages.dev '
              '等平台，URL 结构正常，可疑顶级域、IP 主机这些特征都不触发；另一类是中性短域名且页面'
              '内容很少的站点。针对平台托管，增加了 hosting_platform 特征和运行时规则（平台托管 + '
              '密码框、跨域表单、品牌词不符等），但规则单独召回约 10%、误报约 4%，因此只作为人工复核'
              '提示。另一个观察是证书年龄：实时钓鱼证书中位数为 2 天，合法站点为 58 天；将“证书 < 3 天”'
              '作为提示时召回约 53%、误报约 1.4%，只能作为运行时参考，因为 2022 年的数据没有历史'
              '证书信息，无法进入训练集。')

    # ============================ 六 ============================
    h1(doc, '六、结论与展望')
    h2(doc, '6.1 主要结论')
    para(doc, '这次作业在保留原有内容特征路线的基础上，完成了评估、特征、模型、安全与服务的改造，'
              '主要结论如下：')
    bullet(doc, '（1）原系统的三类问题都做了量化：10,524 条钓鱼页只有 323 种特征向量（2.1%）；'
                '随机划分下 F1 仅 0.3409 而 accuracy 为 0.982；合法样本中路径长度为 0 的占 100%。')
    bullet(doc, '（2）评估改为按可注册域名分组，训练与测试的域名没有重叠，阈值和校准只在训练集内部'
                '选择；随机森林独立测试 F1 为 0.9935，7 模型集成为 0.9885。')
    bullet(doc, '（3）特征和数据方面：67 维特征使等权协议下 F1 由 0.4637 提升到 0.9919；补充 1,218 条'
                '真实合法样本后，深层链接误报率由 96.96% 降到 0.87%。')
    bullet(doc, '（4）与 v1 在同一测试集上对比：F1 由 0.9557 提升到 0.9885，召回率由 92.45% 提升到 '
                '98.18%，漏报由 162 降为 39（减少约 76%），误报由 22 降为 10；实时样本检出率 93%~95%，'
                '误报 0%~3.57%。')
    bullet(doc, '（5）工程方面：实现了 SSRF 防护、强制 TLS 校验、固定 IP 建连、Docker 沙箱、API 限流'
                '缓存队列、反馈审核与模型门禁；81 项测试全部通过。')

    h2(doc, '6.2 不足与展望')
    para(doc, '目前还有这些不足：')
    bullet(doc, '（1）本机没有 Docker 守护进程，沙箱只做了参数和降级逻辑的单元测试，没有在容器里运行过；')
    bullet(doc, '（2）接口还没有认证，也没有做压力测试；')
    bullet(doc, '（3）用于标定阈值的近期样本只有 265 条，需要按月更新；')
    bullet(doc, '（4）平台托管钓鱼仍是主要盲区，RDAP 在当前网络下可用性差，外部情报接入有限；')
    bullet(doc, '（5）训练数据以 2022 年为主，没有持续的时间切片训练和漂移监控。')
    para(doc, '后续可以做：域名白/黑名单级联降低误报；把证书年龄、CT 日志、DNS 首次出现时间等纳入'
              '元模型；在 Docker 环境验证渲染容器，补充接口认证、压测和审计日志；每周跑一次实时评估'
              '并记录指标变化，结合反馈样本自动触发重训和门禁。')

    # ============================ 七 ============================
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


# --------------------------------------------------------------------------- #
# 组装与两遍生成
# --------------------------------------------------------------------------- #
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
    normal.font.name = ASCII
    normal.font.size = Pt(12)
    normal._element.rPr.rFonts.set(qn('w:eastAsia'), BODY)

    add_page_number_footer(sec)
    sec.different_first_page_header_footer = True

    build_cover(doc)
    build_toc(doc, pages)
    build_body(doc)

    doc.save(out_path)
    return out_path


def find_pages(pdf_path, docx_path):
    """用 LibreOffice 转 PDF，并用 pdftotext 定位每个标题所在页码。"""
    outdir = tempfile.mkdtemp()
    subprocess.run(['soffice', '--headless', '--convert-to', 'pdf', '--outdir', outdir, docx_path],
                   check=True, capture_output=True, timeout=300)
    pdf = os.path.join(outdir, os.path.splitext(os.path.basename(docx_path))[0] + '.pdf')
    txt = subprocess.run(['pdftotext', '-layout', pdf, '-'], capture_output=True, text=True).stdout
    pages = txt.split('\f')
    norm_pages = [re.sub(r'\s+', '', p) for p in pages]

    result = {}
    for heading, _level in TOC_ENTRIES:
        key = re.sub(r'\s+', '', heading)
        for idx, page_text in enumerate(norm_pages):
            if idx < 2:          # 跳过封面与目录页
                continue
            if key in page_text:
                result[heading] = idx + 1
                break
    return result


def main():
    tmp = os.path.join(tempfile.gettempdir(), 'report_pass1.docx')
    build(pages=None, out_path=tmp)
    pages = find_pages(None, tmp)
    print('目录页码:', pages)
    build(pages=pages, out_path=OUT)
    print('已生成:', OUT)


if __name__ == '__main__':
    main()
