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
    r = p.add_run('——从内容特征到安全服务化的优化与实现'); set_run(r, east=H1, size=15, bold=False)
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
    para(doc, '钓鱼网站是当前最普遍、增长最快的网络诈骗形式之一。攻击者仿冒银行、电商、支付平台、'
              '政务与高校服务页面，通过短信、邮件、即时通讯等渠道诱导用户输入账号口令、短信验证码、'
              '银行卡信息，进而实施资金盗取或身份冒用。APWG 的年度趋势报告显示，钓鱼攻击的数量与'
              '仿冒行业覆盖面持续扩大[1]。在中文互联网环境中，涉发票、医保、社保、快递、校园认证等'
              '主题的仿冒页面同样高发，具有页面生命周期短、模板复制快、与正常业务页面高度相似等特点，'
              '仅靠人工举报与静态黑名单难以及时覆盖。')
    para(doc, '现有的钓鱼检测思路大致可分为四类：一是黑名单与信誉库（PhishTank、OpenPhish、'
              '浏览器安全浏览服务等），准确但存在收录滞后；二是启发式规则（URL 长度、特殊字符、'
              'IP 主机、WHOIS 年龄、证书信息等），速度快但容易被规避；三是基于机器学习的 URL 词法'
              '特征分类[2,3]；四是基于网页内容、DOM 结构或视觉相似度的方法[7]。本课题的起点是一个'
              '开源的内容特征检测项目：它使用 BeautifulSoup 解析 HTML，提取 43 个内容统计特征，'
              '训练 7 个 scikit-learn 分类器，并用 Streamlit 提供演示界面。')
    para(doc, '在复现与分析该项目时，我们发现了三类影响结论可信度的根本问题。第一是特征粒度粗：'
              '10,524 条钓鱼样本在 43 个内容特征上去重后只对应 323 种不同的特征向量，正类仅占 2.1%，'
              '模型能够使用的信息量严重不足。第二是评估口径失真：原项目采用随机划分与固定 0.5 阈值，'
              '同一模板的副本会同时出现在训练集与测试集，随机森林 accuracy 达到 98.2% 而 F1 只有 0.34，'
              'SVM 的召回为 0，数字“好看”但并不可信。第三是合法样本的形态偏差：Tranco 提供的合法 URL '
              '全部是裸域名首页（路径长度为 0 的比例为 100%），而钓鱼 URL 有 99.5% 带路径，模型因此'
              '把“带路径”当成了钓鱼信号，真实网站的深层链接会被误判。此外，原代码还存在关闭 TLS 证书'
              '校验（verify=False）、缺乏 SSRF 防护、判定阈值无依据、每次启动重新训练等工程问题。')
    para(doc, '因此，本课题不是重新设计一个模型，而是围绕“它在真实场景中是否可靠、是否安全、是否可维护”'
              '对系统进行系统性的诊断、修正与工程化：先修正评估口径与特征缺陷，再补充真实合法样本，'
              '然后完成概率校准、风险分档、可解释性与安全采集，最后给出服务化接口与持续学习机制。')

    h2(doc, '1.2 研究意义')
    para(doc, '理论意义方面，本课题较完整地示范了如何让一个“看似高准确率”的模型结论变得可信：'
              '包括按可注册域名分组的独立测试集、阈值与概率校准严格限定在训练集内部选择、同测试集的'
              '新旧版本对照、以及使用另一时间切片的实时样本做跨时间验证。这些做法对同类课程作业与'
              '小型应用具有普遍参考价值。')
    para(doc, '实践意义方面，本课题把“离线实验脚本 + 演示页面”升级为具备基本安全与治理能力的服务：'
              '采集侧有 SSRF 防护、强制 TLS 校验和固定 IP 建连，服务侧有限流、缓存、有界队列与健康检查，'
              '并提供误报漏报反馈与模型上线门禁，为后续持续学习打下数据基础。')
    para(doc, '教学意义方面，整个工作覆盖了数据清洗、特征工程、模型评估、安全测试、服务开发和文档'
              '归档的完整闭环，全部实验均可通过固定随机种子与脚本复现。')

    # ============================ 二 ============================
    h1(doc, '二、研究目标与内容')
    h2(doc, '2.1 研究目标')
    para(doc, '本课题的目标是：在保留原有“内容特征 + 多分类器”技术路线的前提下，把系统改造为检测结果'
              '可信、真实场景可用、采集过程安全、结构清晰可维护的钓鱼网站检测系统。具体目标如下：')
    bullet(doc, '（1）修复特征与评估缺陷：建立按可注册域名分组、域名零重叠的独立测试集，所有阈值与'
                '校准参数只在训练集内部选择；')
    bullet(doc, '（2）提升检测可靠性：在同一测试集上与原始版本对比，F1 由 0.9557 提升到 0.9885，'
                '漏报由 162 降为 39（约减少 76%）；')
    bullet(doc, '（3）建立安全采集与服务体系：实现 SSRF 防护、强制 TLS 校验、固定 IP 建连、'
                '浏览器沙箱与请求限流缓存；')
    bullet(doc, '（4）建立可解释与持续学习机制：概率校准、三档风险、特征贡献解释、反馈审核与模型门禁；')
    bullet(doc, '（5）保证可复现：固定随机种子与版本元数据，提供覆盖安全、特征、规则、推理与服务的'
                '自动化测试（共 81 项）。')

    h2(doc, '2.2 研究内容')
    para(doc, '围绕上述目标，主要研究内容包括五个方面：')
    bullet(doc, '（1）数据与特征工程。在原有 43 个内容特征基础上补充 24 个 URL/域名特征（长度、路径深度、'
                '可疑与受限顶级域、免费托管平台、子域熵等）；修复 has_image 与 number_of_images 统计 '
                '<image> 而非 <img> 的口径错误；剔除 is_https、brand_in_host 两个由采集方式导致的伪特征；'
                '补充 2026 年抓取的真实合法样本 1,218 条。')
    bullet(doc, '（2）评估体系。以可注册域名为组进行划分，构造 22,146 / 5,657 行的训练与独立测试集'
                '（域名重叠为 0）；采用 Precision、Recall、F1、PR-AUC、ROC-AUC 与混淆矩阵等指标；'
                '阈值与校准只使用训练集 out-of-fold 预测。')
    bullet(doc, '（3）模型与风险分级。训练 7 个分类器与一个仅 URL 特征的兜底模型，采用 F1 加权、'
                '对数几率平均的集成方式；用 isotonic 回归做概率校准；用双阈值分位数法与代价敏感方法'
                '标定风险边界；输出高、低、不确定三档结果，并在页面视角与域名视角冲突时降级为“不确定”。')
    bullet(doc, '（4）安全采集。实现协议与地址校验、内网与保留地址拦截、危险端口与内网后缀过滤、'
                '重定向逐跳校验、响应大小与类型限制；在直连环境下先校验 IP 再连接到该 IP，TLS 握手'
                '以域名作为 SNI、HTTP 头保留域名 Host，消除 DNS TOCTOU 窗口；提供基于 Docker 的浏览器'
                '沙箱与按需 Playwright 渲染。')
    bullet(doc, '（5）服务化与持续学习。提供 FastAPI 接口（同步检测、异步任务、健康检查、反馈收集），'
                '实现令牌桶限流、TTL 缓存、有界队列与轮转日志；反馈经人工审核后导出，模型经注册表与'
                '上线门禁（F1、误报率与指标完整性检查）管理。')

    # ============================ 三 ============================
    h1(doc, '三、国内外研究现状（文献综述）')
    para(doc, '**（1）黑名单与规则方法。** PhishTank、OpenPhish 等公共钓鱼库通过人工与社区举报维护'
              '钓鱼 URL 列表，浏览器厂商的安全浏览服务则在客户端做实时比对，这类方法精度高、部署简单，'
              '但对新上线站点存在收录窗口，面对生命周期只有数小时到数天的钓鱼页面效果有限[1]。'
              '启发式规则通常基于 URL 长度、特殊字符、IP 主机、WHOIS 注册时间与证书信息等，'
              '实现快但容易被攻击者针对性规避。')
    para(doc, '**（2）基于 URL 的机器学习方法。** 这类工作从 URL 字符串本身提取词法特征并训练分类器。'
              'Sahingoz 等比较了七种算法在词法特征上的表现，随机森林取得约 97% 的准确率[2]；'
              'Jain 与 Gupta 提出客户端检测方案，结合 URL、页面与第三方服务信息，报告了很高的准确率[3]。'
              'Khonji 等与 Gupta 等分别对钓鱼检测方法及攻防分类做了系统综述[4,5]。近年来也有工作用'
              '字符级卷积网络端到端学习 URL 表示（如 URLNet[6]）。这类方法的共同问题是依赖 URL '
              '中的可疑模式，对使用正常域名或托管在可信平台上的钓鱼页面不敏感。')
    para(doc, '**（3）基于内容与视觉的方法。** 内容特征方法统计 HTML 中的表单、密码框、iframe、脚本、'
              '隐藏元素与文本长度等结构信息，不依赖 URL 是否已进入黑名单，但对 JavaScript 渲染的'
              '单页应用不友好。视觉方法通过页面截图与品牌页面做相似度比较，如 VisualPhishNet 使用'
              '三元组网络学习页面视觉表示[7]，能识别仿冒品牌页面，但需要渲染与图像处理成本。')
    para(doc, '**（4）可解释性、概率校准与阈值选择。** Lundberg 与 Lee 提出的 SHAP 为模型预测提供'
              '加性特征贡献解释[8]，Tree SHAP 使其可高效用于树模型[9]。Niculescu-Mizil 与 Caruana '
              '指出不少模型的输出分数并不等于概率，需要 Platt 缩放或 isotonic 回归进行校准[10]。'
              '在类别不平衡场景下，PR 曲线比 ROC 曲线更能反映性能[11,12]。此外，实际业务往往需要'
              '三档或多档判断与代价敏感的阈值，而不是固定 0.5 的二分类。')
    para(doc, '**（5）数据集与评测。** PhishTank 与 Tranco 是内容类研究中常用的钓鱼与合法样本来源；'
              'Tranco 针对排名操纵做了加固，适合作为合法域名榜单[13]。现有研究常见的评测缺陷包括：'
              '随机划分导致同一站点或同一模板跨集合泄漏、只报告 accuracy、在测试集上选择阈值、'
              '以及忽略合法样本的形态偏差。这些问题会显著高估模型在真实场景中的效果。')
    para(doc, '**（6）研究空白与本文定位。** 综合来看，现有工作较少讨论“同分布 0.99 的指标在跨时间'
              '样本上是否仍然成立”，也较少给出端到端的采集安全与服务治理方案。本文针对这三点开展'
              '工作：修正评估协议、补充真实样本、用实时样本验证，并在安全采集与服务化上给出可复现'
              '的实现与测试。')

    # ============================ 四 ============================
    h1(doc, '四、研究方法与技术路线')
    h2(doc, '4.1 研究方法')
    bullet(doc, '（1）文献调研与现状分析：梳理黑名单、URL 词法特征、内容与视觉方法、可解释性、'
                '概率校准与评测方法，明确本文要解决的空白。')
    bullet(doc, '（2）数据驱动的诊断方法：统计特征向量塌缩（10,524 条钓鱼页 → 323 种向量）、'
                '正类占比（2.1%）、合法 URL 的路径分布（path_len=0 占 100%）以及 https 样本的标签分布，'
                '用数据定位问题而不是凭经验。')
    bullet(doc, '（3）对照实验与消融分析：在同一测试集上对比 v1 与 v8；设置“只换阈值”对照；'
                '对比仅内容特征与内容+URL 特征；对比数据增强前后；对疑似伪特征做剔除实验。')
    bullet(doc, '（4）分组交叉验证与独立测试：按可注册域名使用 GroupShuffleSplit 划分，'
                '训练集内部使用 GroupKFold 做 out-of-fold 概率；测试集只在最后评估一次。')
    bullet(doc, '（5）概率校准与代价敏感阈值：使用 isotonic 回归校准；风险边界用双阈值分位数法'
                '（上界控制漏检、下界控制误报）并在近期真实样本上标定，代价比取漏报:误报 = 10:1。')
    bullet(doc, '（6）安全工程与单元测试：对 SSRF、DNS TOCTOU、资源耗尽等威胁建模，实现后编写'
                '自动化测试验证（SSRF 用例 25 项、固定 IP 用例 7 项等）。')
    bullet(doc, '（7）跨时间验证：使用 OpenPhish 实时 feed 与 2026 年抓取的合法站点，'
                '检验模型在分布漂移下的表现。')

    h2(doc, '4.2 技术路线')
    para(doc, '系统的总体技术路线如图 1 所示，分为离线训练、在线检测、服务与持续学习三个部分。')
    add_figure(doc, FIG_ROUTE, '图 1  系统技术路线示意图', width_in=6.3)
    para(doc, '离线部分（training.py）负责读取 2022 年原始数据与 2026 年补充合法样本，修复历史图片特征，'
              '构造 67 维特征，按域名分组划分并训练 7 个模型与仅 URL 兜底模型，在训练集内部完成阈值选择'
              '与概率校准，最后保存模型产物与版本元数据。在线部分（predictor.py）负责安全采集、按需渲染、'
              '特征构造、集成与校准、风险分档以及规则和证书信号检查；服务层提供 HTTP API 与界面，'
              '并以限流、缓存、队列保障稳定性。用户反馈经人工审核后回流，定期触发重训与上线门禁，'
              '形成持续学习闭环。')

    h2(doc, '4.3 数据与实验方案')
    para(doc, '（1）数据来源与规模。原始数据来自 PhishTank 钓鱼清单与 Tranco 合法域名榜（2022 年采集），'
              '共 16,061 条合法、10,524 条钓鱼；为修正合法样本的形态偏差，另于 2026 年从 Tranco 头部'
              '域名及 gov.cn/edu.cn 域名出发，抓取首页与站内深层链接，补充合法样本 1,218 条。'
              '合并、按 URL 去重后共 27,803 行、涉及 16,288 个可注册域名，详见表 1。')
    add_table(doc, '表 1  数据集构成',
              ['数据子集', '来源', '样本数', '说明'],
              [['原始合法样本', 'Tranco（2022）', '16,061', '多为裸域名首页'],
               ['原始钓鱼样本', 'PhishTank（2022）', '10,524', '模板重复度高'],
               ['补充合法样本', 'Tranco + gov/edu（2026 抓取）', '1,218', '含深层链接，gov/edu 195 条'],
               ['合计', '—', '27,803', '16,288 个域名；67 维特征']],
              widths=[3.0, 5.0, 2.0, 5.0])
    para(doc, '（2）特征与划分。特征为 43 个内容特征与 24 个 URL 特征，共 67 维。按可注册域名使用 '
              'GroupShuffleSplit（test_size=0.2，随机种子 42）划分：训练集 22,146 行、13,030 个域名，'
              '测试集 5,657 行、3,258 个域名，训练集与测试集的域名重叠数为 0。')
    para(doc, '（3）评价指标。使用准确率、精确率、召回率、F1、PR-AUC、ROC-AUC 以及混淆矩阵'
              '（TP/FP/FN/TN）。在类别不平衡时以 F1 与 PR-AUC 为主，accuracy 仅作参考。')
    para(doc, '（4）阈值与校准方案。所有阈值与校准器只在训练集 out-of-fold 概率上拟合；'
              '风险三档使用双阈值分位数法确定，并用近期 265 条真实样本完成外部标定（高置信阈值 0.41、'
              '低风险边界 0.17），训练集内部策略因概率两极而退化时自动回退并记录。')
    para(doc, '（5）跨时间验证方案。钓鱼样本取自 OpenPhish 实时 feed 的独立抽样，合法样本取自 2026 年'
              '抓取的站点，判定路径与系统线上流程一致（能获取有效内容使用完整模型，否则使用仅 URL 模型）。')
    para(doc, '（6）实现环境。Python 3.13，scikit-learn 1.9.1、pandas 3.1.2、streamlit 1.67.0、'
              'FastAPI 0.166.0、Playwright 1.65.3、SHAP 0.54.1；所有实验固定随机种子 42，并保存模型与'
              '评估元数据以便复现。')

    # ============================ 五 ============================
    h1(doc, '五、研究过程与结果分析')
    h2(doc, '5.1 研究过程')
    para(doc, '整个工作按照“先诊断、再修正、后扩展”的顺序推进，大致可分为六个阶段：')
    bullet(doc, '阶段 0：环境与可运行性。修复 python 命令缺失、依赖版本与 Python 3.13 不兼容、'
                'Streamlit 应用需用 streamlit run 启动等问题，补齐虚拟环境与依赖清单。')
    bullet(doc, '阶段 1：问题诊断。统计发现 10,524 条钓鱼页去重后仅剩 323 种内容向量（2.1%）；'
                '随机划分下随机森林的 accuracy 为 0.982 而 F1 仅 0.3409，SVM 召回为 0；'
                'tranco 合法 URL 全部为裸域名首页；https 样本仅 602 条且全部为钓鱼（采集伪特征）。')
    bullet(doc, '阶段 2：评估与特征修复。改用按域名分组的独立测试集，阈值与校准只在训练集选择；'
                '补充 24 个 URL 特征；修复 <image>/<img> 口径错误并迁移历史数据；剔除 is_https 与 '
                'brand_in_host 两个伪特征；建立 67 维特征规范与版本校验。')
    bullet(doc, '阶段 3：数据增强。两轮抓取真实合法站点（国际 1,015 条、国内 gov/edu 203 条，合计 1,218 条），'
                '使深层合法链接的误报率由 96.96% 降至 0.87%，税务查验页的钓鱼概率由 100% 降至 23%。')
    bullet(doc, '阶段 4：模型与策略。为 7 个模型分别做 isotonic 校准（高斯朴素贝叶斯的 F1 由 0.9357 '
                '提升到 0.9759）；引入“仅 URL 特征”兜底模型；用双阈值分位数法给出三档边界，'
                '并在页面视角与域名视角冲突时降级为“不确定”。')
    bullet(doc, '阶段 5：安全与服务化。实现 SSRF 防护、强制 TLS 校验、固定 IP 建连（保留 SNI 与 Host）、'
                'Docker 沙箱参数化、按需 Playwright 渲染、FastAPI 接口、限流缓存队列、反馈与模型注册表；'
                '测试用例累计 81 项。')

    h2(doc, '5.2 结果与分析')
    para(doc, '5.2.1 独立测试集上的模型表现', indent=False, size=12, bold=True)
    para(doc, '在 5,657 行、3,258 个域名的独立测试集上，各模型与集成的结果见表 2。随机森林取得最高的 '
              'F1（0.9935）、PR-AUC（0.9994）与 ROC-AUC（0.9995）；7 模型集成的 F1 为 0.9885；'
              '仅使用 URL 特征的兜底集成也达到 0.9881，说明补充的 URL 特征已经能够承载大部分判别信息。')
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
    para(doc, '值得注意的是，高斯朴素贝叶斯的原始概率过度自信，F1 为 0.9357；经过 isotonic 校准后 F1 '
              '提升到 0.9759，提升约 0.04。这说明“概率是否可解释”与“排序是否正确”是两个问题，'
              '校准对分数不可靠的模型收益最大。')

    para(doc, '5.2.2 与原始版本（v1）的同测试集对比', indent=False, size=12, bold=True)
    para(doc, '为公平比较，将 v1 的 43 个原始内容特征（保留未修复的图片特征）与 v8 的完整流程放在'
              '同一划分、同一测试集上评估，结果见表 3 与图 2。v1 的 F1 为 0.9557、漏报 162 个；'
              'v8 的 F1 为 0.9885、漏报 39 个，漏报减少约 76%，同时误报由 22 个降至 10 个。'
              '单独设置“只更换阈值”的对照后，v1 的 F1 仅从 0.9557 变为 0.9568，说明提升主要来自'
              '特征、模型与校准而不是阈值调整。')
    add_table(doc, '表 3  v1 与 v8 在同一测试集上的对比',
              ['版本', '准确率', '精确率', '召回率', 'F1', 'PR-AUC', 'FP', 'FN'],
              [['v1 原版', '0.9675', '0.9890', '0.9245', '0.9557', '0.9850', '22', '162'],
               ['v1 + 最优阈值', '0.9682', '0.9857', '0.9296', '0.9568', '0.9850', '29', '151'],
               ['v8（校准 0.5）', '0.9913', '0.9953', '0.9818', '0.9885', '0.9983', '10', '39'],
               ['v8（策略 0.41）', '0.9912', '0.9865', '0.9902', '0.9884', '0.9983', '29', '21'],
               ['v8（低风险 0.17）', '0.9784', '0.9518', '0.9935', '0.9722', '0.9983', '108', '14']],
              widths=[4.0, 1.8, 1.8, 1.8, 1.5, 1.9, 1.1, 1.1])
    add_figure(doc, FIG_CMP, '图 2  v1 与 v8 在同一测试集上的对比', width_in=6.2)
    para(doc, '表 3 的后两行体现了“风险档位”的取舍：将阈值降到 0.41 可把漏报压缩到 21 个，但误报升至 '
              '29 个；继续降到 0.17 则以 108 个误报换取 14 个漏报。系统默认以 0.5 附近作为主判定，'
              '并把 0.41 与 0.65 两个边界用于“高置信告警”与“不确定”提示，用户可以按业务代价选择档位。')

    para(doc, '5.2.3 消融实验与数据增强', indent=False, size=12, bold=True)
    para(doc, '为定位提升来源，做了以下对照实验（见表 4）：仅使用 43 个内容特征、按特征去重的等权协议下，'
              '随机森林的 F1 为 0.4637；补充 24 个 URL 特征后提升到 0.9919，这是最关键的改进。'
              '剔除 is_https 与 brand_in_host 两个伪特征后，整体 F1 几乎不变（0.9981 → 0.9979），'
              '但此前被误判的 xauat.site 钓鱼概率由 75% 降至 15%，说明去除伪特征提升的是真实可用性。')
    add_table(doc, '表 4  消融与数据增强效果',
              ['实验', '改动前', '改动后', '说明'],
              [['内容特征 vs 内容+URL（等权协议）', 'F1 0.4637', 'F1 0.9919', '随机森林，按特征去重'],
               ['剔除 is_https / brand_in_host', 'F1 0.9981', 'F1 0.9979', 'xauat 误判概率 75% → 15%'],
               ['深层合法链接误报率', '96.96%', '0.87%', '补充 1,218 条真实合法样本'],
               ['原数据 F1（同划分）', '0.9983', '0.9928', '增强的代价：略降'],
               ['税务查验页钓鱼概率', '0.990', '0.725（完整模型）/ 23%（仅 URL）', '完整模型在 App 中改用仅 URL 兜底']],
              widths=[4.6, 2.8, 4.2, 3.4])
    para(doc, '数据增强的细节是：第一轮从 Tranco 前 800 个域名抓取首页与 1~3 个站内链接，得到 1,015 条合法样本；'
              '第二轮从 tranco 的 gov.cn 与 edu.cn 域名中取 300 个，得到 203 条（含 130 条深层链接）。'
              '为验证增强效果，将增强样本按 URL 哈希 8:2 划分，仅用 80% 参与训练，在留出的 182 条深层链接上'
              '比较误报率：未增强为 96.96%，增强后为 0.87%。需要说明的是，这用掉了约 0.6 个百分点的同分布 F1，'
              '属于“指标略降、可用性明显提升”的取舍。')

    para(doc, '5.2.4 跨时间验证', indent=False, size=12, bold=True)
    para(doc, '同分布测试集反映的是“同一时期、同一分布”的性能。为检验分布漂移下的表现，使用与阈值标定样本'
              '不同的另一批 OpenPhish 实时样本（109 条可访问的钓鱼 URL）与 2026 年抓取的 56 条合法站点'
              '进行评估，结果见表 5。')
    add_table(doc, '表 5  实时样本（2026）上的验证结果',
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
    para(doc, '结果说明：即使面对 2026 年的钓鱼站点，系统仍能保持约 93%~95% 的检出率；但相对同分布 0.99 '
              '的 F1 有所下降，说明“同分布高指标”不能直接等同于真实场景效果，跨时间验证是必要的。')

    para(doc, '5.2.5 安全性与工程质量测试', indent=False, size=12, bold=True)
    para(doc, '项目共编写 81 项自动化测试（pytest），分布如表 6。安全相关用例覆盖了协议限制、内网与保留地址、'
              '危险端口、内网后缀、URL 凭据、重定向逐跳校验、响应大小与类型限制以及 TLS 校验收敛（verify=True）；'
              '固定 IP 建连部分用单元测试验证了“连接到校验过的 IP、TLS 使用域名做 SNI”等关键行为；'
              '服务层测试覆盖了限流、缓存命中、队列上限与异步任务。接口实测中，向 /predict 提交内网地址'
              '返回 400 并说明原因，重复请求命中缓存返回 X-Cache: HIT，超过限流阈值返回 429 与 Retry-After。')
    add_table(doc, '表 6  自动化测试分布',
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
    para(doc, '此外，在真实站点上的回归结果符合预期：百度首页被判为低风险（钓鱼概率约 0.1%）并启用完整特征；'
              '国家税务总局发票查验页因是 JavaScript 单页应用而走“仅 URL 特征”兜底，最终判为低风险（约 23%）；'
              'WAF/反爬返回 403 的站点会被明确提示原因；内网地址会在采集入口被拦截。')

    para(doc, '5.2.6 误差分析', indent=False, size=12, bold=True)
    para(doc, '实时样本中的漏检主要来自两类情形：一是托管在 github.io、vercel.app、gitbook.io、pages.dev '
              '等可信平台上的钓鱼页面——这些域名的 URL 结构完全正常，可疑顶级域、IP 主机等特征均不触发；'
              '二是中性短域名且页面内容很少的站点。针对平台托管，我们增加了 hosting_platform 特征与运行时'
              '规则层（平台托管 + 密码框、跨域表单、品牌词不符等），但规则层单独召回仅约 10%，并伴随约 4% 的'
              '误报，因此只作为“人工复核提示”，不覆盖模型结论。另一个观察是钓鱼证书普遍很新：实时钓鱼证书'
              '年龄中位数为 2 天，而合法站点为 58 天；将“证书 < 3 天”作为提示规则时召回约 53%、误报约 1.4%，'
              '已作为运行时外部信号展示，但无法进入训练集（2022 年数据没有历史证书信息）。')

    # ============================ 六 ============================
    h1(doc, '六、结论与展望')
    h2(doc, '6.1 主要结论')
    para(doc, '本课题在保留原有内容特征技术路线的基础上，完成了从评估、特征、模型到安全与服务的系统改造，'
              '主要结论如下：')
    bullet(doc, '（1）定位并量化了原系统的三类根本问题：特征向量塌缩（10,524 条钓鱼页仅 323 种向量、正类 2.1%）、'
                '评估泄漏（随机划分下 F1 仅 0.3409 而 accuracy 达 0.982）、合法样本形态偏差（裸域名首页占 100%）。')
    bullet(doc, '（2）建立了可信的评估体系：按可注册域名分组划分独立测试集（域名重叠为 0），阈值与校准只在'
                '训练集内部选择；在此基础上，随机森林独立测试 F1 达到 0.9935，7 模型集成 F1 为 0.9885。')
    bullet(doc, '（3）特征与数据改进有效：67 维特征使等权协议下 F1 由 0.4637 提升到 0.9919；'
                '补充 1,218 条真实合法样本使深层链接误报率由 96.96% 降至 0.87%。')
    bullet(doc, '（4）与原始版本同一测试集对比：F1 由 0.9557 提升到 0.9885，召回率由 92.45% 提升到 98.18%，'
                '漏报减少约 76%，误报由 22 降为 10；实时样本上检出率约 93%~95%，误报为 0%~3.57%。')
    bullet(doc, '（5）完成了安全与工程化：SSRF 防护、强制 TLS 校验、固定 IP 建连、Docker 沙箱参数化、'
                'API 限流/缓存/队列、反馈审核与模型门禁；81 项自动化测试全部通过。')

    h2(doc, '6.2 不足与展望')
    para(doc, '本课题仍存在以下不足：')
    bullet(doc, '（1）Docker 沙箱在当前环境中没有可用的守护进程，只完成了参数构造与降级逻辑的单元测试，'
                '未做容器实机验证；')
    bullet(doc, '（2）接口尚未加入认证与访问控制，也未做压力测试，距离生产部署仍有差距；')
    bullet(doc, '（3）风险阈值的外部标定样本仅 265 条，需要按月滚动标定并记录样本版本；')
    bullet(doc, '（4）平台托管钓鱼仍是主要盲区，RDAP 域名年龄在当前网络可用性差，外部情报接入有限；')
    bullet(doc, '（5）训练数据仍以 2022 年为主，缺少持续的时间切片训练与漂移监控。')
    para(doc, '后续可以从以下方向改进：引入域名白/黑名单级联以进一步降低误报；把证书年龄、CT 日志、'
              'DNS 首次出现时间等外部信号纳入元模型；在具备 Docker 的环境完成渲染容器的实机验证，'
              '并补充接口认证、压测与审计日志；建立每周一次的实时评估与漂移监控，结合反馈样本自动触发'
              '重训与上线门禁，形成更完整的持续学习闭环。')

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
