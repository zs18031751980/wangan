"""基于学校 PPT 模板生成汇报稿。

思路：模板的版式是空的，装饰都在每一页上，因此直接"复制内容页"再改文字，
可以最大程度保留原设计（导航栏、标题线、背景块、校徽）。
"""

import copy
import io
import os

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR
from pptx.util import Inches, Pt

TEMPLATE = '/home/shuai/桌面/文件/学校/西安建筑科技大学ppt模板/西安建筑科技大学模板-3.pptx'
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'docs',
                   '西安建筑科技大学_钓鱼网站检测_汇报.pptx')
CHART = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'docs', '图_v1_v8对比.png')

SECTIONS = ['研究背景', '架构设计', '关键技术', '实验结果', '总结展望']

LABEL_MAP = {'绪论背景': SECTIONS[0], '研究思路': SECTIONS[1],
             '关键技术难点': SECTIONS[2], '研究成果': SECTIONS[3],
             '论文总结': SECTIONS[4]}


def cleanup_labels(shapes):
    """模板的旧导航文字可能藏在组合形状里，递归替换成我们的章节名。"""
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            cleanup_labels(sh.shapes)
        elif sh.has_text_frame:
            t = sh.text_frame.text.strip()
            if t in LABEL_MAP:
                set_text(sh, LABEL_MAP[t])


def set_text_safe(sh, text):
    set_text(sh, text)


# --------------------------------------------------------------------------- #
# 文本工具：只替换 run 文本，保留模板的字号/字体/颜色
# --------------------------------------------------------------------------- #
def set_text(shape, text):
    tf = shape.text_frame
    paras = tf.paragraphs
    first = paras[0]
    if first.runs:
        first.runs[0].text = text
        for r in first.runs[1:]:
            r._r.getparent().remove(r._r)
        for extra in paras[1:]:
            extra._p.getparent().remove(extra._p)
    else:
        first.text = text


def set_bullets(shape, items, *, size=15, space_after=6, top=None, height=None):
    tf = shape.text_frame
    tf.word_wrap = True
    paras = tf.paragraphs
    # 以第一段为格式模板
    for extra in paras[1:]:
        extra._p.getparent().remove(extra._p)
    p0 = tf.paragraphs[0]
    set_text(shape, items[0])
    for item in items[1:]:
        new_p = copy.deepcopy(p0._p)
        tf._txBody.append(new_p)
        last = tf.paragraphs[-1]
        if last.runs:
            last.runs[0].text = item
    for p in tf.paragraphs:
        p.space_after = Pt(space_after)
        for r in p.runs:
            r.font.size = Pt(size)
    if top is not None:
        shape.top = top
    if height is not None:
        shape.height = height


def find_shape(slide, needle, *, contains=False):
    for sh in slide.shapes:
        if sh.has_text_frame:
            t = sh.text_frame.text.strip()
            if (needle in t) if contains else (t == needle):
                return sh
    return None


def set_nav(slide, current_index):
    """把顶部五个导航文字换成章节名，并把高亮块移动到当前章节。"""
    navs = [sh for sh in slide.shapes
            if sh.has_text_frame and sh.text_frame.text.strip() in
            ('绪论背景', '研究思路', '关键技术难点', '研究成果', '论文总结')]
    navs.sort(key=lambda s: s.left)
    for i, sh in enumerate(navs[:5]):
        set_text(sh, SECTIONS[i])
        for r in sh.text_frame.paragraphs[0].runs:
            r.font.bold = (i == current_index)
            r.font.color.rgb = (RGBColor(0xFF, 0xFF, 0xFF) if i == current_index
                                else RGBColor(0x59, 0x59, 0x59))

    # 模板的高亮块固定在第一项，按当前章节移动
    for shp in slide.shapes:
        w, h = shp.width / 914400, shp.height / 914400
        if (shp.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and shp.top < 20000
                and 1.5 < w < 2.1 and 0.7 < h < 1.0):
            target = navs[current_index]
            shp.left = target.left - Inches(0.27)
            shp.width = target.width + Inches(0.54)
            break


# --------------------------------------------------------------------------- #
# 复制页面（含图片关系）
# --------------------------------------------------------------------------- #
def duplicate_slide(prs, src):
    new = prs.slides.add_slide(src.slide_layout)
    for shp in list(new.shapes):
        shp._element.getparent().remove(shp._element)
    for shp in src.shapes:
        if shp.shape_type == MSO_SHAPE_TYPE.PICTURE:
            new.shapes.add_picture(io.BytesIO(shp.image.blob), shp.left, shp.top,
                                   shp.width, shp.height)
        else:
            new.shapes._spTree.append(copy.deepcopy(shp._element))
    return new


