"""手动评测脚本离线测试：导入无副作用、无密钥不联网、dry-run 不回显私有文本。"""
import importlib
from pathlib import Path

import pytest

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
MODULE_NAMES = [
    "run_phase1", "run_phase2", "run_phase3", "run_phase4",
    "run_final", "run_end_to_end", "run_vision", "manual_common",
]


def test_modules_import_without_env_or_network(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("PAPERMIND_LLM_API_KEY", raising=False)
    for name in MODULE_NAMES:
        mod = importlib.import_module(name)
        if name.startswith("run_"):
            assert callable(mod.main)
    mc = importlib.import_module("manual_common")
    assert not hasattr(mc, "OpenAI")


def test_dry_run_all_scripts_without_key_or_private_echo(tmp_path, monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("PAPERMIND_LLM_API_KEY", raising=False)
    mc = importlib.import_module("manual_common")
    monkeypatch.setattr(mc, "load_local_env", lambda: None)

    sentinel = "PRIVATE_MANUSCRIPT_SENTINEL_DO_NOT_PRINT"
    paper = tmp_path / "paper.txt"
    paper.write_text(sentinel + " body text\n", encoding="utf-8")
    innovation = tmp_path / "innovation.md"
    innovation.write_text(sentinel, encoding="utf-8")
    inputs = tmp_path / "inputs.md"
    inputs.write_text(sentinel, encoding="utf-8")
    docx = tmp_path / "sample.docx"
    docx.write_bytes(b"dry-run-placeholder-bytes")
    before = set(tmp_path.iterdir())

    cases = [
        ("run_phase1", ["--paper", str(paper)]),
        ("run_phase2", ["--innovation-file", str(innovation)]),
        ("run_phase3", ["--paper", str(paper)]),
        ("run_phase4", ["--paper", str(paper)]),
        ("run_final", ["--inputs-file", str(inputs)]),
        ("run_end_to_end", ["--paper", str(paper)]),
        ("run_vision", ["--docx", str(docx)]),
    ]
    for name, extra in cases:
        mod = importlib.import_module(name)
        rc = mod.main([*extra, "--dry-run", "--output", str(tmp_path / "result.md")])
        assert rc == 0, name

    captured = capsys.readouterr()
    assert sentinel not in captured.out
    assert sentinel not in captured.err
    assert set(tmp_path.iterdir()) == before, "dry-run 不应写出结果文件"


def test_real_run_aborts_without_key_before_network(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("PAPERMIND_LLM_API_KEY", raising=False)
    mc = importlib.import_module("manual_common")
    monkeypatch.setattr(mc, "load_local_env", lambda: None)
    mod = importlib.import_module("run_phase1")

    paper = tmp_path / "paper.txt"
    paper.write_text("offline input", encoding="utf-8")
    out = tmp_path / "out.md"
    with pytest.raises(SystemExit) as exc_info:
        mod.main(["--paper", str(paper), "--output", str(out)])
    assert exc_info.value.code == 2
    assert not out.exists()


def test_missing_local_sample_error_is_clear(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    mc = importlib.import_module("manual_common")
    missing = tmp_path / "missing-private.txt"
    with pytest.raises(FileNotFoundError, match="local-data"):
        mc.read_required_text(missing)
