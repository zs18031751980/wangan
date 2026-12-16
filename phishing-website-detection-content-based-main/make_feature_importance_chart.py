"""生成特征重要性对比图（用于成员2的特征工程报告）。"""

import os

import joblib
import matplotlib
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.patches import Patch

import config
from url_features import URL_FEATURE_NAMES

for _f in ('Noto Sans CJK SC', 'WenQuanYi Zen Hei', 'SimHei', 'Droid Sans Fallback'):
    if any(x.name == _f for x in font_manager.fontManager.ttflist):
        matplotlib.rcParams['font.sans-serif'] = [_f]
        break
matplotlib.rcParams['axes.unicode_minus'] = False
matplotlib.rcParams.update({'font.size': 11, 'axes.titlesize': 14,
                            'axes.labelsize': 12, 'xtick.labelsize': 11,
                            'ytick.labelsize': 11, 'legend.fontsize': 11})

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'docs', '图_特征重要性.png')

bundle = joblib.load(config.MODEL_FILE)
rf = bundle['models']['RF']
names = bundle['feature_names']
imp = dict(zip(names, rf.feature_importances_))

top = sorted(imp.items(), key=lambda kv: -kv[1])[:18]
top = top[::-1]                      # 从上到下按重要性降序
labels = [k for k, _ in top]
values = [v for _, v in top]
is_url = [k in URL_FEATURE_NAMES for k in labels]
colors = ['#2f7ed8' if u else '#9aa5b1' for u in is_url]

fig, ax = plt.subplots(figsize=(11, 6.2))
bars = ax.barh(labels, values, color=colors, height=0.72)
for b, v in zip(bars, values):
    ax.text(v + 0.003, b.get_y() + b.get_height() / 2, f'{v:.3f}',
            va='center', fontsize=10)
ax.set_xlabel('随机森林特征重要性')
ax.set_title('随机森林特征重要性 Top 18（URL 特征占合计 0.758，内容特征占 0.242）')
ax.set_xlim(0, max(values) * 1.16)
ax.grid(axis='x', alpha=0.25)
ax.legend(handles=[Patch(facecolor='#2f7ed8', label='URL / 域名特征'),
                   Patch(facecolor='#9aa5b1', label='内容特征')],
          loc='lower right')
plt.tight_layout()
fig.savefig(OUT, dpi=200, bbox_inches='tight')
print('已保存:', OUT)
