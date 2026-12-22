#!/usr/bin/env python3
"""TANLI Git 与发布包安全门禁（纯标准库，不在输出中打印密钥值）。

子命令：
  repo       检查当前将纳入 Git 的文件（已跟踪且仍存在 + 未忽略的新文件）及 ignore 规则
  staged     检查暂存区快照（pre-commit 使用）
  dist       检查 dist/ 下发布 zip 的条目与密钥（默认要求至少有 zip）
  history    检查指定提交可达的历史对象（默认 HEAD 全量）
  pre-push   按 pre-push stdin 协议只检查本次将上传的新对象（排除远端已有对象）
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_SAMPLE_BYTES = 1024 * 1024
ENV_TEMPLATES = {".env.example", ".env.sample"}

PRIVATE_KEY_RE = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
SK_TOKEN_RE = re.compile(rb"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}")
GITHUB_TOKEN_RE = re.compile(rb"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{36,}")
AWS_KEY_RE = re.compile(rb"(?<![A-Z0-9])AKIA[0-9A-Z]{16}(?![A-Z0-9])")
ASSIGNMENT_RE = re.compile(
    rb"(?i)(?<![A-Za-z0-9_])(?:[A-Z0-9_]*(?:API_KEY|APIKEY|TOKEN|SECRET|PASSWORD)|PASSWORD)"
    rb"[ \t]*[=:][ \t]*[\"']?([A-Za-z0-9_\-]{20,})"
)
CONFLICT_MARKER_RE = re.compile(rb"(?m)^(?:<{7}|>{7}) ")
PLACEHOLDER_MARKERS = (
    b"xxx",
    b"your",
    b"placeholder",
    b"dummy",
    b"fake",
    b"example",
    b"changeme",
    b"replace_me",
    b"sk-test-",
)
TEXT_SUFFIXES = {
    ".py", ".pyi", ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini",
    ".csv", ".tsv", ".sh", ".ps1", ".js", ".css", ".html", ".cfg",
}
GENERATED_FILE_SUFFIXES = {
    ".pyc", ".pyo", ".log", ".zip", ".vsix", ".whl", ".dll", ".exe", ".so", ".pyd", ".tmp",
}
KEY_SUFFIXES = {".key", ".pem", ".p12", ".pfx", ".keystore"}
DOCUMENT_SUFFIXES = {".doc", ".docx", ".pdf"}
TABULAR_SUFFIXES = {".csv", ".tsv", ".xlsx", ".xls"}
RAW_DATA_SUFFIXES = {".sav", ".dta", ".parquet"}
BLOCKED_DIR_NAMES = {
    "dev-docs", "task_issues", "outputs", "logs", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".venv", "venv", "node_modules", "dist", "build",
}

REQUIRED_IGNORED = [
    ".env",
    ".env.local",
    "local-extra.env",
    ".envrc",
    "skills/tanli-idea-inquisitor/.env",
    "PaperMind/.env",
    "private.key",
    "local-data/tanli-idea-inquisitor/examples/example1.docx",
    "local-data/tanli-idea-inquisitor/examples/example1.txt",
    "dev-docs/DEV_LOG.md",
    "skills/tanli-idea-inquisitor/docs/DEV_LOG.md",
    "skills/tanli-idea-inquisitor/task_issues/example.md",
    "skills/tanli-idea-inquisitor/logs/review.md",
    "PaperMind/outputs/example/context.json",
    "PaperMind/protocol/report.md",
    "dist/example.zip",
]

REQUIRED_NOT_IGNORED = [
    ".env.example",
    ".env.sample",
    "PaperMind/.env.example",
    "skills/tanli-idea-inquisitor/.env.example",
    "AGENTS.md",
    ".gitattributes",
    ".editorconfig",
    "suite.yaml",
    "build_plugin.py",
    "scripts/check_git_safety.py",
    ".githooks/pre-commit",
    ".githooks/pre-push",
    "docs/PACKAGING.md",
    "docs/SECURITY.md",
    "docs/OPEN_QUESTIONS.md",
    "local-data/README.md",
    "skills/tanli-idea-inquisitor/docs/USAGE.md",
    "skills/tanli-trail-blazer/examples/demo_health.csv",
    "PaperMind/examples/demo_project/raw_data.csv",
]


@dataclass(frozen=True, order=True)
class Finding:
    path: str
    rule: str
    line: int | None = None
    detail: str = ""

    def format(self) -> str:
        loc = f"{self.path}:{self.line}" if self.line else self.path
        suffix = f" — {self.detail}" if self.detail else ""
        return f"{loc} [{self.rule}]{suffix}"


def _is_placeholder_token(token: bytes) -> bool:
    low = token.lower()
    if any(marker in low for marker in PLACEHOLDER_MARKERS):
        return True
    body = low[3:] if low.startswith(b"sk-") else low
    return len(set(body)) <= 2


def _is_env_secret_name(name: str) -> bool:
    if name in ENV_TEMPLATES:
        return False
    return (
        name in {".env", ".envrc"}
        or name.startswith(".env.")
        or name.endswith(".env")
    )


def _line_of(data: bytes, pos: int) -> int:
    return data.count(b"\n", 0, pos) + 1


def scan_content(data: bytes, rel_path: str = "unknown") -> list[Finding]:
    """扫描密钥形状字符串与冲突标记；返回值绝不携带匹配到的密钥文本。"""
    findings: set[Finding] = set()
    simple_patterns = (
        (PRIVATE_KEY_RE, "private-key-material"),
        (SK_TOKEN_RE, "api-key-token"),
        (GITHUB_TOKEN_RE, "github-token"),
        (AWS_KEY_RE, "aws-access-key-id"),
    )
    for pattern, rule in simple_patterns:
        for m in pattern.finditer(data):
            token = m.group(0)
            if _is_placeholder_token(token):
                continue
            findings.add(Finding(rel_path, rule, _line_of(data, m.start())))
    for m in ASSIGNMENT_RE.finditer(data):
        token = m.group(1)
        if not _is_placeholder_token(token):
            findings.add(Finding(rel_path, "secret-assignment", _line_of(data, m.start())))

    suffix = PurePosixPath(rel_path.replace("\\", "/")).suffix.lower()
    name = PurePosixPath(rel_path.replace("\\", "/")).name
    if suffix in TEXT_SUFFIXES or "." not in name:
        for m in CONFLICT_MARKER_RE.finditer(data):
            findings.add(Finding(rel_path, "merge-conflict-marker", _line_of(data, m.start())))
    return sorted(findings)


def _is_unsafe_archive_name(rel: str) -> bool:
    raw_parts = rel.split("/")
    return (
        rel.startswith("/")
        or bool(re.match(r"^[A-Za-z]:", rel))
        or ".." in raw_parts
        or "\\" in rel
    )


def check_relative_path(
    rel: str,
    size: int,
    *,
    for_history: bool = False,
    in_archive: bool = False,
) -> list[Finding]:
    findings: set[Finding] = set()
    rel = rel.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    posix = PurePosixPath(rel)
    name = posix.name
    name_lower = name.lower()
    suffix = posix.suffix.lower()
    parts = list(posix.parts)
    parts_lower = [p.lower() for p in parts]
    dir_parts = parts_lower[:-1]

    if in_archive and _is_unsafe_archive_name(rel):
        findings.add(Finding(rel, "unsafe-archive-path"))
    if in_archive:
        if "tests" in dir_parts:
            findings.add(Finding(rel, "tests-directory-in-release-archive"))
        if name_lower in {"plan.md", "initial_spec.md", "requirements.md", "requirements.txt"} or name in {"项目规划书.md", "技能初始设定书.md"}:
            findings.add(Finding(rel, "development-doc-in-release-archive"))
        if "examples" in dir_parts and not (
            name == "README.md" or (suffix in {".csv", ".tsv"} and size <= MAX_SAMPLE_BYTES)
        ):
            findings.add(Finding(rel, "unapproved-example-in-release-archive"))

    if _is_env_secret_name(name):
        findings.add(Finding(rel, "forbidden-env-file", detail="只允许 .env.example / .env.sample 模板"))
    if suffix in KEY_SUFFIXES:
        findings.add(Finding(rel, "forbidden-key-or-cert-file"))
    if suffix in DOCUMENT_SUFFIXES:
        findings.add(Finding(rel, "forbidden-manuscript-or-office-doc"))
    if suffix in RAW_DATA_SUFFIXES:
        findings.add(Finding(rel, "unapproved-research-data"))
    elif suffix in TABULAR_SUFFIXES:
        allowed_dir = "examples" in parts_lower[:-1] or "fixtures" in parts_lower[:-1]
        if not allowed_dir or size > MAX_SAMPLE_BYTES:
            findings.add(Finding(rel, "unapproved-tabular-data", detail="仅放行 examples/fixtures 下不超过 1 MiB 的样例表"))

    if "local-data" in dir_parts and rel != "local-data/README.md":
        findings.add(Finding(rel, "local-data-directory"))
    for d in dir_parts:
        if d in BLOCKED_DIR_NAMES or d.endswith(".egg-info"):
            findings.add(Finding(rel, "generated-cache-or-dev-directory", detail=f"目录分段 {d} 不应入库"))
            break

    if suffix in GENERATED_FILE_SUFFIXES or name_lower in {"dev_log.md", "handoff.md"}:
        findings.add(Finding(rel, "generated-or-dev-record-file"))

    if size > MAX_FILE_BYTES:
        findings.add(Finding(rel, "file-too-large", detail=f"{size} bytes（上限 {MAX_FILE_BYTES}）"))

    if for_history and rel.lower().startswith("skills/tanli-idea-inquisitor/examples/"):
        if suffix == ".txt":
            findings.add(Finding(rel, "private-manuscript-text-in-history"))
        if name_lower == "sample_index.md" or name_lower.endswith("_output.md"):
            findings.add(Finding(rel, "private-sample-metadata-in-history"))
    if for_history and rel.lower().startswith("skills/tanli-idea-inquisitor/tests/") and name_lower.endswith("_output.md"):
        findings.add(Finding(rel, "private-review-output-in-history"))

    return sorted(findings)


def scan_archive_entry(name: str, data: bytes) -> list[Finding]:
    findings = check_relative_path(name, len(data), in_archive=True)
    findings.extend(scan_content(data, name))
    return sorted(set(findings))


def scan_zip(path: Path | str) -> list[Finding]:
    path = Path(path)
    label = path.name
    findings: set[Finding] = set()
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        return [Finding(label, "bad-or-unreadable-zip")]

    with zf:
        for info in zf.infolist():
            clean_name = info.filename.rstrip("/")
            if not clean_name:
                continue
            if _is_unsafe_archive_name(info.filename):
                findings.add(Finding(f"{label}!/{clean_name}", "unsafe-archive-path"))
                continue
            if info.is_dir():
                continue
            entry_label = f"{label}!/{clean_name}"
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                findings.add(Finding(entry_label, "symlink-in-zip"))
                continue
            path_findings = check_relative_path(clean_name, info.file_size, in_archive=True)
            findings.update(
                Finding(entry_label, f.rule, f.line, f.detail) for f in path_findings
            )
            if info.file_size > MAX_FILE_BYTES:
                continue
            try:
                data = zf.read(info)
            except (OSError, RuntimeError):
                findings.add(Finding(entry_label, "unreadable-zip-entry"))
                continue
            findings.update(scan_content(data, entry_label))
    return sorted(findings)


def scan_dist(dist_dir: Path | str, *, allow_empty: bool = False) -> list[Finding]:
    dist_dir = Path(dist_dir)
    findings: list[Finding] = []
    zips = sorted(dist_dir.rglob("*.zip")) if dist_dir.is_dir() else []
    if not zips and not allow_empty:
        return [Finding(str(dist_dir), "no-dist-zips", detail="先运行 python3 build_plugin.py，或显式传 --allow-empty")]
    for zp in zips:
        findings.extend(scan_zip(zp))

    if dist_dir.is_dir():
        for p in sorted(dist_dir.rglob("*")):
            if not p.is_file() or p.suffix.lower() == ".zip" or p.is_symlink():
                continue
            rel = p.relative_to(dist_dir).as_posix()
            data = p.read_bytes()
            if len(data) > MAX_FILE_BYTES:
                findings.append(Finding(rel, "file-too-large", detail=str(len(data))))
            else:
                findings.extend(scan_content(data, rel))
    return sorted(set(findings))


def _git(args: list[str], *, cwd: Path, input_data: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        input=input_data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if check and proc.returncode != 0:
        msg = proc.stderr.decode("utf-8", errors="replace")[:400].strip()
        raise RuntimeError(f"git {' '.join(args[:3])} 失败 (exit {proc.returncode}): {msg}")
    return proc


def _decode_paths_z(raw: bytes) -> list[str]:
    return [os.fsdecode(part) for part in raw.split(b"\0") if part]


def _is_ignored(repo_root: Path, rel: str) -> bool:
    proc = _git(["check-ignore", "--quiet", "--", rel], cwd=repo_root, check=False)
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"git check-ignore 异常退出：{rel}")
    return proc.returncode == 0


def _ignored_paths_batch(repo_root: Path, rels: list[str]) -> set[str]:
    """一次 check-ignore 会话判定多条路径（避免每条路径一个子进程）。"""
    if not rels:
        return set()
    data = ("\0".join(rels) + "\0").encode("utf-8", errors="surrogateescape")
    proc = _git(["check-ignore", "-z", "--stdin"], cwd=repo_root, input_data=data, check=False)
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"git check-ignore 异常退出（exit {proc.returncode}）")
    return set(_decode_paths_z(proc.stdout))


def check_ignore_invariants(repo_root: Path = ROOT) -> list[Finding]:
    findings: list[Finding] = []
    ignored = _ignored_paths_batch(repo_root, [*REQUIRED_IGNORED, *REQUIRED_NOT_IGNORED])
    for rel in REQUIRED_IGNORED:
        if rel not in ignored:
            findings.append(Finding(rel, "ignore-rule-missing", detail="该路径应被 .gitignore 排除"))
    for rel in REQUIRED_NOT_IGNORED:
        if rel in ignored:
            findings.append(Finding(rel, "upload-file-unexpectedly-ignored", detail="应上传源码/模板被 .gitignore 屏蔽"))
    return sorted(set(findings))


def _find_local_env_files(repo_root: Path) -> list[Path]:
    result: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = [d for d in dirnames if d not in {".git", ".venv", "venv", "node_modules"}]
        for name in filenames:
            if name == ".env":
                p = Path(dirpath) / name
                if not p.is_symlink():
                    result.append(p)
    return sorted(result)


def scan_repo_files(repo_root: Path = ROOT, *, check_ignores: bool = True) -> list[Finding]:
    repo_root = Path(repo_root)
    tracked = _decode_paths_z(_git(["ls-files", "-z"], cwd=repo_root).stdout)
    untracked = _decode_paths_z(
        _git(["ls-files", "--others", "--exclude-standard", "-z"], cwd=repo_root).stdout
    )
    findings: set[Finding] = set()
    for rel in sorted(set(tracked) | set(untracked)):
        p = repo_root / rel
        if p.is_symlink():
            findings.add(Finding(rel, "symlink-in-repo", detail="仓库不跟踪符号链接，避免链接到本地私有文件"))
            continue
        if not p.is_file():
            continue
        size = p.stat().st_size
        findings.update(check_relative_path(rel, size))
        if size <= MAX_FILE_BYTES:
            try:
                data = p.read_bytes()
            except OSError:
                findings.add(Finding(rel, "unreadable-file"))
            else:
                findings.update(scan_content(data, rel))

    if os.name == "posix":
        for p in _find_local_env_files(repo_root):
            mode = p.stat().st_mode & 0o777
            if mode & 0o077:
                rel = p.relative_to(repo_root).as_posix()
                findings.add(Finding(rel, "local-env-permissions-too-open", detail=f"权限 {mode:o}，请执行 chmod 600 {rel}"))

    if check_ignores:
        findings.update(check_ignore_invariants(repo_root))
    return sorted(findings)


def scan_staged(repo_root: Path = ROOT) -> list[Finding]:
    repo_root = Path(repo_root)
    changed = set(_decode_paths_z(_git(
        ["diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR"], cwd=repo_root
    ).stdout))
    if not changed:
        return []
    stage_entries = _git(["ls-files", "--stage", "-z"], cwd=repo_root).stdout.split(b"\0")
    findings: set[Finding] = set()
    for entry in stage_entries:
        if not entry or b"\t" not in entry:
            continue
        meta_b, path_b = entry.split(b"\t", 1)
        mode, sha, stage = meta_b.decode("ascii", errors="replace").split()
        rel = os.fsdecode(path_b)
        if stage != "0" or rel not in changed:
            continue
        if mode not in {"100644", "100755"}:
            findings.add(Finding(rel, "unsupported-staged-git-mode", detail=f"git mode {mode}（拒绝符号链接/子模块混入）"))
            continue
        size = int(_git(["cat-file", "-s", sha], cwd=repo_root).stdout.strip())
        findings.update(check_relative_path(rel, size))
        if size <= MAX_FILE_BYTES:
            data = _git(["cat-file", "blob", sha], cwd=repo_root).stdout
            findings.update(scan_content(data, rel))
    return sorted(findings)


def _cat_file_blobs_batch(repo_root: Path, shas: list[str]) -> dict[str, bytes]:
    """一次 git cat-file --batch 会话取回多个 blob，避免每 blob 一个子进程。

    输出协议：每个对象返回 ``<sha> <type> <size>\\n`` 头 + 恰好 size 字节内容 + ``\\n``；
    缺失对象返回 ``<sha> missing``（跳过）。
    """
    if not shas:
        return {}
    query = ("\n".join(shas) + "\n").encode("ascii")
    proc = _git(["cat-file", "--batch"], cwd=repo_root, input_data=query)
    out = proc.stdout
    blobs: dict[str, bytes] = {}
    pos = 0
    n = len(out)
    while pos < n:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].split()
        pos = nl + 1
        if len(header) >= 2 and header[1] == b"missing":
            continue
        if len(header) != 3 or header[1] != b"blob":
            raise RuntimeError(f"git cat-file --batch 返回异常头：{out[max(0, pos - 80):pos]!r}")
        sha = header[0].decode("ascii", errors="replace")
        size = int(header[2])
        blobs[sha] = out[pos:pos + size]
        pos += size + 1  # 跳过内容后的分隔换行
    return blobs


def scan_history(
    revs: list[str],
    *,
    not_revs: list[str] | None = None,
    exclude_remotes: bool = False,
    repo_root: Path = ROOT,
) -> list[Finding]:
    """扫描 revs 可达、且未被 not_revs/exclude_remotes 排除的 Git 对象。"""
    if not revs:
        return []
    not_revs = list(not_revs or [])
    args = ["rev-list", "--objects", *revs]
    if not_revs or exclude_remotes:
        args.append("--not")
        args.extend(not_revs)
        if exclude_remotes:
            args.append("--remotes")
    proc = _git(args, cwd=repo_root)
    blob_paths: dict[str, set[str]] = {}
    for line in proc.stdout.splitlines():
        if not line:
            continue
        parts = line.split(b" ", 1)
        sha = parts[0].decode("ascii", errors="replace")
        path = os.fsdecode(parts[1]) if len(parts) == 2 and parts[1] else None
        blob_paths.setdefault(sha, set())
        if path:
            blob_paths[sha].add(path)

    shas = sorted(blob_paths)
    if not shas:
        return []
    query = ("\n".join(shas) + "\n").encode("ascii")
    meta_lines = _git(["cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)"], cwd=repo_root, input_data=query).stdout.splitlines()
    blobs: list[tuple[str, int]] = []
    for line in meta_lines:
        fields = line.decode("ascii", errors="replace").split()
        if len(fields) == 3 and fields[1] == "blob":
            blobs.append((fields[0], int(fields[2])))

    findings: set[Finding] = set()
    small_blobs = [sha for sha, size in blobs if size <= MAX_FILE_BYTES]
    contents = _cat_file_blobs_batch(repo_root, small_blobs)
    for sha, size in blobs:
        paths = sorted(blob_paths.get(sha) or {f"blob-{sha[:12]}"})
        for path in paths:
            findings.update(check_relative_path(path, size, for_history=True))
        if size > MAX_FILE_BYTES:
            continue
        data = contents.get(sha)
        if data is None:
            continue
        for f in scan_content(data, paths[0]):
            findings.add(Finding(f.path, f.rule, f.line, f.detail or f"object {sha[:12]}"))
    return sorted(findings)


def scan_pre_push(stdin_text: str, *, remote: str | None = None, repo_root: Path = ROOT) -> list[Finding]:
    findings: set[Finding] = set()
    zero = "0" * 40
    for raw_line in stdin_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        fields = line.split()
        if len(fields) != 4:
            raise RuntimeError(f"无法解析 pre-push 输入行（应为 4 列）：{line[:80]}")
        _local_ref, local_sha, _remote_ref, remote_sha = fields
        if local_sha == zero:
            continue
        not_revs: list[str] = []
        if remote_sha != zero:
            exists = _git(["cat-file", "-e", f"{remote_sha}^{{commit}}"], cwd=repo_root, check=False)
            if exists.returncode == 0:
                not_revs.append(remote_sha)
        if remote and re.fullmatch(r"[A-Za-z0-9._-]+", remote):
            is_named_remote = _git(["config", "--get", f"remote.{remote}.url"], cwd=repo_root, check=False).returncode == 0
            if is_named_remote:
                refs = _git(["for-each-ref", "--format=%(refname)", f"refs/remotes/{remote}"], cwd=repo_root).stdout.strip()
                if refs:
                    # 命名空间前缀（refs/remotes/<remote>）不是 rev-list 可解析的 rev，必须逐条排除
                    not_revs.extend(refs.splitlines())
        findings.update(scan_history([local_sha], not_revs=not_revs, repo_root=repo_root))
    return sorted(findings)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("repo", help="检查当前工作区中会被 Git 纳入的候选文件与 ignore 规则")
    sub.add_parser("staged", help="检查暂存区快照")

    p_dist = sub.add_parser("dist", help="检查 dist/ 下 zip 发布包")
    p_dist.add_argument("path", nargs="?", default=str(ROOT / "dist"))
    p_dist.add_argument("--allow-empty", action="store_true", help="无 zip 时也返回通过")

    p_hist = sub.add_parser("history", help="检查指定提交可达的历史对象")
    p_hist.add_argument("--rev", action="append", default=None, help="起始提交/ref，可重复（默认 HEAD）")
    p_hist.add_argument("--exclude-remotes", action="store_true", help="排除 refs/remotes 已有的对象")

    p_push = sub.add_parser("pre-push", help="读取 pre-push stdin 协议并检查待上传的新对象")
    p_push.add_argument("--remote", default=None, help="pre-push 的 $1（远端名或 URL）")

    args = parser.parse_args(argv)
    command = args.command or "repo"
    try:
        if command == "repo":
            findings = scan_repo_files(ROOT, check_ignores=True)
        elif command == "staged":
            findings = scan_staged(ROOT)
        elif command == "dist":
            findings = scan_dist(args.path, allow_empty=args.allow_empty)
        elif command == "history":
            findings = scan_history(args.rev or ["HEAD"], exclude_remotes=args.exclude_remotes, repo_root=ROOT)
        elif command == "pre-push":
            findings = scan_pre_push(sys.stdin.read(), remote=args.remote, repo_root=ROOT)
        else:
            parser.error(f"未知子命令：{command}")
            return 2
    except RuntimeError as exc:
        print(f"[ERROR] 安全检查执行失败：{exc}", file=sys.stderr)
        return 2

    if findings:
        print(f"[FAIL] 安全检查发现 {len(findings)} 个问题（以下信息已脱敏，不显示密钥值）：", file=sys.stderr)
        for f in findings:
            print(f"  - {f.format()}", file=sys.stderr)
        if command in {"history", "pre-push"}:
            print(
                "\n提示：Git 推送会携带可达历史中的全部 blob。若问题位于旧提交（如初始提交 v0.1.0 中的示例论文），"
                "新增删除提交并不能阻止旧 blob 被上传。请先清理/重写历史后再推公开远端；仅在确认目标仓库私有且已获授权时，"
                "由用户明确决定是否使用 --no-verify。",
                file=sys.stderr,
            )
        return 1

    print(f"[OK] Git 安全检查通过（模式：{command}）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