def delete_original(prs, keep_elements):
    sld_id_lst = prs.slides._sldIdLst
    for el in list(sld_id_lst):
        if el not in keep_elements:
            sld_id_lst.remove(el)


def reorder(prs, ordered_elements):
    sld_id_lst = prs.slides._sldIdLst
    for el in list(sld_id_lst):
        sld_id_lst.remove(el)
    for el in ordered_elements:
        sld_id_lst.append(el)


# --------------------------------------------------------------------------- #
# 内容定义
# --------------------------------------------------------------------------- #
CONTENT = [
    # (章节序号, 标题, 小节标题, [要点], 讲稿)
    (0, '项目背景与目标', '研究背景概述', [
        '钓鱼网站仿冒品牌页面，骗取账号、验证码与支付信息',
        '原项目：43 个网页内容特征 + 7 个分类器 + Streamlit 演示',
        '本次目标：保留技术路线，提升真实场景的可靠性与安全性',
        '工作方式：先诊断 → 修正评估口径 → 补齐工程能力',
    ], '本项目最初是一个基于内容特征的钓鱼网站检测演示。我们的工作不是推翻重来，'
       '而是先回答一个问题：它到底能不能用。诊断后发现特征、评估和样本三方面都有问题，'
       '于是按"先可信、再可用、最后安全"的顺序改造。'),

    (0, '原版系统的三大问题', '问题诊断', [
        '特征塌缩：10,524 条钓鱼页只对应 323 种内容向量（正类 2.1%）',
        '评估失真：随机划分导致模板泄漏，accuracy 虚高、F1 仅 0.34',
        '样本偏差：合法样本全是裸域名首页，深层链接被误判为钓鱼',
        '附带问题：verify=False、存在 SSRF 风险、阈值写死、启动即训练',
    ], '这三个问题层层递进。特征太粗导致正类塌缩，评估口径又把问题掩盖了，'
       '而合法样本的形态不真实，让模型把"带路径"当成了钓鱼信号。'),
]

DIVIDERS = {
    2: ('PART·ONE', '研究背景与问题', 'BACKGROUND & PROBLEMS'),
    8: ('PART·TWO', '系统架构与评估设计', 'ARCHITECTURE & EVALUATION'),
    10: ('PART·THREE', '关键技术实现', 'KEY IMPLEMENTATION'),
    12: ('PART·FOUR', '实验结果与分析', 'RESULTS & ANALYSIS'),
    23: ('PART·FIVE', '总结与展望', 'SUMMARY & OUTLOOK'),
}

