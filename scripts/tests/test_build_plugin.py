"""build_plugin 白名单、清单解析、平台格式与确定性测试。"""
import copy
import json
import posixpath
import re
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import build_plugin as bp  # noqa: E402
import check_git_safety as safety  # noqa: E402

EXPECTED_ZIP_NAMES = {
    "tanli-kimi-v0.1.0.zip",
    "tanli-dsh-v0.1.0.zip",
    "tanli-trae-idea-inquisitor-v0.1.0.zip",
    "tanli-trae-trail-blazer-v0.1.0.zip",
    "tanli-trae-preset-analyst-v0.1.0.zip",
    "tanli-trae-cycle-runner-v0.1.0.zip",
    "tanli-workbuddy-v0.1.0.zip",
}


def test_mini_parser_matches_load_suite(monkeypatch):
    text = (ROOT / "suite.yaml").read_text(encoding="utf-8")
    mini = bp._mini_parse_suite(text)
    assert mini["suite"]["version"] == "0.1.0"
    assert mini["build"]["hosts"] == ["kimi", "dsh", "trae", "workbuddy"]
    assert mini["build"]["max_file_bytes"] == 5242880
    assert mini["members"][0]["include_dirs"] == ["prompts", "src"]
    assert mini["standalone_projects"][0]["packaged"] is False

    monkeypatch.setitem(sys.modules, "yaml", None)
    fallback_loaded = bp.load_suite()
    assert fallback_loaded == mini
    assert fallback_loaded["members"] == mini["members"]


def test_check_sources_clean():
    assert bp.check_sources() == []


def _assert_clean_release_entries(names: list[str]) -> None:
    banned_names = {
        ".env", ".envrc", "PLAN.md", "INITIAL_SPEC.md", "REQUIREMENTS.md",
        "项目规划书.md", "技能初始设定书.md", "requirements.txt", "pytest.ini",
        "SAMPLE_INDEX.md", "DEV_LOG.md",
    }
    for name in names:
        parts = name.split("/")
        assert "tests" not in parts, f"tests 目录混入发布包：{name}"
        assert "task_issues" not in parts and "loop_engineering" not in parts
        assert parts[-1] not in banned_names, f"开发/配置文件混入发布包：{name}"
        assert not name.endswith((".docx", ".pdf", "_output.md", ".pyc")), name
        assert "example1.txt" not in name and "example2.txt" not in name and "example3.txt" not in name


def test_build_packages_whitelist_formats_and_determinism(tmp_path):
    out1 = tmp_path / "build1"
    out2 = tmp_path / "build2"
    paths1 = bp.build_packages(output_dir=out1)
    paths2 = bp.build_packages(output_dir=out2)
    assert {p.name for p in paths1} == EXPECTED_ZIP_NAMES
    assert {p.name for p in paths2} == EXPECTED_ZIP_NAMES

    by_name2 = {p.name: p.read_bytes() for p in paths2}
    for p1 in paths1:
        assert p1.read_bytes() == by_name2[p1.name], f"重复构建非确定性：{p1.name}"
        assert safety.scan_zip(p1) == [], f"发布包安全扫描失败：{p1.name}"

        with zipfile.ZipFile(p1) as zf:
            names = zf.namelist()
            _assert_clean_release_entries(names)

    with zipfile.ZipFile(out1 / "tanli-kimi-v0.1.0.zip") as zf:
        names = zf.namelist()
        assert "tanli-trail-blazer/SKILL.md" in names
        assert "tanli-idea-inquisitor/SKILL.md" in names
        assert "tanli-preset-analyst/SKILL.md" in names
        example_entries = {n for n in names if "/examples/" in n}
        assert example_entries == {
            "tanli-trail-blazer/examples/README.md",
            "tanli-trail-blazer/examples/demo_health.csv",
            "tanli-cycle-runner/examples/README.md",
        }
        for skill in ("tanli-trail-blazer", "tanli-idea-inquisitor", "tanli-preset-analyst",
                      "tanli-cycle-runner"):
            text = zf.read(f"{skill}/SKILL.md").decode("utf-8")
            assert text.startswith("---\n")
            fm_end = text.index("\n---\n", 4)
            fm = text[4:fm_end]
            assert f"name: {skill}" in fm
            assert "version:" in fm and "description:" in fm and "language:" in fm
            assert text[fm_end + 5:].lstrip("\r\n").startswith("# ")
        csv_text = zf.read("tanli-trail-blazer/examples/demo_health.csv").decode("utf-8")
        assert len(csv_text.splitlines()) == 301

    with zipfile.ZipFile(out1 / "tanli-dsh-v0.1.0.zip") as zf:
        names = zf.namelist()
        assert ".agents/plugins/marketplace.json" in names
        mkt = json.loads(zf.read(".agents/plugins/marketplace.json").decode("utf-8"))
        assert mkt["plugins"][0]["name"] == "tanli"
        plugin_json = json.loads(zf.read("plugins/tanli/.codex-plugin/plugin.json").decode("utf-8"))
        assert plugin_json == {"skills": "./skills"}
        assert "plugins/tanli/skills/tanli-trail-blazer/SKILL.md" in names
        assert "plugins/tanli/skills/tanli-preset-analyst/SKILL.md" in names
        dsh_readme = zf.read("plugins/tanli/README.md").decode("utf-8")
        assert "| tanli-preset-analyst |" in dsh_readme
        assert not any(n.startswith("plugins/tanli/skills/tanli-idea-inquisitor/examples/") for n in names)

    for short in ("trail-blazer", "idea-inquisitor", "preset-analyst", "cycle-runner"):
        with zipfile.ZipFile(out1 / f"tanli-trae-{short}-v0.1.0.zip") as zf:
            names = zf.namelist()
            assert "SKILL.md" in names and "skill.json" in names and "docs/USAGE.md" in names
            assert not any(n.startswith(f"tanli-{short}/") for n in names)
            skill_md = zf.read("SKILL.md").decode("utf-8")
            fm = skill_md[4:skill_md.index("\n---\n", 4)]
            assert "name:" in fm and "description:" in fm and "version:" not in fm

    with zipfile.ZipFile(out1 / "tanli-workbuddy-v0.1.0.zip") as zf:
        meta = json.loads(zf.read("connector-meta.json").decode("utf-8"))
        assert meta["source"] == "tanli" and meta["version"] == "0.1.0"
        assert "mcpServers" not in meta
        assert "skills/tanli-idea-inquisitor/SKILL.md" in zf.namelist()
        assert "skills/tanli-preset-analyst/SKILL.md" in zf.namelist()


