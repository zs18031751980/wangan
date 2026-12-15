"""生成"技术路线"示意图（用于 Word 报告）。"""

import os

import matplotlib
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

for _f in ('Noto Sans CJK SC', 'WenQuanYi Zen Hei', 'SimHei', 'Droid Sans Fallback'):
    if any(x.name == _f for x in font_manager.fontManager.ttflist):
        matplotlib.rcParams['font.sans-serif'] = [_f]
        break
matplotlib.rcParams['axes.unicode_minus'] = False

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'docs', '图_技术路线.png')

C_TEXT = '#1f2d3d'
C_BLUE = '#2f7ed8'
C_GREY = '#8a94a6'
C_BOX = '#eef3fb'
C_BOX2 = '#f3efe8'

fig, ax = plt.subplots(figsize=(13, 5.8))
ax.set_xlim(0, 100)
ax.set_ylim(0, 100)
ax.axis('off')


def box(x, y, w, h, text, fc=C_BOX, ec=C_BLUE, fs=10.5, bold=False):
    p = FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0.4,rounding_size=1.6',
                       linewidth=1.2, edgecolor=ec, facecolor=fc)
    ax.add_patch(p)
    ax.text(x + w / 2, y + h / 2, text, ha='center', va='center',
            fontsize=fs, color=C_TEXT, fontweight='bold' if bold else 'normal',
            linespacing=1.4)


def arrow(x1, y1, x2, y2, style='-|>', color=C_GREY, ls='-', lw=1.4):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle=style,
                                 mutation_scale=14, color=color,
                                 linestyle=ls, linewidth=lw,
                                 shrinkA=2, shrinkB=2))


def panel(x, y, w, h, title, color):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0.5,rounding_size=2.5',
                                linewidth=1, edgecolor='none', facecolor='white', zorder=0))
    ax.text(x + w / 2, y + h - 3.6, title, ha='center', va='center', fontsize=13,
            fontweight='bold', color=color)


# ---------------- 左：离线训练 ----------------
panel(1, 4, 29, 92, '离线训练  training.py', C_BLUE)
box(3, 80, 25, 8.5, '数据集 27,803 行\n2022 原始 + 2026 补充合法样本')
box(3, 67, 25, 8.5, '67 维特征\n43 内容 + 24 URL')
box(3, 54, 25, 8.5, '按可注册域名分组划分\n训练 22,146 / 测试 5,657')
box(3, 41, 25, 8.5, '7 个模型 + 仅 URL 兜底模型\n5 折 out-of-fold')
box(3, 28, 25, 8.5, '概率校准 + 阈值/分档标定\n（只用训练集，不接触测试）')
box(3, 15, 25, 8.5, 'artifacts/model.joblib\n元数据 + 版本', fc='#e5f3e8', ec='#2e8b57')
for y in (80, 67, 54, 41, 28):
    arrow(15.5, y - 0.6, 15.5, y - 2.6)

# ---------------- 中：在线检测 ----------------
panel(33, 4, 33, 92, '在线检测  predictor.py', C_BLUE)
box(35, 80, 29, 8.5, '输入 URL')
box(35, 67, 29, 8.5, '安全采集  fetcher\nSSRF 防护 · TLS 校验 · 固定 IP 建连')
box(35, 54, 29, 8.5, '按需渲染  renderer\nPlaywright，内容不足时触发')
box(35, 41, 29, 8.5, '67 维特征（基于最终 URL）')
box(35, 28, 29, 8.5, '集成 + 概率校准\nF1 加权 logit 平均')
box(35, 15, 29, 8.5, '风险三档 + 规则 + 证书 + 解释', fc='#e5f3e8', ec='#2e8b57')
for y in (80, 67, 54, 41, 28):
    arrow(49.5, y - 0.6, 49.5, y - 2.6)

# ---------------- 右：服务与持续学习 ----------------
panel(69, 4, 30, 92, '服务与持续学习', C_GREY)
box(71, 80, 26, 8.5, 'FastAPI  /predict · /scan · /health\nStreamlit 界面', fc=C_BOX2, ec='#b08968')
box(71, 67, 26, 8.5, '限流 · 缓存 · 有界队列\n（service.py）', fc=C_BOX2, ec='#b08968')
box(71, 54, 26, 8.5, '检测结果 + 风险依据 + 建议', fc=C_BOX2, ec='#b08968')
box(71, 41, 26, 8.5, '用户反馈（误报/漏报）', fc=C_BOX2, ec='#b08968')
box(71, 28, 26, 8.5, '人工审核 → 导出确认样本', fc=C_BOX2, ec='#b08968')
box(71, 15, 26, 8.5, '重训 → 独立测试 → 门禁 → 上线', fc=C_BOX2, ec='#b08968')
for y in (80, 67, 54, 41, 28):
    arrow(84, y - 0.6, 84, y - 2.6)

# 跨栏箭头
arrow(28.5, 19, 34.5, 19)                 # artifacts → predictor
ax.text(31.5, 21.2, '加载', ha='center', fontsize=9.5, color=C_GREY)
arrow(64.5, 19, 70.5, 19)                 # predictor → service
ax.text(67.5, 21.2, '调用', ha='center', fontsize=9.5, color=C_GREY)

# 反馈回路
arrow(84, 13.2, 84, 6.5, style='-', color='#b08968', ls=(0, (4, 3)))
ax.plot([84, 15.5], [6.5, 6.5], color='#b08968', lw=1.3, ls=(0, (4, 3)))
arrow(15.5, 6.5, 15.5, 12.5, style='-|>', color='#b08968', ls=(0, (4, 3)))
ax.text(49, 4.6, '确认样本回流，定期重训（持续学习闭环）', ha='center', fontsize=10.5,
        color='#8a5a2b', bbox=dict(facecolor='white', edgecolor='none', pad=2))

plt.tight_layout()
fig.savefig(OUT, dpi=200, bbox_inches='tight')
print('已保存:', OUT)