ALL_CONTENT = [
    (0, '项目背景与目标', '研究背景概述', [
        '钓鱼网站仿冒品牌页面，骗取账号、验证码与支付信息',
        '基座：GitHub 开源项目 emre-kocyigit/phishing-website-detection-content-based 二次开发',
        '原项目：43 个内容特征 + 7 个分类器 + Streamlit 演示',
        '本次新增：24 个 URL 特征、1,218 条合法样本、安全采集、校准解释、服务化',
        '过程：诊断原项目 → 修正评估口径 → 补齐工程能力',
    ], '本次作业基于 GitHub 开源项目 emre-kocyigit/phishing-website-detection-content-based 二次开发，'
       '原项目有 43 个内容特征、7 个分类器和 Streamlit 演示。本次新增了 24 个 URL 特征和 1,218 条合法样本，'
       '做了概率校准与解释、安全采集和接口服务，并修正了原项目的评估口径。'),

    (0, '原版系统的三大问题', '问题诊断', [
        '特征塌缩：10,524 条钓鱼页只对应 323 种内容向量（正类 2.1%）',
        '评估失真：随机划分导致模板泄漏，accuracy 虚高、F1 仅 0.34',
        '样本偏差：合法样本全是裸域名首页，深层链接被误判',
        '附带问题：verify=False、SSRF 风险、阈值写死、启动即训练',
    ], '三个问题层层递进：特征太粗导致正类塌缩；评估口径把问题掩盖了；'
       '合法样本形态不真实，让模型把"带路径"当成钓鱼信号。'),

    (1, '总体架构设计', '离线训练 + 在线推理', [
        '离线：dataset → training → artifacts（模型 / 阈值 / 校准器 / 版本）',
        '在线：fetcher → renderer → 67 维特征 → 集成 → 校准 → 风险分档',
        '服务：FastAPI + 限流 / 缓存 / 队列；Streamlit 复用同一 Predictor',
        '闭环：反馈 → 人工审核 → 导出 → 重训 → 门禁上线',
    ], '我们把训练和推理彻底分开：训练离线产出模型文件，线上只加载，不再启动时训练。'
       '在线链路是采集、特征、集成、校准、分档五步，外面再包一层限流与缓存。'),

    (1, '可信评估协议', '按域名分组 · 独立测试集', [
        '按可注册域名分组划分，训练 / 测试域名零重叠',
        '独立测试集只在最后评估一次，不参与阈值与模型选择',
        '阈值与校准只使用训练集 out-of-fold 预测',
        '指标：P / R / F1 / PR-AUC / ROC-AUC / 混淆矩阵',
    ], '评估是最容易被做"好看"的地方。我们按域名分组切分，保证测试集是没见过的网站；'
       '阈值和校准器只在训练集内部选，测试集只在最后跑一次。'),

    (1, '相对原项目的优化', '原项目 → 当前版本', [
        '评估：随机 5 折、阈值 0.5 → 域名分组独立测试集；阈值与校准只在训练集选',
        '特征：43 维、图片特征失效 → 67 维（+24 URL）；修复 img/image；去两个伪特征',
        '数据：2022 年 26,585 行 → 补 1,218 条 2026 合法样本；深层误报 96.96% → 0.87%',
        '模型：二分类、未校准 → 仅 URL 兜底、F1 加权 logit、isotonic 校准、三档风险、SHAP',
        '采集与渲染：verify=False、无 SSRF → 强制 TLS、SSRF 防护、固定 IP、Playwright 渲染',
        '服务与工程：仅 Streamlit、启动即训练 → 离线训练产物、API/限流缓存队列、反馈门禁、81 项测试',
    ], '这一页是相对原项目的优化总览，六个方面分别对应后面的关键技术页和实验结果页。'
       '评估和特征是提升的主要来源，数据增强解决真实合法页面的误判，安全和服务化让系统可以对外运行。'),

    (1, 'v1→v8 版本演进', '从原项目到当前版本的阶段划分', [
        'v1 原版：43 个内容特征 + 7 个分类器；随机 5 折、阈值 0.5；F1 0.3409',
        'v2：引入 18 个 URL 特征；内容指纹分组评估；OOF 阈值；F1 加权 logit；界面改造',
        'v3–v4：两轮数据增强共 1,218 条；新增 tld_restricted；深层误报 96.96% → 0.87%',
        'v5–v6：平台托管特征与规则层；4 个子域特征；证书年龄信号；实时样本验证',
        'v7：SSRF/TLS 防护、域名分组独立测试、图片特征修复、Playwright、校准与 SHAP、38 项测试',
        'v8：固定 IP 建连、Docker 沙箱、FastAPI 与限流缓存、数据驱动阈值、反馈与门禁、81 项测试',
    ], '从版本上看，v2 修正评估口径和特征；v3、v4 补数据；v5、v6 补平台特征、规则和外部信号；'
       'v7 做工程化改造；v8 做服务化、阈值标定和持续学习。报告的 5.1 节有完整的版本演进表。'),

    (2, '特征体系设计', '43 个内容特征 + 24 个 URL 特征', [
        '内容：表单 / 密码框 / iframe / 脚本 / 文本长度等结构统计',
        'URL：长度、路径深度、可疑/受限顶级域、托管平台、子域熵',
        '修复：<image> 与 <img> 口径统一，历史数据用 number_of_img 回填',
        '规范：feature_spec 固定 67 维名称与顺序，训练和推理共用',
    ], '原来的图片特征统计的是 <image> 标签，而网页几乎都用 <img>，'
       '导致这两个特征在 2.6 万条样本里只有 0.92% 和 1.56% 非零（含 <img> 的样本占 54.5%）。修复后重新具备判别力。'),

    (2, '模型与风险分级', '7 模型 + 概率校准 + 三档风险', [
        '7 个 sklearn 模型 + 仅 URL 兜底模型，F1 加权 logit 集成',
        'isotonic 概率校准：NB 的 F1 由 0.9357 提升到 0.9759',
        '三档风险：high / uncertain / low，不强行二分类',
        'SHAP 解释 Top-8 特征；规则命中给出具体原因',
    ], '校准解决的是"分数能不能当概率看"。高斯朴素贝叶斯过度自信，校准后 F1 提升约 0.04。'
       '风险分三档，证据冲突时判"不确定"，而不是硬给一个结论。'),

    (2, '安全采集与服务治理', 'SSRF 防护 · 固定 IP · 服务治理', [
        'SSRF 防护：协议 / 内网 / 保留地址 / 危险端口 / 重定向逐跳校验',
        '固定 IP 建连：SNI 与 Host 仍为域名，消除 DNS TOCTOU',
        '强制 TLS 校验；Docker 沙箱限制资源；Playwright 按需渲染',
        'API 限流 20 rps、缓存 300 s、有界队列、健康检查与轮转日志',
    ], '安全是本阶段的重点。原来的代码用了 verify=False，也没有内网地址校验。'
       '现在采集统一经过安全模块：先解析校验 IP，再连这个 IP，TLS 用域名做 SNI，'
       '每次重定向重新校验。'),

    (3, '原版与当前版本对比', '同一测试集 · 域名零重叠', [], 
     '这是同测试集对比：5,657 行、3,258 个域名，与训练集零重叠。'
     '原版 F1 为 0.9557，当前版本为 0.9885；漏报从 162 降到 39，误报从 22 降到 10。'
     '只换阈值仅提升 0.001，说明提升来自特征与模型，而不是调阈值。'),

    (3, '实时样本验证', '2026 年 OpenPhish 实时数据', [
        '样本：OpenPhish 实时 feed + 2026 年抓取的真实合法站点',
        '检出率：92.66%（阈值 0.5）/ 94.50%（策略高置信档）',
        '误报率：0%（阈值 0.5）/ 3.57%（策略档，目标 ≤ 5%）',
        '结论：同分布的 0.99 不代表真实场景，必须做跨时间验证',
    ], '实时样本才是试金石。我们用与标定样本不同的另一批数据评估，'
       '检出率约 93%，误报为 0；策略档更激进，召回更高但接受约 3.6% 的误报。'),

    (3, '局限与改进方向', '问题与反思', [
        'Docker 沙箱未实机验证；接口缺少认证、未做压测',
        '阈值标定样本仅 265 条，需要按月滚动标定',
        '平台托管钓鱼（pages.dev 等）仍是主要盲区',
        '模型数据为 2022 + 2026 混合，缺少漂移监控',
    ], '这一页讲不足。沙箱因为本机没有 Docker 守护进程，只做了参数和降级测试；'
       '接口还没有认证；阈值标定样本也偏少。这些都在报告里如实写明。'),

    (4, '工作总结', '从脚本到系统', [
        '修好"跑不起来"：环境、依赖、启动方式与配置',
        '修好"结果不可信"：评估协议、特征修复、独立测试集',
        '修好"不可用"：URL 特征、数据增强、风险分级、安全采集',
        '交付：81 项测试、HTTP API、完整文档与可复现实验',
    ], '一句话总结：把"能跑的脚本"变成了"可信、可用、可维护的系统"。'
       '模型指标从 F1 0.9557 提升到 0.9885，漏报减少约 76%，同时补上了安全与服务化能力。'),

    (4, '展望', '后续工作', [
        '域名白 / 黑名单级联，进一步降低误报',
        '证书 / CT / DNS 情报纳入元模型，提升平台类钓鱼识别',
        '渲染容器化、压测与接口认证，达到公网部署条件',
        '每周漂移监控与自动重训，形成持续学习闭环',
    ], '后续优先做三件事：域名名单级联降误报、外部情报进元模型、'
       '以及把渲染容器化并补上认证和压测，让它真正能对外提供服务。'),

    (4, '小组分工', '八人分工与负责模块', [
        '成员一 惠浩轩｜数据与增强：新增 1,218 条合法样本、按 URL 去重',
        '成员二 张帅｜特征工程：修复图片特征、新增 24 个 URL 特征、67 维规范',
        '成员三 吴佳宝｜训练与评估：域名分组划分、OOF 阈值、7 模型独立测试',
        '成员四 王佳宇｜集成与决策：F1 加权 logit、概率校准、三档风险、SHAP',
        '成员五 王程宇｜安全采集：SSRF 防护、强制 TLS、固定 IP 建连、重定向校验',
        '成员六 王子墨｜动态渲染、规则与信号：Playwright、Docker 沙箱、证书/RDAP 信号',
        '成员七 邢锦雅｜Streamlit 界面：中文界面、离线加载、分步检测、证据冲突、特征贡献',
        '成员八 刘坤｜服务与交付：FastAPI、限流缓存队列、反馈审核、模型门禁、81 项测试',
    ], '本项目由八名成员共同完成。成员一负责数据整理、采集与合法样本增强，新增 1,218 条样本并按 URL 去重；'
       '成员二负责图片特征修复、24 个 URL 特征和 67 维特征规范；成员三负责训练流程、域名分组划分、OOF 阈值与评估；'
       '成员四负责 F1 加权 logit 集成、isotonic 校准、三档风险决策与 SHAP；成员五负责 SSRF 防护、强制 TLS、固定 IP 建连与重定向校验；'
       '成员六负责 Playwright 动态渲染、Docker 沙箱、风险规则、证书年龄与 RDAP 外部信号；'
       '成员七负责 Streamlit 中文界面、离线模型加载、分步检测状态、证据冲突与特征贡献展示；'
       '成员八负责 FastAPI 接口、限流缓存与任务队列、反馈审核、模型注册门禁、81 项测试与交付。'),
]

