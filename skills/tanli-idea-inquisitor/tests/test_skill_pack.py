"""Idea-Inquisitor 技能清单完整性与私有样例隔离测试。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_skill_json_and_declared_files():
    data = json.loads((ROOT / "skill.json").read_text(encoding="utf-8"))
    assert data["name"] == "tanli-idea-inquisitor"
    assert data["skill_doc"] == "SKILL.md"
    assert data["entry"]["system_prompt"] == "prompts/system-prompt.md"

    files = [data["skill_doc"], data["usage"], data["entry"]["system_prompt"]]
    files += [p["prompt"] for p in data["entry"]["phases"]]
    files += [t["path"] for t in data["tools"]]
    for rel in files:
        p = ROOT / rel
        assert p.is_file(), f"缺失文件：{rel}"
        assert p.stat().st_size > 100, f"文件异常小：{rel}"


def test_skill_md_matches_runtime_manifest():
    data = json.loads((ROOT / "skill.json").read_text(encoding="utf-8"))
    skill_md = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert not skill_md.lstrip().startswith("---"), "源 SKILL.md 不应手加 frontmatter"
    assert data["entry"]["system_prompt"] in skill_md
    for phase in data["entry"]["phases"]:
        assert phase["prompt"] in skill_md
    for tool in data["tools"]:
        assert tool["path"] in skill_md


def test_private_manuscripts_and_outputs_stay_out_of_source_tree():
    examples = ROOT / "examples"
    assert not list(examples.glob("*.docx"))
    assert not list(examples.glob("example*.txt"))
    assert not (examples / "SAMPLE_INDEX.md").exists()
    assert not list((ROOT / "tests").glob("*_output.md"))
    assert not list((ROOT / "scripts").glob("test_*.py"))
