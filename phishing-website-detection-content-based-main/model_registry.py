"""模型注册表与上线审批门禁。

流程
----
1. `register(meta, metrics)`：训练完成后登记为 candidate（候选）；
2. `promote(version)`：门禁检查（最低 F1、最高误报率、指标齐全）通过后置为 active，
   同时把旧的 active 归档；
3. `active_version()`：推理端/部署脚本读取当前生效版本。

门禁阈值可通过 `GatePolicy` 调整；默认要求 F1 ≥ 0.95 且误报率 ≤ 0.02。
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REGISTRY_PATH = os.path.join(BASE_DIR, "artifacts", "registry.json")


@dataclass
class GatePolicy:
    min_f1: float = 0.95
    max_fpr: float = 0.02
    require_metrics: tuple = ("test_f1@thr", "test_precision", "test_recall", "test_pr_auc")


def _load(path):
    if not os.path.exists(path):
        return {"models": []}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save(data, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def register(version, metrics, meta=None, path=REGISTRY_PATH):
    data = _load(path)
    entry = {
        "version": version,
        "status": "candidate",
        "created_at": time.time(),
        "metrics": metrics or {},
        "meta": meta or {},
    }
    data["models"] = [m for m in data["models"] if m["version"] != version] + [entry]
    _save(data, path)
    return entry


def active_version(path=REGISTRY_PATH):
    for m in _load(path)["models"]:
        if m["status"] == "active":
            return m["version"]
    return None


def check_gate(entry, policy: GatePolicy | None = None):
    """返回 (是否通过, 失败原因列表)。"""
    policy = policy or GatePolicy()
    metrics = entry.get("metrics", {})
    problems = []
    missing = [k for k in policy.require_metrics if k not in metrics]
    if missing:
        problems.append(f"缺少指标：{missing}")
    f1 = metrics.get("test_f1@thr")
    if f1 is None or f1 < policy.min_f1:
        problems.append(f"F1 不足：{f1} < {policy.min_f1}")
    fpr = metrics.get("false_positive_rate")
    if fpr is not None and fpr > policy.max_fpr:
        problems.append(f"误报率过高：{fpr} > {policy.max_fpr}")
    return (not problems), problems


def promote(version, policy: GatePolicy | None = None, path=REGISTRY_PATH):
    data = _load(path)
    target = next((m for m in data["models"] if m["version"] == version), None)
    if target is None:
        raise KeyError(f"未注册的版本：{version}")
    ok, problems = check_gate(target, policy)
    if not ok:
        raise PermissionError("未通过上线门禁：" + "；".join(problems))
    for m in data["models"]:
        if m["status"] == "active":
            m["status"] = "archived"
    target["status"] = "active"
    target["promoted_at"] = time.time()
    _save(data, path)
    return target


def list_versions(path=REGISTRY_PATH):
    return _load(path)["models"]
