"""手动付费评测脚本公共工具：导入无副作用，密钥与 OpenAI SDK 仅在真实调用时加载。"""
from __future__ import annotations

import os
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
SUITE_ROOT = next(
    (p for p in SKILL_ROOT.parents if (p / "suite.yaml").is_file()),
    SKILL_ROOT.parents[1],
)
LOCAL_DATA_ROOT = SUITE_ROOT / "local-data" / "tanli-idea-inquisitor"
DEFAULT_PAPER = LOCAL_DATA_ROOT / "examples" / "example1.txt"
DEFAULT_VISION_DOCX = LOCAL_DATA_ROOT / "examples" / "example2.docx"
DEFAULT_INNOVATION = LOCAL_DATA_ROOT / "inputs" / "innovation_statement.md"
DEFAULT_FINAL_INPUTS = LOCAL_DATA_ROOT / "inputs" / "final_inputs.md"
OUTPUT_DIR = SKILL_ROOT / "outputs" / "manual"


def load_local_env() -> None:
    """优先技能目录 .env，再用仓库根 .env 补缺；未安装 python-dotenv 时沿用进程环境变量。"""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    for env_path in (SKILL_ROOT / ".env", SUITE_ROOT / ".env"):
        if env_path.is_file():
            load_dotenv(env_path, override=False)


def api_key() -> str:
    load_local_env()
    key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("PAPERMIND_LLM_API_KEY")
    if not key or key.startswith("your_"):
        raise RuntimeError(
            "未配置有效 DEEPSEEK_API_KEY（或 PAPERMIND_LLM_API_KEY）。"
            "请复制根目录 .env.sample 为 .env 后填写；.env 严禁提交 Git。"
        )
    return key


def make_client_and_model():
    key = api_key()
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("缺少 openai 包；请在技能隔离 venv 中安装 requirements.txt") from exc
    base_url = os.getenv("PAPERMIND_LLM_BASE_URL", "https://api.deepseek.com/v1")
    model = os.getenv("PAPERMIND_LLM_MODEL", "deepseek-v4-pro")
    return OpenAI(api_key=key, base_url=base_url), model


def chat_completion(system: str, user: str, max_tokens: int = 4000) -> str:
    client, model = make_client_and_model()
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=0.3,
        max_tokens=max_tokens,
    )
    return response.choices[0].message.content or ""


def read_required_text(path: Path | str) -> str:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(
            f"缺少本地私有样例：{p}\n"
            "请将其放入 local-data/ 对应位置或用命令行参数指定路径；不要提交到 Git。"
        )
    return p.read_text(encoding="utf-8")


def load_prompts(*names: str) -> str:
    parts = []
    for name in names:
        filename = name if name.endswith(".md") else f"{name}.md"
        parts.append(read_required_text(SKILL_ROOT / "prompts" / filename))
    return "\n\n".join(parts)


def resolve_output(custom: Path | str | None, default_name: str) -> Path:
    return Path(custom) if custom is not None else OUTPUT_DIR / default_name


def write_output(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def report_dry_run(label: str, system: str, user: str, extra: str = "") -> int:
    suffix = f"；{extra}" if extra else ""
    print(
        f"[DRY-RUN OK] {label}: system_chars={len(system)}, user_chars={len(user)}"
        f"（未调用 API、未打印文稿内容{suffix}）"
    )
    return 0
