"""沙箱与反馈模块测试。"""

import feedback
from sandbox import SandboxConfig, build_command, docker_available, render_in_docker


def test_docker_command_has_resource_limits():
    cmd = build_command("https://example.com", SandboxConfig(cpus="0.5", memory="256m",
                                                             pids_limit=64))
    joined = " ".join(cmd)
    assert "--cpus=0.5" in cmd
    assert "--memory=256m" in cmd
    assert "--pids-limit=64" in cmd
    assert "--read-only" in cmd
    assert "--cap-drop=ALL" in cmd
    assert "--security-opt=no-new-privileges" in cmd
    assert "--user=1000:1000" in cmd
    assert "https://example.com" in cmd
    assert cmd[0] == "docker" and "run" in cmd


def test_docker_command_is_arg_list_not_shell():
    url = "https://example.com/?q=$(touch /tmp/pwned)"
    cmd = build_command(url)
    assert url in cmd                     # 作为独立参数传入，不经过 shell
    assert not any(ch in " ".join(cmd) for ch in [";", "|", "&&", "`"])


def test_render_falls_back_when_docker_missing(monkeypatch):
    monkeypatch.setattr("sandbox.docker_available", lambda: False)
    assert render_in_docker("https://example.com") is None


def test_feedback_flow(tmp_path):
    db = str(tmp_path / "fb.db")
    fid = feedback.add_feedback("https://a.example", predicted="low", probability=0.1,
                                user_label=1, comment="漏报", db_path=db)
    assert fid == 1
    rows = feedback.list_feedback(db_path=db)
    assert rows[0]["status"] == "pending"

    assert feedback.review(fid, "confirmed", db_path=db)
    assert feedback.stats(db_path=db)["confirmed"] == 1
    exported = feedback.export_confirmed(db_path=db)
    assert exported == [{"url": "https://a.example", "label": 1}]


def test_feedback_rejects_bad_status(tmp_path):
    db = str(tmp_path / "fb.db")
    fid = feedback.add_feedback("https://b.example", db_path=db)
    try:
        feedback.review(fid, "unknown", db_path=db)
        assert False, "应当抛出 ValueError"
    except ValueError:
        pass
