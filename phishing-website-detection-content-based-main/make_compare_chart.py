"""生成 v1 vs v8 对比图（F1/召回率/精确率 + 漏报/误报），输出 PNG。

用法：.venv/bin/python make_compare_chart.py
输出：docs/图_v1_v8对比.png
"""

import os

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import font_manager

import config

for _f in ('Noto Sans CJK SC', 'WenQuanYi Zen Hei', 'SimHei', 'Droid Sans Fallback'):
    if any(x.name == _f for x in font_manager.fontManager.ttflist):
        matplotlib.rcParams['font.sans-serif'] = [_f]
        break
matplotlib.rcParams['axes.unicode_minus'] = False
matplotlib.rcParams.update({
    'font.size': 11.5,
    'axes.titlesize': 14,
    'axes.labelsize': 12,
    'xtick.labelsize': 12,
    'ytick.labelsize': 11,
    'legend.fontsize': 12,
})

CSV = os.path.join(config.BASE_DIR, 'results', 'compare_v1_v8.csv')
OUT = os.path.join(config.BASE_DIR, 'docs', '图_v1_v8对比.png')

df = pd.read_csv(CSV).set_index('版本')
v1 = df.loc['V1 原版(0.5 阈值)']
v8 = df.loc['V8 当前(校准 0.5)']

fig, axes = plt.subplots(1, 2, figsize=(12, 5.0), gridspec_kw={'width_ratios': [1.35, 1]},
                         layout='constrained')

# ---- 左：F1 / 召回 / 精确率 ----
metrics = ['F1', '召回率', '精确率']
x = np.arange(len(metrics))
w = 0.36
ax = axes[0]
b1 = ax.bar(x - w / 2, [v1[m] for m in metrics], w, label='v1 原版', color='#9aa5b1')
b2 = ax.bar(x + w / 2, [v8[m] for m in metrics], w, label='v8 当前', color='#2f7ed8')
for bars in (b1, b2):
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.006,
                f'{b.get_height():.4f}', ha='center', va='bottom', fontsize=11)
ax.set_xticks(x, metrics)
ax.set_ylim(0.85, 1.02)
ax.set_ylabel('分数')
ax.set_title('检测质量（同一测试集，按域名分组，零重叠）')
ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.10),
          ncol=2, frameon=False, fontsize=10)
ax.grid(axis='y', alpha=0.25)

# ---- 右：漏报 / 误报 ----
ax = axes[1]
labels = ['漏报 FN', '误报 FP']
x2 = np.arange(len(labels))
b1 = ax.bar(x2 - w / 2, [v1['FN'], v1['FP']], w, label='v1 原版', color='#9aa5b1')
b2 = ax.bar(x2 + w / 2, [v8['FN'], v8['FP']], w, label='v8 当前', color='#2f7ed8')
for bars in (b1, b2):
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 2,
                f'{int(b.get_height())}', ha='center', va='bottom', fontsize=12)
ax.set_xticks(x2, labels)
ax.set_ylabel('数量（个）')
ax.set_title('错误数量：漏报减少约 76%')
ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.10),
          ncol=2, frameon=False)
ax.grid(axis='y', alpha=0.25)

fig.suptitle('钓鱼网站检测：v1 原版 vs v8 当前版本（测试集 5,657 行 / 3,258 个域名）',
             fontsize=16)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
fig.savefig(OUT, dpi=200)
print('已保存:', OUT)
