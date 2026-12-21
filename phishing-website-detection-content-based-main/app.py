import html
import json
import os

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
from matplotlib import font_manager
from matplotlib.patches import Patch

import config
from feature_spec import ALL_FEATURE_NAMES, CONTENT_FEATURE_NAMES, URL_FEATURE_NAMES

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


# --------------------------------------------------------------------------- #
# 页面样式
# --------------------------------------------------------------------------- #
PAGE_CSS = """
<style>
:root {
  --ink: #13284b;
  --muted: #657691;
  --line: #e1ebfb;
  --blue: #2568e5;
  --blue-deep: #0b3b8c;
}
html, body, [class*="css"] {
  font-family: "Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", "WenQuanYi Zen Hei", sans-serif;
}
html, body, .stApp {
  color-scheme: light;
}
.stApp {
  background:
    radial-gradient(1100px 480px at 85% -80px, rgba(95, 163, 255, .24), transparent 62%),
    linear-gradient(180deg, #edf4ff 0%, #f7faff 38%, #ffffff 100%);
}
header[data-testid="stHeader"], [data-testid="stToolbar"], footer {
  display: none !important;
}
.block-container {
  max-width: 1180px;
  padding: 1.15rem 1.4rem 3rem;
}
/* 顶部品牌栏 */
.brand-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}
.brand-left {
  display: flex;
  align-items: center;
  gap: 11px;
}
.brand-logo {
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: linear-gradient(135deg, #2f7df6, #0f4ec4);
  color: #fff;
  display: grid;
  place-items: center;
  box-shadow: 0 8px 18px rgba(31, 96, 220, .26);
}
.brand-title {
  font-size: 16px;
  font-weight: 700;
  color: var(--ink);
  line-height: 1.25;
}
.brand-sub {
  font-size: 12px;
  color: var(--muted);
  margin-top: 2px;
}
.brand-pill {
  padding: 7px 14px;
  border-radius: 999px;
  color: #2463d8;
  background: #e8f1ff;
  border: 1px solid #d3e3ff;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
/* 顶部主视觉 */
.hero {
  position: relative;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 34px 42px 76px;
  border-radius: 24px;
  color: #fff;
  background:
    radial-gradient(520px 320px at 88% 8%, rgba(115, 188, 255, .45), transparent 65%),
    linear-gradient(126deg, #071e54 0%, #0b3b8c 46%, #1f6fe8 100%);
  box-shadow: 0 22px 50px rgba(16, 63, 153, .24);
}
.hero::before, .hero::after {
  content: "";
  position: absolute;
  border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, .13);
  pointer-events: none;
}
.hero::before {
  width: 420px;
  height: 420px;
  right: -100px;
  top: -170px;
}
.hero::after {
  width: 280px;
  height: 280px;
  right: -44px;
  top: -100px;
}
.hero-text {
  position: relative;
  z-index: 1;
  max-width: 660px;
}
.hero-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 11px;
  letter-spacing: 1.4px;
  font-weight: 600;
  color: #cfe3ff;
  background: rgba(255, 255, 255, .11);
  border: 1px solid rgba(255, 255, 255, .18);
}
.hero h1 {
  margin: 14px 0 10px;
  font-size: 36px;
  line-height: 1.28;
  font-weight: 800;
  letter-spacing: .5px;
  color: #fff;
}
.hero p {
  margin: 0;
  font-size: 15px;
  color: #d5e6ff;
}
.hero-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 18px;
}
.hero-tags span {
  font-size: 12px;
  padding: 5px 11px;
  border-radius: 999px;
  color: #eaf3ff;
  background: rgba(255, 255, 255, .09);
  border: 1px solid rgba(255, 255, 255, .14);
}
.hero-art {
  position: relative;
  z-index: 1;
  width: 210px;
  height: 210px;
  flex: 0 0 auto;
  display: grid;
  place-items: center;
}
.hero-glow {
  position: absolute;
  width: 178px;
  height: 178px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(120, 190, 255, .52), rgba(47, 125, 246, .08) 68%, transparent 72%);
  filter: blur(2px);
}
.hero-ring {
  position: absolute;
  width: 178px;
  height: 178px;
  border-radius: 50%;
  border: 1px solid rgba(183, 217, 255, .36);
  transform: rotate(-24deg) scaleY(.52);
}
.hero-ring.two {
  width: 132px;
  height: 132px;
  border-color: rgba(183, 217, 255, .25);
  transform: rotate(32deg) scaleY(.5);
}
.hero-art svg {
  position: relative;
  width: 128px;
  height: 144px;
  filter: drop-shadow(0 16px 24px rgba(1, 16, 58, .35));
}
/* 网址输入卡片 */
.st-key-search-card {
  position: relative;
  z-index: 5;
  width: calc(100% - 52px) !important;
  margin: -46px 26px 0;
  padding: 15px 18px;
  background: #fff;
  border: 1px solid #e1ecff;
  border-radius: 18px;
  box-shadow: 0 18px 44px rgba(24, 78, 178, .15);
}
.st-key-search-card [data-testid="stHorizontalBlock"] {
  align-items: center;
  gap: 12px;
}
.st-key-search-card [data-testid="stTextInput"] {
  margin-bottom: 0;
}
div[data-testid="stTextInput"] div[data-baseweb="input"] {
  border-radius: 12px;
  border: 1px solid #dce8fb;
  background: #f8fbff;
  box-shadow: none;
  transition: border-color .18s ease, box-shadow .18s ease;
}
div[data-testid="stTextInput"] div[data-baseweb="input"]:focus-within {
  border-color: #3b82f6;
  box-shadow: 0 0 0 3px rgba(59, 130, 246, .14);
  background: #fff;
}
div[data-testid="stTextInput"] input {
  padding: .68rem .9rem;
  font-size: 15px;
  color: #183153;
}
/* 按钮 */
.stButton > button, .stDownloadButton > button {
  border-radius: 12px;
  font-weight: 600;
  transition: all .18s ease;
}
.stButton > button {
  min-height: 48px;
  padding: .62rem 1.35rem;
  color: #fff !important;
  border: none !important;
  background: linear-gradient(135deg, #3384fb 0%, #1458d6 100%) !important;
  box-shadow: 0 10px 22px rgba(35, 102, 228, .28);
  white-space: nowrap;
}
.stButton > button:hover {
  transform: translateY(-1px);
  color: #fff !important;
  background: linear-gradient(135deg, #4a93ff 0%, #1a63e3 100%) !important;
  box-shadow: 0 12px 26px rgba(35, 102, 228, .36);
}
.stButton > button:focus {
  box-shadow: 0 0 0 3px rgba(47, 125, 246, .22), 0 10px 22px rgba(35, 102, 228, .28) !important;
}
.stDownloadButton > button {
  padding: .5rem 1rem;
  color: #1d5fd6 !important;
  border: 1px solid #cfe0ff !important;
  background: #f4f8ff !important;
}
.stDownloadButton > button:hover {
  border-color: #8fb8ff !important;
  background: #eaf2ff !important;
  color: #0f4ec4 !important;
}
/* 四步流程 */
.steps-card {
  display: flex;
  align-items: center;
  gap: 16px;
  margin: 18px 0 22px;
  padding: 16px 28px;
  background: rgba(255, 255, 255, .86);
  border: 1px solid #e2edff;
  border-radius: 16px;
  box-shadow: 0 8px 24px rgba(31, 82, 165, .05);
  backdrop-filter: blur(8px);
}
.step {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: 0 0 auto;
}
.step-ico {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  color: #2568e5;
  background: #edf4ff;
  border: 1px solid #d7e6ff;
}
.step-ico svg {
  width: 20px;
  height: 20px;
}
.step span {
  font-size: 14px;
  font-weight: 600;
  color: #24406b;
  white-space: nowrap;
}
.step-line {
  position: relative;
  flex: 1 1 20px;
  height: 2px;
  min-width: 18px;
  background: linear-gradient(90deg, #cfe1ff, #92baff);
}
.step-line::after {
  content: "";
  position: absolute;
  right: -1px;
  top: -3px;
  width: 7px;
  height: 7px;
  border-top: 2px solid #8fb6ff;
  border-right: 2px solid #8fb6ff;
  transform: rotate(45deg);
}
/* 检测结果卡片 */
.result-card {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 22px;
  padding: 24px 28px;
  background: #fff;
  border: 1px solid #e1ecff;
  border-radius: 20px;
  box-shadow: 0 14px 38px rgba(31, 82, 165, .09);
  margin-bottom: 14px;
}
.result-main {
  display: flex;
  align-items: center;
  gap: 18px;
  flex: 1 1 310px;
  min-width: 260px;
}
.result-icon {
  width: 82px;
  height: 82px;
  flex: 0 0 auto;
  border-radius: 24px;
  display: grid;
  place-items: center;
}
.result-icon svg {
  width: 44px;
  height: 44px;
}
.result-kicker {
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 1px;
  color: #8a99b2;
  margin-bottom: 3px;
}
.result-level {
  font-size: 27px;
  font-weight: 800;
  line-height: 1.2;
  letter-spacing: .3px;
}
.result-desc {
  margin-top: 5px;
  font-size: 13px;
  color: #667792;
  line-height: 1.5;
}
.result-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(112px, 1fr));
  gap: 10px;
  flex: 2.2 1 520px;
}
.result-stat {
  padding: 12px 14px;
  border-radius: 14px;
  background: #f6f9ff;
  border: 1px solid #e8f0ff;
}
.result-stat span {
  display: block;
  margin-bottom: 5px;
  font-size: 12px;
  color: #7a8aa4;
  white-space: nowrap;
}
.result-stat strong {
  font-size: 17px;
  font-weight: 700;
  color: #183153;
  line-height: 1.35;
}
.result-card.high { border-color: #fbd5d5; }
.result-card.low { border-color: #c9f1df; }
.result-card.uncertain { border-color: #fde3b0; }
.empty-result {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 22px 26px;
  margin-bottom: 14px;
  background: rgba(255, 255, 255, .78);
  border: 1px dashed #cbdcfb;
  border-radius: 20px;
}
.empty-icon {
  width: 58px;
  height: 58px;
  flex: 0 0 auto;
  border-radius: 18px;
  display: grid;
  place-items: center;
  color: #4c83e8;
  background: #edf4ff;
}
.empty-icon svg { width: 30px; height: 30px; }
.empty-result b {
  display: block;
  margin-bottom: 4px;
  font-size: 16px;
  color: #24406b;
}
.empty-result span {
  font-size: 13px;
  color: #6f7f99;
}
/* 结果区的提示与进度条 */
div[data-testid="stAlert"] {
  border-radius: 14px;
  border: none;
  box-shadow: 0 6px 18px rgba(31, 82, 165, .05);
}
[data-testid="stProgress"] [role="progressbar"] > div {
  background: linear-gradient(90deg, #2f7df6, #5ca9ff) !important;
}
[data-testid="stProgress"] {
  margin-bottom: 12px;
}
.block-label {
  margin: 16px 0 8px;
  font-size: 14px;
  font-weight: 700;
  color: #24406b;
}
.reason-item {
  margin: 5px 0;
  padding: 9px 13px;
  border-radius: 10px;
  background: #fff8f8;
  border: 1px solid #fee2e2;
  color: #7f2b2b;
  font-size: 13px;
}
/* 项目详情与展开面板 */
div[data-testid="stExpander"] {
  margin-bottom: 12px;
  background: #fff;
  border: 1px solid #e2ecff;
  border-radius: 16px;
  box-shadow: 0 8px 24px rgba(31, 82, 165, .05);
  overflow: hidden;
}
div[data-testid="stExpander"] summary {
  padding: 13px 18px;
  font-weight: 600;
  color: #24406b;
}
div[data-testid="stExpander"] summary:hover {
  background: #f6f9ff;
}
div[data-testid="stExpander"] [data-testid="stExpanderDetails"] {
  border-top: 1px solid #edf3ff;
  padding-top: 6px;
}
div[data-testid="stExpander"] h3 {
  font-size: 17px;
  color: #1b3763;
  margin-top: 16px;
}
/* 固定浅色主题下的正文颜色，避免系统深色模式下浅色字叠在白色面板上 */
div[data-testid="stExpander"] p,
div[data-testid="stExpander"] label,
div[data-testid="stExpander"] li,
div[data-testid="stExpander"] h3,
div[data-testid="stExpander"] summary,
div[data-testid="stExpander"] [data-testid="stMarkdownContainer"] {
  color: #24406b !important;
}
div[data-testid="stExpander"] [data-testid="stCaptionContainer"],
div[data-testid="stExpander"] [data-testid="stCaptionContainer"] p {
  color: #7b8aa3 !important;
}
div[data-testid="stDataFrame"] {
  border: 1px solid #e6eeff;
  border-radius: 12px;
  overflow: hidden;
}
div[data-testid="stCaptionContainer"] {
  color: #8190a8;
}
/* 全部特征：有无与当前值 */
.feat-group-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 12px 0 8px;
  font-size: 13px;
  font-weight: 700;
  color: #24406b;
}
.feat-group-title.muted {
  margin-top: 16px;
  color: #7b8aa3;
}
.feat-count {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  color: #2463d8;
  background: #eaf2ff;
}
.feat-group-title.muted .feat-count {
  color: #74849d;
  background: #f0f3f8;
}
.feat-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}
.feat-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border-radius: 999px;
  border: 1px solid #d6e4ff;
  background: #f2f7ff;
  color: #1f4fae;
  font-size: 12px;
  line-height: 1.35;
}
.feat-chip em {
  font-style: normal;
  font-size: 11px;
  color: #5f7fc0;
}
.feat-chip.off {
  border-color: #e6edf7;
  background: #f7f9fc;
  color: #93a1b5;
}
.footer-note {
  margin-top: 26px;
  text-align: center;
  font-size: 12px;
  color: #97a5bb;
}
@media (max-width: 900px) {
  .hero { padding: 28px 24px 68px; }
  .hero h1 { font-size: 28px; }
  .hero-art { width: 130px; height: 130px; }
  .hero-art svg { width: 86px; height: 96px; }
  .st-key-search-card { width: calc(100% - 20px) !important; margin: -42px 10px 0; }
  .steps-card { flex-wrap: wrap; gap: 10px; padding: 14px 16px; }
  .step-line { display: none; }
  .result-grid { grid-template-columns: repeat(2, minmax(120px, 1fr)); }
}
</style>
"""


