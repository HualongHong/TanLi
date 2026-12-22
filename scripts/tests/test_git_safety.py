"""Git 安全扫描器测试：密钥、忽略规则、归档与历史对象泄漏（全部使用运行时构造的假密钥）。"""
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "scripts"))

import check_git_safety as safety  # noqa: E402


def _fake_key() -> bytes:
    return b"sk-" + b"Q7v2Lm9R" * 5


def test_secret_scan_finds_real_shape_but_redacts_output():
    key = _fake_key()
    data = b"# demo\nDEEPSEEK_API_KEY=" + key + b"\n"
    findings = safety.scan_content(data, "src/config.py")
    rules = {f.rule for f in findings}
    assert "api-key-token" in rules and "secret-assignment" in rules
    assert all(f.line == 2 for f in findings)
    rendered = "\n".join(f.format() for f in findings)
    assert key.decode() not in rendered
    assert key.decode()[5:25] not in rendered


def test_placeholder_templates_and_env_names():
    placeholder = (
        b"DEEPSEEK_API_KEY=your_deepseek_key_here\n"
        b"OPENAI_API_KEY=sk-your-placeholder-key-123456789\n"
        b"TOKEN=dummy-token-value-for-docs-only\n"
    )
    assert safety.scan_content(placeholder, ".env.example") == []
    for allowed in (".env.example", ".env.sample", "PaperMind/.env.example", "skills/x/.env.example"):
        assert safety.check_relative_path(allowed, 200) == []
    for blocked in (".env", ".env.local", "foo.env", "skills/x/.env"):
        assert safety.check_relative_path(blocked, 200)


def test_path_policy_for_source_vs_archive():
    assert safety.check_relative_path("skills/tanli-trail-blazer/examples/demo_health.csv", 14000) == []
    assert safety.check_relative_path("PaperMind/examples/demo_project/raw_data.csv", 14000) == []
    assert safety.check_relative_path("local-data/README.md", 1000) == []
    assert safety.check_relative_path("skills/tanli-idea-inquisitor/docs/PLAN.md", 1000) == []

    assert safety.check_relative_path("local-data/tanli-idea-inquisitor/notes.md", 10)
    assert safety.check_relative_path("dev-docs/DEV_LOG.md", 10)
    assert safety.check_relative_path("paper.docx", 10)
    assert safety.check_relative_path("raw_data.csv", 10)
    assert safety.check_relative_path("big.txt", safety.MAX_FILE_BYTES + 1)

    for good in (
        ("tanli-trail-blazer/SKILL.md", b"# Title\n"),
        ("tanli-trail-blazer/examples/README.md", b"# Synthetic sample\n"),
        ("tanli-trail-blazer/examples/demo_health.csv", b"a,b\n1,2\n"),
    ):
        assert safety.scan_archive_entry(*good) == []

    for bad_name in (
        "tanli-x/.env",
        "tanli-x/tests/test_a.py",
        "tanli-x/docs/PLAN.md",
        "tanli-x/项目规划书.md",
        "tanli-idea-inquisitor/examples/example1.txt",
        "tanli-idea-inquisitor/examples/SAMPLE_INDEX.md",
        "../escape.md",
        "/abs/path.md",
    ):
        assert safety.scan_archive_entry(bad_name, b"synthetic content"), bad_name


def test_scan_zip_and_dist_gates(tmp_path):
    empty = tmp_path / "empty"
    assert safety.scan_dist(empty)
    assert safety.scan_dist(empty, allow_empty=True) == []

    good_dir = tmp_path / "good"
    good_dir.mkdir()
    good_zip = good_dir / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("tanli-x/SKILL.md", "# Demo\n")
    assert safety.scan_dist(good_dir) == []

    bad_zip = good_dir / "bad.zip"
    key = _fake_key()
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("tanli-x/.env", b"DEEPSEEK_API_KEY=" + key)
        zf.writestr("tanli-x/examples/example2.txt", b"private manuscript")
    findings = safety.scan_zip(bad_zip)
    assert findings
    assert key.decode() not in "\n".join(f.format() for f in findings)

    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"PK-not-a-real-zip")
    assert safety.scan_zip(broken)[0].rule == "bad-or-unreadable-zip"


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, check=False)
    if check and proc.returncode != 0:
        raise AssertionError(proc.stderr.decode("utf-8", errors="replace"))
    return proc


def _init_temp_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.name", "TanLi Test")
    _git(path, "config", "user.email", "tanli-test@example.invalid")
    _git(path, "config", "commit.gpgsign", "false")
    empty_hooks = path / "no-hooks"
    empty_hooks.mkdir()
    _git(path, "config", "core.hooksPath", str(empty_hooks))
    return path


