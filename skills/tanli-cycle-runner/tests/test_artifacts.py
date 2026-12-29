"""artifacts 单元测试：登记、对账、run manifest、canonical 治理、未登记扫描。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from artifacts import (build_artifact, build_run_manifest, check_canonical,  # noqa: E402
                       hash_file, scan_unregistered_scripts, verify_artifact)


def test_build_artifact_computes_hash_and_validates(tmp_path):
    (tmp_path / "t.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    rec = build_artifact(artifact_id="A-1", round_id=5, path="t.csv", type="table",
                         evidence_level="computed", root=tmp_path)
    assert rec["sha256"] == hash_file(tmp_path / "t.csv")
    assert rec["bytes"] == 8
    with pytest.raises(ValueError):
        build_artifact(artifact_id="A-2", round_id=5, path="t.csv", type="weird",
                       evidence_level="computed", root=tmp_path)
    with pytest.raises(ValueError):
        build_artifact(artifact_id="A-3", round_id=5, path="t.csv", type="table",
                       evidence_level="VeryStrong", root=tmp_path)


def test_verify_artifact_detects_missing_and_mismatch(tmp_path):
    (tmp_path / "t.csv").write_text("a\n", encoding="utf-8")
    rec = build_artifact(artifact_id="A-1", round_id=5, path="t.csv", type="table",
                         evidence_level="computed", root=tmp_path)
    assert verify_artifact(rec, tmp_path) == []
    (tmp_path / "t.csv").write_text("changed\n", encoding="utf-8")
    assert any("sha256-mismatch" in p for p in verify_artifact(rec, tmp_path))
    rec2 = build_artifact(artifact_id="A-2", round_id=5, path="nope.csv", type="table",
                          evidence_level="computed")
    assert verify_artifact(rec2, tmp_path) == ["missing-file:nope.csv"]


def test_run_manifest_requires_command_and_hashes_io(tmp_path):
    (tmp_path / "s.py").write_text("print(1)\n", encoding="utf-8")
    (tmp_path / "in.csv").write_text("x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        build_run_manifest(script_path="s.py", command=[], cwd=str(tmp_path), root=tmp_path)
    m = build_run_manifest(script_path="s.py", command=["python3", "s.py"],
                           cwd=str(tmp_path), seed=42,
                           env={"PYTHONHASHSEED": "0", "SECRET_KEY": "should-be-filtered-by-caller"},
                           inputs=[{"path": "in.csv"}], outputs=[{"path": "out.csv"}],
                           exit_code=0, duration_s=1.5, root=tmp_path)
    assert m["script"]["sha256"] == hash_file(tmp_path / "s.py")
    assert m["inputs"][0]["sha256"] and m["outputs"][0].get("sha256") is None  # 不存在的输出不强填
    assert m["seed"] == 42 and m["exit_code"] == 0
    assert m["command"] == ["python3", "s.py"]


def test_regression_script_version_forks_need_canonical():
    """反模式：did164/did164b、method148/148b/149 多版本无 canonical。"""
    registered = [
        {"path": "cache/did164.py"},
        {"path": "cache/did164b.py"},
        {"path": "cache/method148.py"},
        {"path": "cache/method148b.py"},
    ]
    problems = check_canonical(registered)
    fams = {p["family"] for p in problems}
    assert fams == {"did", "method"}

    ok = [
        {"path": "cache/did164.py", "is_canonical": True},
        {"path": "cache/did164b.py", "is_canonical": False},
        {"path": "cache/method149.py", "is_canonical": True},
    ]
    assert check_canonical(ok) == []


def test_regression_unregistered_scripts_detected(tmp_path):
    """反模式：60 个 cache 脚本 0 登记、11 个完全无索引。"""
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    (tmp_path / "b.py").write_text("", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.py").write_text("", encoding="utf-8")
    assert scan_unregistered_scripts(tmp_path, {"a.py"}) == ["b.py", "sub/c.py"]
    assert scan_unregistered_scripts(tmp_path, {"a.py", "b.py", "sub/c.py"}) == []