def shield_svg(mark: str = 'check', gradient: bool = True) -> str:
    if mark == 'alert':
        inner = ('<path d="M50 33 L50 58" stroke="#fff" stroke-width="9" '
                 'stroke-linecap="round"/>'
                 '<circle cx="50" cy="74" r="5.5" fill="#fff"/>')
    else:
        inner = ('<path d="M32 51 L45 64 L69 37" fill="none" stroke="#fff" '
                 'stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>')
    if gradient:
        fill = 'url(#shieldGrad)'
        defs = ('<defs><linearGradient id="shieldGrad" x1="10" y1="6" x2="90" y2="108" '
                'gradientUnits="userSpaceOnUse">'
                '<stop stop-color="#8fc8ff"/><stop offset="1" stop-color="#2a72f0"/>'
                '</linearGradient></defs>')
        stroke = 'rgba(255,255,255,.55)'
    else:
        fill = 'currentColor'
        defs = ''
        stroke = 'rgba(255,255,255,.45)'
    return (
        '<svg viewBox="0 0 100 112" fill="none" xmlns="http://www.w3.org/2000/svg">'
        f'{defs}'
        f'<path d="M50 5 L91 21 V56 C91 81 74 99 50 108 C26 99 9 81 9 56 V21 Z" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="3"/>'
        f'{inner}</svg>'
    )