# 各章节对应的内容页数量
SECTION_COUNTS = [2, 4, 3, 3, 3]


def main():
    prs = Presentation(TEMPLATE)
    orig_ids = list(prs.slides._sldIdLst)

    # ---------------- 封面 ----------------
    cover = prs.slides[0]
    for sh in cover.shapes:
        if not sh.has_text_frame:
            continue
        t = sh.text_frame.text.strip()
        if '导航栏设计' in t:
            set_text(sh, '基于机器学习的钓鱼网站检测系统')
            for r in sh.text_frame.paragraphs[0].runs:
                r.font.size = Pt(38)
        elif '西安建筑科技大学答辩模版' in t:
            set_text(sh, '课程作业汇报')
            for r in sh.text_frame.paragraphs[0].runs:
                r.font.size = Pt(18)
        elif t.startswith('答辩人') or t.startswith('姓名'):
            set_text(sh, '姓名：__________')
            for r in sh.text_frame.paragraphs[0].runs:
                r.font.size = Pt(14)
        elif t.startswith('指导老师'):
            set_text(sh, '指导教师：__________')
            for r in sh.text_frame.paragraphs[0].runs:
                r.font.size = Pt(14)

    # ---------------- 目录 ----------------
    toc = prs.slides[1]
    items = [(6.27, '研究背景与问题'), (7.48, '系统架构与评估设计'),
             (6.27, '关键技术实现'), (7.48, '实验结果与分析'),
             (6.27, '总结与展望')]
    # 按 y 排序后依次改文字
    cat_shapes = [sh for sh in toc.shapes
                  if sh.has_text_frame and sh.text_frame.text.strip() in
                  ('绪论背景', '研究思路', '关键技术难点', '研究成果', '论文总结')]
    cat_shapes.sort(key=lambda s: (s.top, s.left))
    toc_titles = ['研究背景与问题', '系统架构与评估设计', '关键技术实现',
                  '实验结果与分析', '总结与展望']
    for sh, text in zip(cat_shapes, toc_titles):
        set_text(sh, text)

    # ---------------- 章节过渡页 ----------------
    for idx, (part, cn, en) in DIVIDERS.items():
        slide = prs.slides[idx]
        for sh in slide.shapes:
            if not sh.has_text_frame:
                continue
            t = sh.text_frame.text.strip()
            if t.startswith('PART'):
                set_text(sh, part)
            elif t == '绪   论':
                set_text(sh, cn)
                for r in sh.text_frame.paragraphs[0].runs:
                    r.font.size = Pt(30)
            elif t == '绪论背景':
                set_text(sh, '')
            elif 'THEORY OF MOOD' in t:
                set_text(sh, en)
            elif '四川师范大学' in t:
                set_text(sh, '西安建筑科技大学 / 课程作业汇报')
        cleanup_labels(slide.shapes)

    # ---------------- 致谢页 ----------------
    thanks = prs.slides[26]
    for sh in thanks.shapes:
        if sh.has_text_frame and '感谢各位专家老师' in sh.text_frame.text:
            set_text(sh, '感谢各位老师批评指正')
    for sh in thanks.shapes:
        if not sh.has_text_frame:
            continue
        t = sh.text_frame.text.strip()
        if '西安建筑科技大学答辩模版' in t:
            set_text(sh, '西安建筑科技大学')
            for r in sh.text_frame.paragraphs[0].runs:
                r.font.size = Pt(14)
        elif t.startswith('答辩人') or t.startswith('姓名'):
            set_text(sh, '姓名：')
            for r in sh.text_frame.paragraphs[0].runs:
                r.font.size = Pt(16)
        elif t.startswith('指导老师'):
            set_text(sh, '指导教师：')
            for r in sh.text_frame.paragraphs[0].runs:
                r.font.size = Pt(16)

    # ---------------- 内容页（复制模板第 4 页） ----------------
    template_slide = prs.slides[3]
    new_slides = []
    for _ in ALL_CONTENT:
        new_slides.append(duplicate_slide(prs, template_slide))

    for slide, (sec, title, sub, bullets, note) in zip(new_slides, ALL_CONTENT):
        set_nav(slide, sec)
        cleanup_labels(slide.shapes)

        # 标题：加宽并固定字号，避免长标题换行
        title_shape = find_shape(slide, '单击此处添加标题')
        if title_shape:
            set_text(title_shape, title)
            title_shape.width = Inches(6.6)
            for r in title_shape.text_frame.paragraphs[0].runs:
                r.font.size = Pt(24)

        # 小节标题（色块里的文字）
        sub_shape = find_shape(slide, '研究背景概述') or find_shape(slide, 'Lorem', contains=True)
        holder = None
        for sh in slide.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip() == '研究背景概述':
                holder = sh
        if holder:
            set_text(holder, sub)

        # 正文
        body = None
        for sh in slide.shapes:
            if sh.has_text_frame and 'Lorem ipsum' in sh.text_frame.text:
                body = sh
        if bullets and body is not None:
            body_size = 16 if title in ('项目背景与目标', '相对原项目的优化', 'v1→v8 版本演进', '小组分工') else 18
            body_space = 10 if title == '小组分工' else 12
            body_top = Inches(3.14) if title == '小组分工' else Inches(3.05)
            body_height = Inches(3.45) if title == '小组分工' else Inches(3.7)
            set_bullets(body, bullets, size=body_size, space_after=body_space,
                        top=body_top, height=body_height)
            if title == '小组分工':
                for para in body.text_frame.paragraphs:
                    para.line_spacing = 1.15
            body.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        elif body is not None and not bullets:
            body._element.getparent().remove(body._element)

        # 背景页底部标注基座项目地址
        if title == '项目背景与目标':
            addr = slide.shapes.add_textbox(Inches(1.15), Inches(6.78), Inches(11.0), Inches(0.32))
            addr.text_frame.word_wrap = True
            rr = addr.text_frame.paragraphs[0].add_run()
            rr.text = ('项目地址：https://github.com/emre-kocyigit/'
                       'phishing-website-detection-content-based')
            rr.font.size = Pt(11)

        # 对比图
        if title.startswith('原版与当前版本'):
            body = None
            for sh in slide.shapes:
                if sh.has_text_frame and 'Lorem ipsum' in sh.text_frame.text:
                    body = sh
            if body is not None:
                body._element.getparent().remove(body._element)
            slide.shapes.add_picture(CHART, Inches(1.35), Inches(2.95),
                                     width=Inches(9.6))

        slide.notes_slide.notes_text_frame.text = note or ''

    # ---------------- 删除多余的原内容页，重排 ----------------
    sld_id_lst = prs.slides._sldIdLst
    all_ids = list(sld_id_lst)
    new_ids = all_ids[-len(ALL_CONTENT):]

    fixed = {orig_ids[i] for i in (0, 1, 2, 3, 8, 10, 12, 23, 26)}
    for el in all_ids:
        if el not in fixed and el not in new_ids:
            sld_id_lst.remove(el)

    ordered = [orig_ids[0], orig_ids[1]]
    pos = 0
    dividers = [2, 8, 10, 12, 23]
    for sec, count in enumerate(SECTION_COUNTS):
        ordered.append(orig_ids[dividers[sec]])
        ordered.extend(new_ids[pos:pos + count])
        pos += count
    ordered.append(orig_ids[26])
    reorder(prs, ordered)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    prs.save(OUT)
    print('已生成：', OUT, '| 页数：', len(prs.slides))


if __name__ == '__main__':
    main()
