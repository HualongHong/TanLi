#!/usr/bin/env python3
"""TANLI 套件多平台发布包构建器（清单 + 白名单 + 安全自检）。

唯一事实来源为根目录 ``suite.yaml``；技能源只读 ``skills/<name>/``。
发布包只收录成员 ``include_dirs`` / ``include_files`` 白名单中的运行时文件，
并在写入前调用 ``scripts/check_git_safety.py`` 的规则逐条目扫描。

用法：
    python3 build_plugin.py                       # 构建 suite.yaml 声明的全部平台到 dist/
    python3 build_plugin.py build                 # 同上
    python3 build_plugin.py --check               # 只校验源与打包白名单，不产出 zip
    python3 build_plugin.py --host trae           # 只构建指定平台
    python3 build_plugin.py --output-dir /tmp/out # 自定义输出目录
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
SUITE_PATH = ROOT / "suite.yaml"

sys.path.insert(0, str(ROOT / "scripts"))
from check_git_safety import scan_archive_entry  # noqa: E402

SUPPORTED_HOSTS = ("kimi", "dsh", "trae", "workbuddy")
KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

BENIGN_CACHE_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
PACKAGE_EXCLUDED_DIR_NAMES = {
    ".git", ".venv", "venv", "tests", "task_issues", "dev-docs", "local-data",
    "logs", "outputs", "dist", "build", "node_modules", "loop_engineering",
}
EXPLICIT_BANNED_NAMES = {
    ".env", ".envrc", "dev_log.md", "plan.md", "initial_spec.md", "requirements.md",
    "requirements.txt", "pytest.ini", "项目规划书.md", "技能初始设定书.md",
}
PACKAGE_TEXT_SUFFIXES = {".md", ".py", ".json", ".csv", ".tsv", ".txt", ".yaml", ".yml"}


def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for i, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double and (i == 0 or line[i - 1].isspace()):
            return line[:i]
    return line


def _parse_scalar(value: str):
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        return [_parse_scalar(part) for part in inner.split(",")] if inner else []
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    low = value.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if value.isdigit():
        return int(value)
    return value


def _mini_parse_suite(text: str) -> dict:
    """无 PyYAML 时的最小解析器：支持本仓库 suite.yaml 的映射与一层成员列表。"""
    data: dict = {}
    section: str | None = None
    current: dict | None = None
    for raw in text.splitlines():
        clean = _strip_yaml_comment(raw).rstrip()
        if not clean.strip():
            continue
        indent = len(clean) - len(clean.lstrip(" "))
        stripped = clean.strip()
        if indent == 0:
            if not stripped.endswith(":"):
                raise ValueError(f"suite.yaml 顶层语法不支持：{stripped}")
            section = stripped[:-1]
            data[section] = [] if section in {"members", "standalone_projects"} else {}
            current = None
            continue
        if section is None or ":" not in stripped:
            raise ValueError(f"suite.yaml 无法解析行：{stripped}")
        key, _, value = stripped.partition(":")
        key = key.strip()
        if isinstance(data[section], list):
            if stripped.startswith("- "):
                current = {}
                data[section].append(current)
                rest = stripped[2:].strip()
                if rest:
                    k, _, v = rest.partition(":")
                    current[k.strip()] = _parse_scalar(v)
                continue
            if current is None:
                raise ValueError(f"suite.yaml 列表项缺少起始 '- ': {stripped}")
            current[key] = _parse_scalar(value)
        else:
            data[section][key] = _parse_scalar(value)
    if not data.get("members"):
        raise ValueError("suite.yaml 最小解析失败：members 为空")
    return data


def load_suite(path: Path | str = SUITE_PATH) -> dict:
    text = Path(path).read_text(encoding="utf-8")
    try:
        import yaml
    except ImportError:
        return _mini_parse_suite(text)
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError("suite.yaml 顶层必须是映射")
    return data


def _safe_relative(value: str) -> PurePosixPath:
    if not isinstance(value, str) or not value.strip() or "\\" in value:
        raise ValueError(f"非法相对路径：{value!r}")
    p = PurePosixPath(value)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError(f"路径越界或为空：{value!r}")
    return p


def _package_rel_error(rel_s: str, *, explicit: bool) -> str | None:
    try:
        p = _safe_relative(rel_s)
    except ValueError as exc:
        return str(exc)
    parts_lower = [part.lower() for part in p.parts]
    name = p.name
    name_lower = name.lower()
    suffix = p.suffix.lower()

    for part in parts_lower[:-1]:
        if part in PACKAGE_EXCLUDED_DIR_NAMES:
            return f"目录 {part} 属于开发/运行产物，不允许入发布包"
    if name_lower in EXPLICIT_BANNED_NAMES:
        return f"文件 {name} 属于配置/规划/测试文件，不允许入发布包"
    if (name.startswith(".env.") and name not in {".env.example", ".env.sample"}) or name.endswith(".env"):
        return "非模板 .env 文件禁止入包"
    if suffix not in PACKAGE_TEXT_SUFFIXES:
        return f"后缀 {suffix or '(无)'} 不在发布文本文件白名单内"
    if not explicit and name_lower in EXPLICIT_BANNED_NAMES:
        return f"文件 {name} 不应在发布目录中"
    return None


def _load_skill_meta(skill_dir: Path) -> dict:
    return json.loads((skill_dir / "skill.json").read_text(encoding="utf-8"))


def collect_member_files(member: dict, root: Path = ROOT) -> tuple[dict[str, Path], list[str]]:
    """返回 {POSIX 相对路径: 绝对路径} 与问题列表；遇到敏感候选立即报错，不静默吞掉。"""
    name = str(member.get("name", "<unnamed>"))
    files: dict[str, Path] = {}
    problems: list[str] = []
    try:
        skill_rel = _safe_relative(str(member.get("path", "")))
    except ValueError as exc:
        return {}, [f"{name}: 成员路径错误：{exc}"]
    skill_dir = (root / Path(*skill_rel.parts)).resolve()
    if not skill_dir.is_dir():
        return {}, [f"{name}: 技能目录不存在：{skill_rel.as_posix()}"]

    def add_file(rel_s: str, *, explicit: bool) -> None:
        error = _package_rel_error(rel_s, explicit=explicit)
        if error:
            problems.append(f"{name}: {rel_s}: {error}")
            return
        rel = _safe_relative(rel_s)
        p = skill_dir / Path(*rel.parts)
        if p.is_symlink():
            problems.append(f"{name}: {rel_s} 是符号链接，拒绝打包")
            return
        if not p.is_file():
            if explicit:
                problems.append(f"{name}: 白名单文件不存在：{rel_s}")
            return
        try:
            p.resolve().relative_to(skill_dir)
        except ValueError:
            problems.append(f"{name}: {rel_s} 解析后越出技能目录")
            return
        files[rel.as_posix()] = p

    include_dirs = member.get("include_dirs") or []
    include_files = member.get("include_files") or []
    if not isinstance(include_dirs, list) or not isinstance(include_files, list):
        problems.append(f"{name}: include_dirs/include_files 必须是列表")
        return files, problems

    for d in include_dirs:
        try:
            rel_d = _safe_relative(str(d)).as_posix()
        except ValueError as exc:
            problems.append(f"{name}: include_dirs 路径错误 {d!r}: {exc}")
            continue
        if _package_rel_error(f"{rel_d}/_placeholder.md", explicit=False):
            problems.append(f"{name}: include_dirs 包含禁止目录：{rel_d}")
            continue
        d_path = skill_dir / Path(*_safe_relative(rel_d).parts)
        if not d_path.is_dir() or d_path.is_symlink():
            problems.append(f"{name}: include_dirs 目录不存在或是链接：{rel_d}")
            continue
        for p in sorted(d_path.rglob("*")):
            rel_s = p.relative_to(skill_dir).as_posix()
            parts = PurePosixPath(rel_s).parts
            if any(part in BENIGN_CACHE_PARTS for part in parts) or p.suffix.lower() in {".pyc", ".pyo"}:
                continue
            if p.is_symlink():
                problems.append(f"{name}: {rel_s} 是符号链接，拒绝打包")
                continue
            if p.is_dir():
                continue
            add_file(rel_s, explicit=False)

    for f in include_files:
        if not isinstance(f, str):
            problems.append(f"{name}: include_files 含非字符串条目：{f!r}")
            continue
        add_file(f, explicit=True)

    return dict(sorted(files.items())), sorted(set(problems))


def _read_skill_md(skill_dir: Path) -> str:
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    if text.lstrip().startswith("---"):
        raise ValueError(f"{skill_dir}/SKILL.md 含 frontmatter；源文件保持无 frontmatter，由构建器按平台注入")
    return text


def _yaml_scalar(value) -> str:
    s = str(value)
    return s if re.fullmatch(r"[A-Za-z0-9_.-]+", s) else json.dumps(s, ensure_ascii=False)


def _frontmatter(fields: dict) -> str:
    lines = ["---"]
    for k, v in fields.items():
        lines.append(f"{k}: {_yaml_scalar(v)}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def _skill_md_for_platform(member: dict, platform: str, suite: dict) -> str:
    skill = str(member["name"])
    skill_dir = ROOT / member["path"]
    meta = _load_skill_meta(skill_dir)
    suite_meta = suite.get("suite") or {}
    body = _read_skill_md(skill_dir)
    desc = meta["description"]
    if platform == "kimi":
        fm = _frontmatter({
            "name": skill,
            "version": meta.get("version", member.get("version", "1.0.0")),
            "description": desc,
            "author": meta.get("author", suite_meta.get("author", "TANLI")),
            "license": meta.get("license", suite_meta.get("license", "Internal")),
            "language": meta.get("language", suite_meta.get("language", "zh-CN")),
        })
    else:
        fm = _frontmatter({"name": skill, "description": desc})
    return fm + body


def _skill_entries(member: dict, platform: str, prefix: str, *, flat: bool = False, suite: dict | None = None) -> dict[str, str]:
    suite = suite or load_suite()
    files, problems = collect_member_files(member, ROOT)
    if problems:
        raise ValueError("成员白名单校验失败：" + "；".join(problems))
    entries: dict[str, str] = {}
    skill_dir = ROOT / member["path"]
    norm_prefix = prefix.strip("/")
    norm_prefix = f"{norm_prefix}/" if norm_prefix else ""
    skill_name = str(member["name"])
    for rel_s, abs_path in files.items():
        arc = f"{norm_prefix}{rel_s}" if flat else f"{norm_prefix}{skill_name}/{rel_s}"
        content = _skill_md_for_platform(member, platform, suite) if rel_s == "SKILL.md" else abs_path.read_text(encoding="utf-8")
        data = content.encode("utf-8")
        findings = scan_archive_entry(arc, data)
        if findings:
            rules = ", ".join(sorted({f.rule for f in findings}))
            raise ValueError(f"发布条目 {arc} 未通过安全门禁：{rules}")
        entries[arc] = content
    if not any(k.endswith("SKILL.md") for k in entries):
        raise ValueError(f"{skill_name} 白名单缺少 SKILL.md（目录 {skill_dir}）")
    return entries


def _write_zip(zip_path: Path, entries: dict[str, str]) -> int:
    """按固定时间戳与权限写 UTF-8 zip，保证同源重复构建字节一致。"""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for arcname, content in sorted(entries.items()):
            _safe_relative(arcname)
            info = zipfile.ZipInfo(arcname, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100644 << 16)
            zf.writestr(info, content.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return zip_path.stat().st_size


def _check_skill_declarations(member: dict, skill_dir: Path) -> list[str]:
    name = str(member.get("name", skill_dir.name))
    problems: list[str] = []
    try:
        meta = _load_skill_meta(skill_dir)
    except (OSError, json.JSONDecodeError) as exc:
        return [f"{name}: skill.json 读取失败：{exc}"]
    for key in ("name", "version", "description", "skill_doc", "entry", "usage"):
        if key not in meta:
            problems.append(f"{name}: skill.json 缺少字段 {key}")
    if meta.get("name") != name:
        problems.append(f"{name}: skill.json.name={meta.get('name')!r} 与目录/成员名不一致")
    if str(meta.get("version")) != str(member.get("version")):
        problems.append(f"{name}: skill.json.version={meta.get('version')!r} 与 suite.yaml version={member.get('version')!r} 不一致")
    if skill_dir.name != name or skill_dir.parent.name != "skills":
        problems.append(f"{name}: 成员路径应为 skills/{name}，实际为 {member.get('path')}")

    entry = meta.get("entry") if isinstance(meta.get("entry"), dict) else {}
    declared: list[str] = []
    if meta.get("skill_doc"):
        declared.append(str(meta["skill_doc"]))
    if meta.get("usage"):
        declared.append(str(meta["usage"]))
    system_prompt = entry.get("system_prompt")
    if not system_prompt:
        problems.append(f"{name}: skill.json.entry.system_prompt 缺失")
    else:
        declared.append(str(system_prompt))
    phases = entry.get("phases") or []
    if not isinstance(phases, list) or not phases:
        problems.append(f"{name}: skill.json.entry.phases 为空或非列表")
        phases = phases if isinstance(phases, list) else []
    phase_ids: set[str] = set()
    for phase in phases:
        if not isinstance(phase, dict) or not phase.get("prompt"):
            problems.append(f"{name}: phases 条目缺少 prompt")
            continue
        pid = str(phase.get("id", ""))
        if pid in phase_ids:
            problems.append(f"{name}: phases.id 重复：{pid}")
        phase_ids.add(pid)
        declared.append(str(phase["prompt"]))

    tools = meta.get("tools") or []
    for tool in tools if isinstance(tools, list) else []:
        if isinstance(tool, dict) and tool.get("path"):
            declared.append(str(tool["path"]))
        else:
            problems.append(f"{name}: tools 条目缺少 path")

    for rel_s in declared:
        try:
            rel = _safe_relative(rel_s)
        except ValueError as exc:
            problems.append(f"{name}: 声明路径非法 {rel_s!r}: {exc}")
            continue
        p = skill_dir / Path(*rel.parts)
        if not p.is_file() or p.stat().st_size == 0:
            problems.append(f"{name}: 声明文件不存在或为空：{rel_s}")

    try:
        _read_skill_md(skill_dir)
    except (OSError, ValueError) as exc:
        problems.append(f"{name}: {exc}")
    return problems


def check_sources(suite: dict | None = None) -> list[str]:
    """校验 suite.yaml、skill.json、声明文件、白名单和待打包内容安全。"""
    problems: list[str] = []
    try:
        suite = suite or load_suite()
    except Exception as exc:
        return [f"suite.yaml 加载失败：{type(exc).__name__}: {exc}"]

    suite_meta = suite.get("suite") if isinstance(suite.get("suite"), dict) else {}
    for key in ("name", "version", "description_zh", "description_en"):
        if not suite_meta.get(key):
            problems.append(f"suite.yaml suite.{key} 缺失")
    prefix = str(suite_meta.get("skill_prefix", "tanli-"))

    build_cfg = suite.get("build") if isinstance(suite.get("build"), dict) else {}
    hosts = build_cfg.get("hosts") or list(SUPPORTED_HOSTS)
    if not isinstance(hosts, list) or not hosts:
        problems.append("build.hosts 必须是非空列表")
    else:
        for h in hosts:
            if h not in SUPPORTED_HOSTS:
                problems.append(f"build.hosts 含未知平台：{h}")
    max_file_bytes = build_cfg.get("max_file_bytes", 5 * 1024 * 1024)
    if not isinstance(max_file_bytes, int) or max_file_bytes <= 0:
        problems.append("build.max_file_bytes 必须是正整数")
        max_file_bytes = 5 * 1024 * 1024

    members = suite.get("members") if isinstance(suite.get("members"), list) else []
    if not members:
        problems.append("suite.yaml members 为空或非列表")
        return problems

    seen_names: set[str] = set()
    seen_paths: set[str] = set()
    for member in members:
        if not isinstance(member, dict):
            problems.append(f"成员条目不是映射：{member!r}")
            continue
        name = str(member.get("name", ""))
        path_s = str(member.get("path", ""))
        if not name or name in seen_names:
            problems.append(f"成员名为空或重复：{name!r}")
        seen_names.add(name)
        if path_s in seen_paths:
            problems.append(f"成员路径重复：{path_s}")
        seen_paths.add(path_s)
        if not KEBAB_RE.fullmatch(name) or not name.startswith(prefix):
            problems.append(f"{name}: 技能名须为带 {prefix} 前缀的 kebab-case")

        skill_dir = ROOT / path_s
        if skill_dir.is_dir():
            problems.extend(_check_skill_declarations(member, skill_dir))
        else:
            problems.append(f"{name}: 技能目录不存在：{path_s}")
            continue

        files, pack_problems = collect_member_files(member, ROOT)
        problems.extend(pack_problems)
        packaged = set(files)
        if skill_dir.is_dir():
            try:
                meta = _load_skill_meta(skill_dir)
            except (OSError, json.JSONDecodeError):
                meta = {}
            required_in_pkg = [meta.get("skill_doc"), meta.get("usage")]
            entry = meta.get("entry") or {}
            if isinstance(entry, dict):
                required_in_pkg.append(entry.get("system_prompt"))
                required_in_pkg.extend(p.get("prompt") for p in entry.get("phases", []) if isinstance(p, dict))
            for tool in meta.get("tools") or []:
                if isinstance(tool, dict):
                    required_in_pkg.append(tool.get("path"))
            for req in required_in_pkg:
                if req and str(req) not in packaged:
                    problems.append(f"{name}: skill.json 声明的运行文件 {req} 未纳入发布白名单")

        for rel_s, p in files.items():
            try:
                size = p.stat().st_size
                if size > max_file_bytes:
                    problems.append(f"{name}: {rel_s} 超过大小上限 {max_file_bytes} 字节")
                    continue
                data = p.read_bytes()
            except OSError as exc:
                problems.append(f"{name}: {rel_s} 读取失败：{exc}")
                continue
            findings = scan_archive_entry(f"{name}/{rel_s}", data)
            if findings:
                rules = ", ".join(sorted({f.rule for f in findings}))
                problems.append(f"{name}: {rel_s} 触发发布安全规则：{rules}")

    for item in suite.get("standalone_projects") or []:
        if not isinstance(item, dict) or not item.get("path"):
            problems.append(f"standalone_projects 条目无效：{item!r}")
            continue
        if not (ROOT / str(item["path"])).is_dir():
            problems.append(f"附属工程目录不存在：{item['path']}")
        if item.get("packaged"):
            problems.append(f"附属工程 {item.get('name')} 标记 packaged: true；当前构建器不打包附属工程")

    return sorted(set(problems))


# 各技能一句话用法提示（随 suite.yaml 成员使用；未登记的成员给通用提示）
_KIMI_USAGE_HINTS = {
    "tanli-trail-blazer": "- 数据探索：'请使用 tanli-trail-blazer 探索这份数据' + 上传 CSV。",
    "tanli-idea-inquisitor": "- 论文审稿：'请使用 tanli-idea-inquisitor 评审以下论文，目标期刊：XXX'。",
    "tanli-preset-analyst": "- 预设分析：'请使用 tanli-preset-analyst 查看可用预设并预检'（catalog → preflight → 审批后执行）。",
    "tanli-cycle-runner": "- 周期运行：'请使用 tanli-cycle-runner 按本 cycle config 启动长短轮周期'（台账/门禁全程留痕）。",
}


def build_kimi(suite: dict, output_dir: Path) -> Path:
    entries: dict[str, str] = {}
    for member in suite["members"]:
        entries.update(_skill_entries(member, "kimi", "", suite=suite))
    member_dirs = "、".join(f"{m['name']}/" for m in suite["members"])
    hints = "\n".join(
        _KIMI_USAGE_HINTS.get(m["name"], f"- {m['name']}: 见该目录 SKILL.md。")
        for m in suite["members"]
    )
    count = len(suite["members"])
    entries["README-INSTALL.txt"] = (
        f"{suite['suite']['name_zh']} Kimi 版安装说明\n"
        "============================\n\n"
        f"1. 解压本包，得到 {count} 个技能目录：{member_dirs}。\n"
        "2. 将全部技能目录复制到本机共享技能目录：\n"
        "   Windows: %userprofile%\\.agents\\skills\\\n"
        "   macOS/Linux: ~/.agents/skills/\n"
        "   （Kimi Code 及共享该目录的 Agent 会自动识别；也可复制到项目级技能目录。）\n\n"
        "用法提示：\n"
        f"{hints}\n"
    )
    out = output_dir / f"tanli-kimi-v{suite['suite']['version']}.zip"
    _write_zip(out, entries)
    return out


def build_dsh(suite: dict, output_dir: Path) -> Path:
    entries: dict[str, str] = {}
    for member in suite["members"]:
        entries.update(_skill_entries(member, "dsh", "plugins/tanli/skills/", suite=suite))
    meta = suite["suite"]
    entries[".agents/plugins/marketplace.json"] = json.dumps({
        "plugins": [{
            "name": "tanli",
            "source": "plugins/tanli",
            "description": meta["description_zh"],
        }]
    }, ensure_ascii=False, indent=2) + "\n"
    entries["plugins/tanli/.codex-plugin/plugin.json"] = json.dumps({"skills": "./skills"}, indent=2) + "\n"
    member_rows = "\n".join(
        "| %s | %s |" % (m["name"], _load_skill_meta(ROOT / m["path"])["description"].replace("|", "｜"))
        for m in suite["members"]
    )
    entries["plugins/tanli/README.md"] = (
        f"# {meta['name_zh']}（DSH 插件）\n\n{meta['description_zh']}\n\n"
        f"## 技能\n\n| 技能 | 说明 |\n|---|---|\n{member_rows}\n\n"
        "本目录为 DSH 插件市场布局：解压后作为 git 仓库推送到你的远端，在 DSH「插件」中添加该仓库地址安装。\n"
        "每个技能的详细用法见其目录内 SKILL.md 与 docs/USAGE.md。\n"
    )
    out = output_dir / f"tanli-dsh-v{meta['version']}.zip"
    _write_zip(out, entries)
    return out


def build_trae(suite: dict, output_dir: Path) -> list[Path]:
    outs: list[Path] = []
    version = suite["suite"]["version"]
    for member in suite["members"]:
        skill = str(member["name"])
        entries = _skill_entries(member, "trae", "", flat=True, suite=suite)
        out = output_dir / f"tanli-trae-{skill.removeprefix('tanli-')}-v{version}.zip"
        _write_zip(out, entries)
        outs.append(out)
    return outs


def build_workbuddy(suite: dict, output_dir: Path) -> Path:
    entries: dict[str, str] = {}
    for member in suite["members"]:
        entries.update(_skill_entries(member, "workbuddy", "skills/", suite=suite))
    meta = suite["suite"]
    entries["connector-meta.json"] = json.dumps({
        "name": meta["name_zh"],
        "name_en": "TANLI Academic Research Suite",
        "description_zh": meta["description_zh"],
        "description_en": meta["description_en"],
        "source": "tanli",
        "version": meta["version"],
        "examples_zh": [
            "请使用 tanli-trail-blazer 探索这份数据，生成几个研究计划供我选择",
            "请用 tanli-idea-inquisitor 评审这篇论文，目标期刊：Water Research",
        ],
        "examples_en": [
            "Use tanli-trail-blazer to explore this dataset and propose research paths",
            "Use tanli-idea-inquisitor to review this paper for Water Research",
        ],
    }, ensure_ascii=False, indent=2) + "\n"
    out = output_dir / f"tanli-workbuddy-v{meta['version']}.zip"
    _write_zip(out, entries)
    return out


def build_packages(
    suite: dict | None = None,
    output_dir: Path | str | None = None,
    hosts: list[str] | None = None,
) -> list[Path]:
    suite = suite or load_suite()
    problems = check_sources(suite)
    if problems:
        raise ValueError("源校验失败：" + "；".join(problems))
    out_dir = Path(output_dir) if output_dir is not None else ROOT / str((suite.get("build") or {}).get("output_dir", "dist"))
    selected = list(hosts or (suite.get("build") or {}).get("hosts") or SUPPORTED_HOSTS)
    if "all" in selected:
        selected = list((suite.get("build") or {}).get("hosts") or SUPPORTED_HOSTS)
    unknown = set(selected) - set(SUPPORTED_HOSTS)
    if unknown:
        raise ValueError(f"未知平台：{sorted(unknown)}")

    outputs: list[Path] = []
    for host in SUPPORTED_HOSTS:
        if host not in selected:
            continue
        if host == "kimi":
            outputs.append(build_kimi(suite, out_dir))
        elif host == "dsh":
            outputs.append(build_dsh(suite, out_dir))
        elif host == "trae":
            outputs.extend(build_trae(suite, out_dir))
        elif host == "workbuddy":
            outputs.append(build_workbuddy(suite, out_dir))
    return outputs


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="TANLI 套件多平台发布包构建（白名单模式）")
    parser.add_argument("command", nargs="?", choices=["build"], default="build", help="缺省即 build")
    parser.add_argument("--check", action="store_true", help="只校验源完整性、白名单与内容安全，不构建 zip")
    parser.add_argument("--host", choices=["all", *SUPPORTED_HOSTS], default="all", help="只构建指定平台（默认 all）")
    parser.add_argument("--output-dir", type=Path, default=None, help="输出目录（默认 suite.yaml 的 dist）")
    args = parser.parse_args(argv)

    try:
        suite = load_suite()
    except Exception as exc:
        print(f"加载 suite.yaml 失败：{exc}", file=sys.stderr)
        return 1

    problems = check_sources(suite)
    if problems:
        print("源校验失败：", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    names = [str(m["name"]) for m in suite["members"]]
    print("源校验通过：", ", ".join(names))
    if args.check:
        return 0

    hosts = None if args.host == "all" else [args.host]
    try:
        outputs = build_packages(suite, args.output_dir, hosts)
    except Exception as exc:
        print(f"构建失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"\n已生成 {len(outputs)} 个发布包 → {outputs[0].parent if outputs else (args.output_dir or 'dist')}/")
    total = 0
    for out in outputs:
        kb = out.stat().st_size / 1024
        total += out.stat().st_size
        print(f"  {out.name}  ({kb:.1f} KB)")
    print(f"  合计 {total / 1024:.1f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