STEP_ICONS = {
    'globe': ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
              'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
              '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/>'
              '<path d="M12 3c2.6 2.5 4 5.5 4 9s-1.4 6.5-4 9c-2.6-2.5-4-5.5-4-9s1.4-6.5 4-9z"/></svg>'),
    'bars': ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
             'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
             '<path d="M4 20V10"/><path d="M10 20V4"/><path d="M16 20v-7"/>'
             '<path d="M22 20H2"/></svg>'),
    'chip': ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
             'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
             '<rect x="6" y="6" width="12" height="12" rx="2"/>'
             '<path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>'
             '<rect x="9.5" y="9.5" width="5" height="5" rx="1"/></svg>'),
    'shield': ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
               'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
               '<path d="M12 3l7 3v5c0 4.5-2.8 7.8-7 10-4.2-2.2-7-5.5-7-10V6l7-3z"/>'
               '<path d="M9 12l2.2 2.2L15.5 10"/></svg>'),
}


def steps_html() -> str:
    labels = [('globe', '网页抓取'), ('bars', '特征提取'),
              ('chip', '模型预测'), ('shield', '风险评估')]
    items = []
    for idx, (icon, label) in enumerate(labels):
        if idx:
            items.append('<div class="step-line"></div>')
        items.append(
            f'<div class="step"><div class="step-ico">{STEP_ICONS[icon]}</div>'
            f'<span>{label}</span></div>')
    return '<div class="steps-card">' + ''.join(items) + '</div>'


