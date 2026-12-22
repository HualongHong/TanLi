"""技能包完整性测试：skill.json 声明的所有文件必须存在且非空。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_skill_json_valid():
    data = json.loads((ROOT / "skill.json").read_text(encoding="utf-8"))
    assert data["name"] == "tanli-trail-blazer"
    assert data["entry"]["system_prompt"] == "prompts/system-prompt.md"


def test_declared_files_exist():
    data = json.loads((ROOT / "skill.json").read_text(encoding="utf-8"))
    files = [data["skill_doc"], data["entry"]["system_prompt"], data["usage"]]
    files += [p["prompt"] for p in data["entry"]["phases"]]
    files += [t["path"] for t in data["tools"]]
    for f in files:
        path = ROOT / f
        assert path.exists(), f"缺失文件：{f}"
        assert path.stat().st_size > 100, f"文件过小：{f}"


def test_prompts_consistency():
    """system-prompt 引用的阶段提示词应与 skill.json phases 一致。"""
    data = json.loads((ROOT / "skill.json").read_text(encoding="utf-8"))
    sys_prompt = (ROOT / data["entry"]["system_prompt"]).read_text(encoding="utf-8")
    for phase in data["entry"]["phases"]:
        assert phase["prompt"] in sys_prompt or phase["name"] in sys_prompt
