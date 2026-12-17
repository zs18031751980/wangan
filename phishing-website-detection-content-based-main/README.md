# 钓鱼网站检测系统（内容 + URL 特征）

基于机器学习的钓鱼网站检测：抓取网页 → 提取 43 个内容特征 + 24 个 URL 特征 →
7 个模型打分 → 概率校准与风险分级。**训练与在线推理分离**，采集经过 SSRF 防护。

> 本项目基于 GitHub 开源项目 emre-kocyigit/phishing-website-detection-content-based
> （https://github.com/emre-kocyigit/phishing-website-detection-content-based.git）二次开发，
> 在其 43 个内容特征、7 个分类器和 Streamlit 演示的基础上，增加了 URL 特征、数据增强、
> 评估修正、概率校准与解释、安全采集、接口服务与持续学习等部分，
> 详见 `docs/课程作业报告_钓鱼网站检测.docx` 与 `docs/项目优化报告_v7.md`。

## 快速开始

```bash
# 1. 环境（Python 3.13）
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. 离线训练（生成 artifacts/model.joblib）
.venv/bin/python training.py

# 3. 启动在线服务
.venv/bin/streamlit run app.py

# 4. 测试
.venv/bin/python -m pytest tests -q
```

可选组件：

```bash
# 动态页面渲染（JS 单页应用）
.venv/bin/playwright install chromium

# 实时样本评估（需要 feed_cache.txt 或网络）
.venv/bin/python evaluate_live.py --limit 200 --legit 100
```

## 目录结构

| 文件 | 职责 |
|---|---|
| `app.py` | Streamlit 界面：风险分级、依据、建议、模型明细、特征贡献 |
| `predictor.py` | 在线推理：加载模型 → 安全采集 → 特征 → 校准 → 规则 → 解释 |
| `fetcher.py` | **安全采集**：SSRF 防护、HTTPS 校验、超时/大小/重定向/类型限制 |
| `renderer.py` | 可选动态渲染（Playwright），按需启用并做资源隔离与拦截 |
| `feature_spec.py` | 特征规范：名称/顺序/维度统一（43 内容 + 24 URL = 67） |
| `features.py` / `feature_extraction.py` | 43 个内容特征（已修复 `<img>` / `<image>` 口径） |
| `url_features.py` | 24 个 URL 特征（可疑/受限顶级域、托管平台、子域熵等） |
| `risk_rules.py` | 规则层：平台托管、跨域表单、品牌词不匹配、密码框 |
| `external_signals.py` | 运行时外部信号：TLS 证书签发天数 |
| `explain.py` | 特征贡献解释（SHAP，缺失时退回近似） |
| `dataset.py` / `training.py` | 数据集构建、离线训练与独立测试集评估 |
| `artifacts/` | 模型文件与版本元数据（`model.joblib` / `model_meta.json`） |
| `tests/` | pytest 单元测试（采集安全、特征、规则、推理） |
| `evaluate_live.py` | 实时样本评估（OpenPhish feed + 近期合法站点） |
| `benchmark.py` | 历史基准脚本（分组 CV、阈值扫描、结果存档） |

## 安全设计

- **SSRF**：仅允许 http/https；拒绝用户名/口令，过滤内网/环回/链路本地/保留地址（全部被过滤时拒绝）、
  危险端口与 `.local/.internal` 等后缀；**重定向逐跳校验**；
- **TLS**：固定 `verify=True`，不再提供关闭开关；
- **资源限制**：连接/读取超时、2 MB 响应上限、最多 3 次重定向、仅接受 HTML/XML；
- **浏览器渲染**（可选）：阻断图片/字体/媒体，拦截非 http(s) 与内网请求；
- 已知限制：DNS 解析与建连之间存在 TOCTOU 窗口，生产环境建议固定 IP 或出口代理。

## 评估协议

- 按**可注册域名**分组划分独立测试集（同一站点不跨集合）；
- 阈值与概率校准只在训练集内部的 out-of-fold 预测上选择，测试集不参与任何选择；
- 指标：Precision / Recall / F1 / PR-AUC / ROC-AUC / 混淆矩阵；
- `training.py` 输出 `artifacts/training_report.csv` 与元数据，不做任何结果美化。

## 版本管理

`config.py` 中定义 `FEATURE_VERSION` / `MODEL_VERSION` / `THRESHOLD_VERSION`；
模型元数据记录版本与特征顺序，版本不匹配时 `predictor` 直接拒绝加载。

## HTTP API（服务化）

```bash
.venv/bin/uvicorn api:app --host 127.0.0.1 --port 8000

curl http://127.0.0.1:8000/health
curl -X POST http://127.0.0.1:8000/predict -H 'Content-Type: application/json' \
     -d '{"url":"https://example.com"}'
curl -X POST http://127.0.0.1:8000/scan -H 'Content-Type: application/json' \
     -d '{"url":"https://example.com"}'          # 返回 202 + task_id
curl http://127.0.0.1:8000/scan/<task_id>
curl -X POST http://127.0.0.1:8000/feedback -H 'Content-Type: application/json' \
     -d '{"url":"https://example.com","predicted":"low","user_label":1,"comment":"漏报"}'
```

服务治理（`service.py`）：

- 令牌桶限流（默认 20 req/s、突发 40，按客户端 IP）；
- 检测结果 TTL 缓存（默认 300 秒，LRU 1024）；
- 有界任务队列（默认 2 线程、队列 64），满队列返回 429；
- `/health` 返回模型版本、计数器、缓存与队列状态；
- 轮转日志 `logs/service.log`。

## 安全采集与沙箱

- 防护：SSRF（内网/环回/保留地址、危险端口、内网后缀）、逐跳重定向校验、超时、
  2 MB 上限、仅 HTML/XML、强制 TLS 校验；
- **固定 IP 建连**：直连环境先解析并过滤出公网 IP，再连该 IP，TLS 用域名做 SNI、Host 头保持域名，
  消除 DNS TOCTOU；配置代理时走代理并在文档中注明边界；
- 动态渲染默认进程内运行；具备 Docker 时可用 `sandbox.py` 的隔离模式
  （只读根、非 root、限制 CPU/内存/PID、`--cap-drop ALL`）。

## 持续学习

```bash
# 反馈入库（默认 data/feedback.db）
.venv/bin/python -c "import feedback; print(feedback.stats())"

# 人工审核后导出已确认样本
.venv/bin/python -c "import feedback; print(feedback.export_confirmed())"

# 模型注册与上线门禁（F1≥0.95、误报率≤0.02、指标齐全）
.venv/bin/python -c "import model_registry as r; print(r.list_versions())"
```

## 文档

- `调整汇总.md`：相对原项目的全部新增功能、调整与关键数字
- `docs/项目优化报告_v7.md`：v7 架构、改动清单、算法调整、测试结果、前后对比、遗留问题
- `docs/阶段三优化报告_v8.md`：固定 IP 建连、Docker 沙箱、服务治理与 API、阈值标定、持续学习
- `优化说明.md`：历史优化记录（v1–v6）
- `优化工作归档.md`：汇报素材
- `测试数据前后对照.md`：各版本指标对照