def format_feature_value(value) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if num == 0:
        return "0"
    if num.is_integer() and abs(num) < 1e15:
        return str(int(num))
    return f"{num:.4f}".rstrip("0").rstrip(".")


def feature_presence_html(feature_values) -> str:
    """渲染 67 维特征的“有 / 无”分组摘要。"""
    present = []
    absent = []
    for name in ALL_FEATURE_NAMES:
        if name not in feature_values:
            continue
        value = feature_values[name]
        text = format_feature_value(value)
        if float(value) != 0:
            present.append((name, text))
        else:
            absent.append((name, text))

    def _chips(items, cls):
        return ''.join(
            f'<span class="feat-chip {cls}">{html.escape(name)}<em>{html.escape(text)}</em></span>'
            for name, text in items
        )

    return (
        f'<div class="feat-group-title">检测到的特征（有）'
        f'<span class="feat-count">{len(present)} 项</span></div>'
        f'<div class="feat-wrap">{_chips(present, "on")}</div>'
        f'<div class="feat-group-title muted">未检测到的特征（无）'
        f'<span class="feat-count">{len(absent)} 项</span></div>'
        f'<div class="feat-wrap">{_chips(absent, "off")}</div>'
    )


def make_model_chart(rows) -> plt.Figure | None:
    """各模型原始分数、校准概率与判定阈值对比图。"""
    if not rows:
        return None
    df = pd.DataFrame(rows)
    models = df['模型'].astype(str).tolist()
    raw = df['原始分数'].astype(float).tolist()
    cal = df['校准概率(%)'].astype(float).tolist()
    thr = df['判定阈值(%)'].astype(float).tolist()

    n = len(models)
    y = np.arange(n)
    bar_h = 0.32
    fig, ax = plt.subplots(figsize=(8.8, max(2.8, 0.44 * n + 1.5)), dpi=240)
    fig.patch.set_alpha(0)
    raw_bars = ax.barh(y + bar_h / 2, raw, height=bar_h, color='#a9c9ff',
                       edgecolor='none', zorder=2)
    cal_bars = ax.barh(y - bar_h / 2, cal, height=bar_h, color='#2f78ef',
                       edgecolor='none', zorder=2)
    thr_dots = ax.scatter(thr, y, marker='D', s=44, color='#f59e0b',
                          edgecolor='#fff', linewidth=0.9, zorder=5)

    max_val = max(raw + cal + thr + [100.0])
    x_max = max_val + 16
    for yi, v in zip(y + bar_h / 2, raw):
        ax.text(v + 1.3, yi, f'{v:g}', va='center', ha='left',
                fontsize=7.8, color='#6d7f9c')
    for yi, v in zip(y - bar_h / 2, cal):
        ax.text(v + 1.3, yi, f'{v:g}', va='center', ha='left',
                fontsize=8.0, color='#1c55b8', fontweight='bold')

    ax.set_yticks(y)
    ax.set_yticklabels(models, fontsize=10, color='#24406b', fontweight='bold')
    ax.invert_yaxis()
    ax.set_xlim(0, x_max)
    ax.set_xticks(np.arange(0, 101, 20))
    ax.tick_params(axis='x', labelsize=8.5, colors='#7a8aa4')
    ax.tick_params(axis='y', length=0)
    ax.set_xlabel('百分比 (%)', fontsize=9, color='#7a8aa4')
    ax.grid(axis='x', color='#e6eeff', linewidth=0.9, linestyle='--')
    ax.set_axisbelow(True)
    for spine in ('top', 'right', 'left'):
        ax.spines[spine].set_visible(False)
    ax.spines['bottom'].set_color('#dbe6fb')

    ax.legend([raw_bars, cal_bars, thr_dots],
              ['原始分数 (%)', '校准概率 (%)', '判定阈值 (%)'],
              loc='upper center', bbox_to_anchor=(0.5, -0.19),
              ncol=3, frameon=False, fontsize=8.5, handlelength=1.3,
              columnspacing=1.8)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    return fig