def test_check_only_and_selective_host_cli(tmp_path):
    check_dir = tmp_path / "should-not-be-created"
    assert bp.main(["--check", "--output-dir", str(check_dir)]) == 0
    assert not check_dir.exists()

    trae_dir = tmp_path / "trae-only"
    assert bp.main(["build", "--host", "trae", "--output-dir", str(trae_dir)]) == 0
    assert {p.name for p in trae_dir.glob("*.zip")} == {
        "tanli-trae-idea-inquisitor-v0.1.0.zip",
        "tanli-trae-trail-blazer-v0.1.0.zip",
        "tanli-trae-preset-analyst-v0.1.0.zip",
        "tanli-trae-cycle-runner-v0.1.0.zip",
    }

    kimi_dir = tmp_path / "kimi-only"
    assert bp.main(["--host", "kimi", "--output-dir", str(kimi_dir)]) == 0
    assert [p.name for p in kimi_dir.glob("*.zip")] == ["tanli-kimi-v0.1.0.zip"]


def test_check_sources_rejects_dotenv_even_before_file_read():
    suite = copy.deepcopy(bp.load_suite())
    idea = next(m for m in suite["members"] if m["name"] == "tanli-idea-inquisitor")
    idea["include_files"].append(".env")
    problems = bp.check_sources(suite)
    assert any(".env" in p for p in problems)


def test_check_sources_requires_declared_runtime_files_in_whitelist():
    suite = copy.deepcopy(bp.load_suite())
    trail = next(m for m in suite["members"] if m["name"] == "tanli-trail-blazer")
    trail["include_dirs"].remove("src")
    problems = bp.check_sources(suite)
    assert any("src/data_profile.py" in p and "未纳入发布白名单" in p for p in problems)


def test_build_refuses_symlink_like_escape():
    with pytest.raises(ValueError):
        bp._safe_relative("../outside.md")


MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def _relative_link_target(doc_name: str, raw_target: str) -> str | None:
    target = raw_target.strip().split("#", 1)[0]
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1]
    if not target or target.startswith(("http://", "https://", "mailto:")) or "<" in target:
        return None
    base = posixpath.dirname(doc_name)
    resolved = posixpath.normpath(posixpath.join(base, target))
    return resolved


def test_source_public_markdown_links_resolve():
    docs = [ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "local-data/README.md"]
    docs += sorted((ROOT / "docs").glob("*.md"))
    for skill in ("tanli-trail-blazer", "tanli-idea-inquisitor"):
        sdir = ROOT / "skills" / skill
        for rel in ("README.md", "SKILL.md", "docs/USAGE.md", "tests/README.md", "examples/README.md"):
            candidate = sdir / rel
            if candidate.is_file():
                docs.append(candidate)
    for doc in docs:
        assert doc.is_file(), doc
        rel_doc = doc.relative_to(ROOT).as_posix()
        for m in MD_LINK_RE.finditer(doc.read_text(encoding="utf-8")):
            target = _relative_link_target(rel_doc, m.group(1))
            if target is None:
                continue
            assert not target.startswith("../"), f"{rel_doc} 链接越出仓库：{target}"
            assert (ROOT / target).exists(), f"{rel_doc} 死链：{target}"


def test_links_inside_release_packages_resolve(tmp_path):
    out = tmp_path / "dist"
    bp.build_packages(output_dir=out)
    for zp in out.glob("*.zip"):
        with zipfile.ZipFile(zp) as zf:
            entries = set(zf.namelist())
            for name in entries:
                if not name.endswith(".md"):
                    continue
                text = zf.read(name).decode("utf-8")
                for m in MD_LINK_RE.finditer(text):
                    target = _relative_link_target(name, m.group(1))
                    if target is None:
                        continue
                    assert not target.startswith("../"), f"{zp.name}!/{name} 链接越出包：{target}"
                    assert target in entries, f"{zp.name}!/{name} 指向包外死链：{target}"
