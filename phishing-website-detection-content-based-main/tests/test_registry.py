"""模型注册表与上线门禁测试。"""

import pytest

import model_registry as reg


def _metrics(f1=0.99, fpr=0.0):
    return {"test_f1@thr": f1, "test_precision": 0.99, "test_recall": 0.98,
            "test_pr_auc": 0.99, "false_positive_rate": fpr}


def test_register_and_promote(tmp_path):
    path = str(tmp_path / "registry.json")
    reg.register("v8.0", _metrics(), path=path)
    assert reg.active_version(path=path) is None

    entry = reg.promote("v8.0", path=path)
    assert entry["status"] == "active"
    assert reg.active_version(path=path) == "v8.0"


def test_gate_rejects_low_f1(tmp_path):
    path = str(tmp_path / "registry.json")
    reg.register("bad", _metrics(f1=0.5), path=path)
    with pytest.raises(PermissionError):
        reg.promote("bad", path=path)


def test_gate_rejects_high_fpr(tmp_path):
    path = str(tmp_path / "registry.json")
    reg.register("risky", _metrics(fpr=0.2), path=path)
    with pytest.raises(PermissionError):
        reg.promote("risky", path=path)


def test_gate_rejects_missing_metrics(tmp_path):
    path = str(tmp_path / "registry.json")
    reg.register("incomplete", {"test_f1@thr": 0.99}, path=path)
    with pytest.raises(PermissionError):
        reg.promote("incomplete", path=path)


def test_promote_archives_previous(tmp_path):
    path = str(tmp_path / "registry.json")
    reg.register("v1", _metrics(), path=path)
    reg.promote("v1", path=path)
    reg.register("v2", _metrics(f1=0.995), path=path)
    reg.promote("v2", path=path)

    statuses = {m["version"]: m["status"] for m in reg.list_versions(path=path)}
    assert statuses == {"v1": "archived", "v2": "active"}