def make_explanation_chart(explanations) -> plt.Figure | None:
    """特征贡献 Top-N 正负向条形图。"""
    if not explanations:
        return None
    names = [str(item[0]) for item in explanations]
    contrib = [float(item[1]) for item in explanations]

    n = len(names)
    y = np.arange(n)
    max_abs = max(abs(c) for c in contrib) or 0.01
    fig, ax = plt.subplots(figsize=(8.8, max(2.8, 0.44 * n + 1.5)), dpi=240)
    fig.patch.set_alpha(0)
    colors = ['#ef6b6b' if c >= 0 else '#3b82f6' for c in contrib]
    ax.barh(y, contrib, height=0.54, color=colors, edgecolor='none', zorder=2)
    ax.axvline(0, color='#b9c7dd', linewidth=0.9, zorder=1)

    for yi, c in zip(y, contrib):
        if c >= 0:
            ax.text(c + max_abs * 0.025, yi, f'{c:+.4f}', va='center',
                    ha='left', fontsize=8.2, color='#c94a4a')
        else:
            ax.text(c - max_abs * 0.025, yi, f'{c:+.4f}', va='center',
                    ha='right', fontsize=8.2, color='#2c6fd1')

    ax.set_yticks(y)
    ax.set_yticklabels(names, fontsize=9.5, color='#24406b')
    ax.invert_yaxis()
    ax.set_xlim(-max_abs * 1.45, max_abs * 1.45)
    ax.tick_params(axis='x', labelsize=8.5, colors='#7a8aa4')
    ax.tick_params(axis='y', length=0)
    ax.set_xlabel('贡献值（正 → 推高钓鱼概率，负 → 降低钓鱼概率）',
                  fontsize=9, color='#7a8aa4')
    ax.grid(axis='x', color='#e6eeff', linewidth=0.9, linestyle='--')
    ax.set_axisbelow(True)
    for spine in ('top', 'right', 'left'):
        ax.spines[spine].set_visible(False)
    ax.spines['bottom'].set_color('#dbe6fb')

    handles = [Patch(facecolor='#ef6b6b', label='推高钓鱼概率'),
               Patch(facecolor='#3b82f6', label='降低钓鱼概率')]
    ax.legend(handles=handles, loc='upper center', bbox_to_anchor=(0.5, -0.19),
              ncol=2, frameon=False, fontsize=8.5, handlelength=1.3,
              columnspacing=1.8)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    return fig


