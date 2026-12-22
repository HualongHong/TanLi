"""执行分发稳健性单元测试：输入缺失结构化错误、产物暂存硬链接/回退、失败记录落盘。"""
from __future__ import annotations

import json
from pathlib import Path

from tanli_preset_runner import plugin_base
from tanli_preset_runner.plugin_base import BasePlugin, run_plugin

RUNNER_ROOT = Path(__file__).resolve().parents[1]


class _NoopPlugin(BasePlugin):
    plugin_id = "test.noop"
    requires_qiime = False

    def execute(self, ctx):
        return {"status": "succeeded", "exit_code": 0, "outputs": []}


class _ArtifactPlugin(BasePlugin):
    plugin_id = "test.artifact"
    requires_qiime = False

    def execute(self, ctx):
        src = ctx.work_dir / "result.csv"
        src.write_text("col\n1\n", encoding="utf-8")
        ctx.record_artifact(str(src), "result")
        return {"status": "succeeded", "exit_code": 0}


def _plan(run_id: str, inputs: dict | None = None, input_hashes: dict | None = None) -> dict:
    return {
        "schema_version": "run-plan/v1",
        "preset_id": "test.noop",
        "preset_version": "0.1.0",
        "plan_id": f"plan_{run_id}",
        "run_id": f"run_{run_id}",
        "inputs": inputs or {},
        "input_hashes": input_hashes or {},
        "parameters": {},
        "resolved_params": {},
        "plan_sha256": "a" * 64,
    }


def test_missing_input_is_structured_error_not_type_name(tmp_path, runner_cfg):
    out_dir = tmp_path / "out_missing"
    missing = str(tmp_path / "gone.csv")
    rr = run_plugin(_NoopPlugin(), _plan("missing", {"data": missing}, {"data": "0" * 64}),
                    out_dir, runner_cfg, RUNNER_ROOT)
    assert rr["status"] == "failed"
    assert rr["exit_code"] == 2
    assert rr["error"]["code"] == "INPUT_MISSING_AT_RUN"
    assert "data" in str(rr["error"]["details"])
    # 机器可读失败记录与 manifest 必须落盘（schema 防护不得阻断写盘）
    assert (out_dir / "run-result.json").is_file()
    assert (out_dir / "run-manifest.json").is_file()
    on_disk = json.loads((out_dir / "run-result.json").read_text(encoding="utf-8"))
    assert on_disk["error"]["code"] == "INPUT_MISSING_AT_RUN"


def test_staging_hardlinks_same_filesystem(tmp_path, runner_cfg):
    out_dir = tmp_path / "out_hardlink"
    rr = run_plugin(_ArtifactPlugin(), _plan("hardlink"), out_dir, runner_cfg, RUNNER_ROOT)
    assert rr["status"] == "succeeded" and rr["exit_code"] == 0
    staged = out_dir / rr["outputs"][0]["path"]
    src = out_dir / "work" / "result.csv"
    assert staged.is_file()
    # 同分区硬链接：inode 相同且内容一致
    assert staged.stat().st_ino == src.stat().st_ino
    assert staged.read_text(encoding="utf-8") == src.read_text(encoding="utf-8")
    assert rr["outputs"][0]["sha256"]


def test_staging_copy_fallback_when_link_unavailable(tmp_path, runner_cfg, monkeypatch):
    def _boom(*args, **kwargs):
        raise OSError(18, "Invalid cross-device link")

    monkeypatch.setattr(plugin_base.os, "link", _boom)
    out_dir = tmp_path / "out_copyfb"
    rr = run_plugin(_ArtifactPlugin(), _plan("copyfb"), out_dir, runner_cfg, RUNNER_ROOT)
    assert rr["status"] == "succeeded" and rr["exit_code"] == 0
    staged = out_dir / rr["outputs"][0]["path"]
    assert staged.read_text(encoding="utf-8") == "col\n1\n"


def test_dir_input_hash_matches_sequential_reference(tmp_path):
    # runner 侧目录 input_hashes 必须与技能侧 fingerprint.hash_input_path 逐字节一致
    import hashlib

    from tanli_preset_runner.common import canonical_sha256, hash_input_path

    root = tmp_path / "indir"
    (root / "nested").mkdir(parents=True)
    payloads = {
        "x.fastq.gz": b"\x1f\x8b" + bytes(range(256)) * 8,
        "nested/y.csv": b"a,b\n",
        ".env": b"SECRET=1\n",
    }
    for rel, data in payloads.items():
        (root / rel).write_bytes(data)
    (root / "z.csv").symlink_to(root / "nested" / "y.csv")

    got = hash_input_path(root)
    files = []
    for rel in sorted(("x.fastq.gz", "nested/y.csv")):
        p = root / rel
        files.append({"path": rel, "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                      "size_bytes": p.stat().st_size, "role": "raw" if rel.endswith(".gz") else "metadata"})
    assert got == canonical_sha256(files)