def test_staged_scan_blocks_force_added_env(tmp_path):
    repo = _init_temp_repo(tmp_path / "repo")
    (repo / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
    (repo / "ok.py").write_text("VALUE = 1\n", encoding="utf-8")
    key = _fake_key()
    (repo / ".env").write_bytes(b"DEEPSEEK_API_KEY=" + key)
    _git(repo, "add", "ok.py", ".gitignore")
    _git(repo, "add", "-f", ".env")

    findings = safety.scan_staged(repo)
    assert any(f.path == ".env" for f in findings)
    assert key.decode() not in "\n".join(f.format() for f in findings)

    _git(repo, "rm", "--cached", "-f", "-q", ".env")
    assert safety.scan_staged(repo) == []


def test_history_content_scan_detects_secret_in_plain_named_blob(tmp_path):
    # 验证批量 cat-file 读取路径上的内容扫描：普通文件名无路径规则，只能靠内容扫描发现
    repo = _init_temp_repo(tmp_path / "repo")
    key = _fake_key()
    (repo / "notes.txt").write_bytes(b"token: " + key + b"\n")
    _git(repo, "add", "notes.txt")
    _git(repo, "commit", "-q", "-m", "add notes")
    c1 = _git(repo, "rev-parse", "HEAD").stdout.decode().strip()
    findings = safety.scan_history([c1], repo_root=repo)
    rules = {f.rule for f in findings}
    assert "api-key-token" in rules
    assert key.decode() not in "\n".join(f.format() for f in findings)
    # 批处理解析不能丢对象：notes.txt 的 blob 必须真的被读到
    assert any(f.path == "notes.txt" for f in findings)


def test_history_and_pre_push_block_dirty_ancestor_but_allow_delta_after_remote(tmp_path):
    repo = _init_temp_repo(tmp_path / "repo")
    key = _fake_key()
    (repo / ".env").write_bytes(b"DEEPSEEK_API_KEY=" + key)
    _git(repo, "add", "-f", ".env")
    _git(repo, "commit", "-q", "-m", "commit with local env")
    c1 = _git(repo, "rev-parse", "HEAD").stdout.decode().strip()

    _git(repo, "rm", "-q", ".env")
    (repo / "clean.py").write_text("CLEAN = True\n", encoding="utf-8")
    _git(repo, "add", "clean.py")
    _git(repo, "commit", "-q", "-m", "remove env")
    c2 = _git(repo, "rev-parse", "HEAD").stdout.decode().strip()

    initial_push = f"refs/heads/main {c1} refs/heads/main {'0' * 40}\n"
    findings = safety.scan_pre_push(initial_push, remote="origin", repo_root=repo)
    assert any("forbidden-env-file" in f.rule or "secret" in f.rule or "api-key" in f.rule for f in findings)
    assert key.decode() not in "\n".join(f.format() for f in findings)

    delta_after_c1 = f"refs/heads/main {c2} refs/heads/main {c1}\n"
    assert safety.scan_pre_push(delta_after_c1, remote="origin", repo_root=repo) == []
    assert safety.scan_history([c2], not_revs=[c1], repo_root=repo) == []


def test_pre_push_with_remote_tracking_refs_excludes_each_ref_exactly(tmp_path):
    repo = _init_temp_repo(tmp_path / "repo")
    key = _fake_key()
    (repo / ".env").write_bytes(b"DEEPSEEK_API_KEY=" + key)
    _git(repo, "add", "-f", ".env")
    _git(repo, "commit", "-q", "-m", "commit with local env")
    c1 = _git(repo, "rev-parse", "HEAD").stdout.decode().strip()

    _git(repo, "rm", "-q", ".env")
    (repo / "clean.py").write_text("CLEAN = True\n", encoding="utf-8")
    _git(repo, "add", "clean.py")
    _git(repo, "commit", "-q", "-m", "remove env")
    c2 = _git(repo, "rev-parse", "HEAD").stdout.decode().strip()

    # 模拟已 fetch 的远程跟踪引用存在时：pre-push 排除逻辑不得把命名空间前缀当 rev 传给 rev-list
    _git(repo, "update-ref", "refs/remotes/origin/main", c1)
    delta_after_c1 = f"refs/heads/main {c2} refs/heads/main {c1}\n"
    assert safety.scan_pre_push(delta_after_c1, remote="origin", repo_root=repo) == []


def test_ignore_invariants_on_current_repository():
    assert safety.check_ignore_invariants(ROOT) == []