BRAND_ICON = ('<svg viewBox="0 0 24 24" width="20" height="20" fill="none" '
              'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
              'stroke-linejoin="round"><path d="M12 3l7 3v5c0 4.5-2.8 7.8-7 10'
              '-4.2-2.2-7-5.5-7-10V6l7-3z"/><path d="M9 12l2.2 2.2L15.5 10"/></svg>')

st.markdown(PAGE_CSS, unsafe_allow_html=True)

st.markdown(
    f'''
<div class="brand-bar">
  <div class="brand-left">
    <div class="brand-logo">{BRAND_ICON}</div>
    <div>
      <div class="brand-title">基于机器学习的钓鱼网站检测</div>
      <div class="brand-sub">内容特征 + URL 特征 · 机器学习检测</div>
    </div>
  </div>
  <div class="brand-pill">教学演示系统</div>
</div>
<section class="hero">
  <div class="hero-text">
    <div class="hero-badge">PHISHING WEBSITE DETECTION</div>
    <h1>基于机器学习的钓鱼网站检测</h1>
    <p>利用机器学习技术，智能识别钓鱼网站，守护您的网络安全</p>
    <div class="hero-tags">
      <span>43 个内容特征</span><span>24 个 URL 特征</span>
      <span>7 模型集成</span><span>三档风险分级</span>
    </div>
  </div>
  <div class="hero-art">
    <div class="hero-glow"></div>
    <div class="hero-ring"></div>
    <div class="hero-ring two"></div>
    {shield_svg('check')}
  </div>
</section>
'''.strip(),
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------ #
# 地址输入区
# ------------------------------------------------------------------ #
with st.container(key='search-card'):
    col_input, col_button = st.columns([8.6, 1.6], vertical_alignment='center')
    with col_input:
        url = st.text_input(
            '请输入要检测的网址',
            placeholder='请输入需要检测的网站 URL，例如：https://www.example.com',
            label_visibility='collapsed',
        )
    with col_button:
        clicked = st.button('开始检测', type='primary', width='stretch')

st.markdown(steps_html(), unsafe_allow_html=True)

# ------------------------------------------------------------------ #
# 检测区
# ------------------------------------------------------------------ #
try:
    predictor = get_predictor()
    predictor_error = None
except Exception as exc:
    predictor = None
    predictor_error = exc

fresh_result = False
if predictor_error is not None:
    st.error(f'模型加载失败：{predictor_error}')

if clicked:
    if not url.strip():
        st.warning('请先输入一个网址。')
    elif predictor is not None:
        with st.status('正在检测中……', expanded=True) as status:
            status.update(label='① 安全采集网页（校验地址、证书与响应大小）')
            result = predictor.predict(url.strip())
            if result.error:
                status.update(label=f'检测失败：{result.error}', state='error')
            else:
                status.update(label='② 提取 67 维特征并计算模型概率')
                status.update(label='③ 概率校准、规则检查与风险分级')
                status.update(label='检测完成', state='complete', expanded=False)
        st.session_state['detection_result'] = result
        fresh_result = True

result = st.session_state.get('detection_result')

if result is None:
    st.markdown(
        f'''
<div class="empty-result">
  <div class="empty-icon">{STEP_ICONS['shield']}</div>
  <div>
    <b>等待检测</b>
    <span>输入网址并点击“开始检测”，系统将依次完成网页抓取、特征提取、模型预测与风险评估。</span>
  </div>
</div>
'''.strip(),
        unsafe_allow_html=True,
    )
elif result.error:
    st.error(f'无法完成检测：{result.error}')
else:
    prob = result.probability
    basis_text = '完整特征' if result.basis == 'full' else '仅 URL 特征'
    if result.used_renderer:
        basis_text += '（已渲染）'

    risk_meta = {
        'high': {
            'title': '高风险',
            'desc': '该网站可能存在钓鱼风险，请勿输入敏感信息',
            'color': '#df3f46',
            'bg': '#fff1f1',
            'border': '#f8c9cc',
            'icon': 'alert',
        },
        'low': {
            'title': '低风险',
            'desc': '未发现明显钓鱼特征，建议核对域名后访问',
            'color': '#129a67',
            'bg': '#eafaf2',
            'border': '#b9ebd3',
            'icon': 'check',
        },
        'uncertain': {
            'title': '不确定',
            'desc': '证据不足或存在冲突，建议人工复核后再操作',
            'color': '#cf7a07',
            'bg': '#fff7e8',
            'border': '#f8dfb4',
            'icon': 'alert',
        },
    }[result.risk_level]

    card_html = f'''
<div class="result-card {result.risk_level}">
  <div class="result-main">
    <div class="result-icon" style="background:{risk_meta['bg']};color:{risk_meta['color']};border:1px solid {risk_meta['border']};">
      {shield_svg(risk_meta['icon'], gradient=False)}
    </div>
    <div>
      <div class="result-kicker">检测结果</div>
      <div class="result-level" style="color:{risk_meta['color']};">{risk_meta['title']}</div>
      <div class="result-desc">{risk_meta['desc']}</div>
    </div>
  </div>
  <div class="result-grid">
    <div class="result-stat">
      <span>钓鱼可能性（校准）</span>
      <strong style="color:{risk_meta['color']};">{prob * 100:.1f}%</strong>
    </div>
    <div class="result-stat">
      <span>网站可信度</span>
      <strong>{(1 - prob) * 100:.1f}%</strong>
    </div>
    <div class="result-stat">
      <span>判定依据</span>
      <strong>{html.escape(basis_text)}</strong>
    </div>
    <div class="result-stat">
      <span>检测耗时</span>
      <strong>{result.elapsed_ms} ms</strong>
    </div>
  </div>
</div>
'''.strip()
    st.markdown(card_html, unsafe_allow_html=True)

    st.progress(min(max(prob, 0.0), 1.0),
                text=f'校准后的钓鱼概率：{prob * 100:.1f}%')

    if result.risk_level == 'high':
        st.error(f'该网站高度可疑，钓鱼可能性约 {prob * 100:.1f}%。')
        if fresh_result:
            st.snow()
    elif result.risk_level == 'low':
        st.success(f'未发现明显钓鱼特征，钓鱼可能性约 {prob * 100:.1f}%。')
        if fresh_result:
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
        st.markdown('<div class="block-label">风险依据</div>', unsafe_allow_html=True)
        for reason in reasons:
            st.markdown(
                f'<div class="reason-item">• {html.escape(str(reason))}</div>',
                unsafe_allow_html=True,
            )

    st.info(f'安全建议：{result.advice}')

    with st.expander('各模型结果（原始分数 / 校准概率 / 阈值）', expanded=True):
        model_fig = make_model_chart(result.model_rows)
        if model_fig is not None:
            st.pyplot(model_fig, clear_figure=True)
        st.dataframe(pd.DataFrame(result.model_rows), width='stretch', hide_index=True)

    with st.expander(f'特征贡献（{"SHAP" if result.explanation_method == "shap" else "近似"}，前 8 项）', expanded=True):
        if result.explanations:
            exp_fig = make_explanation_chart(result.explanations)
            if exp_fig is not None:
                st.pyplot(exp_fig, clear_figure=True)
            exp = pd.DataFrame(
                [(n, round(c, 4), round(v, 4)) for n, c, v in result.explanations],
                columns=['特征', '贡献', '当前值'])
            st.dataframe(exp, width='stretch', hide_index=True)
            st.caption('贡献为正表示该特征推高了"钓鱼"概率，为负则相反。')
        else:
            st.write('解释不可用。')

    feature_values = getattr(result, 'feature_values', None) or {}
    with st.expander('全部特征（67 维 · 有无与当前值）', expanded=True):
        if feature_values:
            st.caption('按当前值是否非零判断：非零记为“有”，零值记为“无”。')
            st.markdown(feature_presence_html(feature_values), unsafe_allow_html=True)
            content_rows = [
                {'类别': '内容特征', '特征': name,
                 '当前值': feature_values[name],
                 '有无': '有' if float(feature_values[name]) != 0 else '无'}
                for name in CONTENT_FEATURE_NAMES if name in feature_values
            ]
            url_rows = [
                {'类别': 'URL 特征', '特征': name,
                 '当前值': feature_values[name],
                 '有无': '有' if float(feature_values[name]) != 0 else '无'}
                for name in URL_FEATURE_NAMES if name in feature_values
            ]
            feat_df = pd.DataFrame(content_rows + url_rows)
            st.dataframe(feat_df, width='stretch', hide_index=True, height=360)
        else:
            st.info('当前结果未包含逐项特征值，请重新点击“开始检测”。')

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

# ------------------------------------------------------------------ #
# 项目详情
# ------------------------------------------------------------------ #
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
    fig.patch.set_alpha(0)
    ax.pie(sizes, explode=(0.08, 0), labels=labels, shadow=False, startangle=90,
           autopct='%1.1f%%', colors=('#f07373', '#4f8ef7'),
           textprops={'color': '#334a6b', 'fontsize': 11})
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
        split = meta.get('split', {})
        st.caption(f"训练 {split.get('train_rows')} 行 / 测试 {split.get('test_rows')} 行，"
                   f"域名重叠 {split.get('overlap_domains')}；"
                   f"模型版本 {meta.get('model_version')}，特征版本 {meta.get('feature_version')}。")
    except Exception as exc:  # 元数据缺失时不影响主功能
        st.info(f'尚未找到训练元数据：{exc}')

st.markdown(
    '<div class="footer-note">教学演示系统 · 检测结果仅供学习与参考</div>',
    unsafe_allow_html=True,
)
