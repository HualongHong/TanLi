"""Agent A9.3: 扎根理论深化 Agent.

基于研究发现进行开放式编码、主轴编码和选择性编码，
输出 ``grounded_theory_framework.md``。
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase
from ..llm.client import LLMClientFactory


class GroundedTheoryAgent(AgentBase):
    """A9.3 扎根理论深化 Agent.

    输入:
        - eda_findings.md: str EDA 发现路径
        - model_results.json: str 模型结果路径（可选）
        - gap_analysis.md: str 缺口报告路径（可选）
        - llm_config: dict LLM 配置（可选，默认 mock）
    输出:
        - open_codes.csv
        - axial_codes.csv
        - grounded_theory_framework.md
    """

    agent_id = "A9.3"
    name = "扎根理论深化 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "eda_findings.md": {"type": "string"},
            "model_results.json": {"type": "string"},
            "gap_analysis.md": {"type": "string"},
            "llm_config": {"type": "object"},
        },
        "required": ["eda_findings.md"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "open_codes.csv": {"type": "string"},
            "axial_codes.csv": {"type": "string"},
            "grounded_theory_framework.md": {"type": "string"},
        },
        "required": ["open_codes.csv", "axial_codes.csv", "grounded_theory_framework.md"],
    }
    required_capabilities: List[str] = ["llm", "coding", "theory_building"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        eda_path = inputs.inputs.get("eda_findings.md")
        if not eda_path:
            return self._error("缺少必填输入: eda_findings.md")

        eda_path_obj = Path(eda_path)
        if not eda_path_obj.exists():
            return self._error(f"EDA 发现文件不存在: {eda_path}")

        llm_config = inputs.inputs.get("llm_config", inputs.config.get("llm", {}))

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        manuscript_dir = project_dir / "manuscript"
        manuscript_dir.mkdir(parents=True, exist_ok=True)

        eda_text = eda_path_obj.read_text(encoding="utf-8")

        # 开放式编码
        open_codes = self._open_coding(eda_text)
        open_path = manuscript_dir / "open_codes.csv"
        pd.DataFrame(open_codes).to_csv(open_path, index=False, encoding="utf-8")

        # 主轴编码
        axial_codes = self._axial_coding(open_codes)
        axial_path = manuscript_dir / "axial_codes.csv"
        pd.DataFrame(axial_codes).to_csv(axial_path, index=False, encoding="utf-8")

        # 选择性编码 + 理论框架
        framework = self._build_framework(open_codes, axial_codes, eda_text, llm_config)
        framework_path = manuscript_dir / "grounded_theory_framework.md"
        framework_path.write_text(framework, encoding="utf-8")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={
                "open_codes.csv": str(open_path),
                "axial_codes.csv": str(axial_path),
                "grounded_theory_framework.md": str(framework_path),
            },
            logs=f"扎根理论编码完成：{len(open_codes)} 个开放编码，{len(axial_codes)} 个主轴编码",
            metadata={
                "open_codes": len(open_codes),
                "axial_codes": len(axial_codes),
            },
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )

    @staticmethod
    def _open_coding(text: str) -> List[Dict[str, str]]:
        """从文本中提取关键发现语句作为开放编码。"""
        sentences = re.split(r"[。\n]", text)
        codes: List[Dict[str, str]] = []
        for i, sent in enumerate(sentences):
            sent = sent.strip()
            if len(sent) < 10 or sent.startswith("#") or sent.startswith("-"):
                continue
            # 简单提取包含数字或显著性关键词的句子
            if re.search(r"\d|显著|相关|差异|影响|p\s*[<>=]|OR|HR|β", sent):
                codes.append({
                    "code_id": f"OC{i+1:03d}",
                    "raw_statement": sent,
                    "initial_code": sent[:60],
                })
        return codes[:50]

    def _axial_coding(self, open_codes: List[Dict[str, str]]) -> List[Dict[str, str]]:
        """将开放编码归纳为主轴范畴。"""
        # 简单基于关键词聚类
        categories: Dict[str, List[str]] = {}
        for code in open_codes:
            statement = code["raw_statement"]
            cat = self._categorize(statement)
            categories.setdefault(cat, []).append(code["code_id"])

        axial: List[Dict[str, str]] = []
        for cat, code_ids in categories.items():
            axial.append({
                "category": cat,
                "open_code_ids": "; ".join(code_ids),
                "description": f"包含 {len(code_ids)} 条相关发现",
                "relationship": "association",
            })
        return axial

    @staticmethod
    def _categorize(statement: str) -> str:
        """简单关键词分类。"""
        s = statement.lower()
        if any(k in s for k in ["年龄", "age"]):
            return "人口学特征"
        if any(k in s for k in ["bmi", "体重", "肥胖", "body"]):
            return "体格指标"
        if any(k in s for k in ["性别", "gender", "男女"]):
            return "性别差异"
        if any(k in s for k in ["显著", "p <", "p值", "相关", "关联"]):
            return "统计关联"
        if any(k in s for k in ["缺失", "质量", "异常"]):
            return "数据质量"
        return "其他发现"

    def _build_framework(
        self,
        open_codes: List[Dict[str, str]],
        axial_codes: List[Dict[str, str]],
        eda_text: str,
        llm_config: Dict[str, Any],
    ) -> str:
        """生成扎根理论框架文档。"""
        try:
            client = LLMClientFactory.from_config(llm_config or {"provider": "mock"})
            prompt = (
                "你是一位质性研究专家。请根据以下开放编码和主轴编码结果，"
                "撰写一份扎根理论框架文档（中文 Markdown）。\n\n"
                "开放编码:\n" + "\n".join([f"- {c['code_id']}: {c['raw_statement']}" for c in open_codes[:20]]) + "\n\n"
                "主轴编码:\n" + "\n".join([f"- {c['category']}: {c['description']} ({c['open_code_ids']})" for c in axial_codes]) + "\n\n"
                "请输出包含以下内容的 Markdown：\n"
                "1. 核心范畴（Core Category）\n"
                "2. 主轴范畴及其关系\n"
                "3. 因果/调节/中介关系假设\n"
                "4. 理论框架图的文字描述\n"
            )
            response = client.generate(prompt)
            if response.content.strip():
                return response.content
        except Exception:  # pragma: no cover
            pass

        return self._template_framework(open_codes, axial_codes)

    @staticmethod
    def _template_framework(
        open_codes: List[Dict[str, str]], axial_codes: List[Dict[str, str]]
    ) -> str:
        lines = [
            "# 扎根理论框架",
            "",
            "## 核心范畴",
            "待通过 LLM 生成（当前为模板输出）。",
            "",
            "## 主轴范畴",
        ]
        for c in axial_codes:
            lines.append(f"- **{c['category']}**: {c['description']}")
            lines.append(f"  - 关系: {c['relationship']}")
        lines.extend([
            "",
            "## 开放编码示例",
        ])
        for c in open_codes[:10]:
            lines.append(f"- {c['code_id']}: {c['raw_statement'][:80]}")
        lines.append("")
        lines.append("*本框架由模板生成；配置 LLM 后可获得更深入的理论建构。*")
        return "\n".join(lines)
