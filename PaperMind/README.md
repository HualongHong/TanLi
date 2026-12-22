# PaperMind Suite

AI 论文写作智能体工作流套件，基于《论文智能体工作流项目任务书》（开发过程文档，留存于本地 `dev-docs/`）构建。

## 项目简介

PaperMind Suite 是一个由 **11 个阶段、18 个 Agent 执行单元、6 个人类决策关口** 组成的自动化科研论文生产工作流：

- 数据驱动：从原始数据自动发现研究缺口
- 文献支撑：构建 RAG 知识底座，确保论证有据
- 可重复性：分析脚本自动生成、验证、复现
- 人类在环：关键决策点由人类专家把控，Agent 负责执行与推演

## 开发进度

| 里程碑 | 状态 | 说明 |
|--------|------|------|
| W1 架构就绪 | ✅ | 项目初始化、pyproject.toml、基础目录结构 |
| W2 编排层完成 | ✅ | `core/` 模块：状态机、编排器、上下文、审计日志、消息总线、决策网关 |
| W3 数据 + 文献 | ✅ | **A1.1/A2.1/A2.2/A2.3 已实现并通过测试** |
| W4 研究设计 | ✅ | **A3.1/A3.2/A4.1/A5.0 已实现并通过测试** |
| W5 分析 + 审核 | ✅ | **A6.1/A7.1 已实现并通过测试** |
| W6 输出 + 撰写 | ✅ | **A8.1/A9.1-A9.5 已实现并通过测试** |
| W7 终稿 + 优化 | ✅ | **A10.1-A10.3 已实现并通过测试** |
| W8 集成测试 | ✅ | **FastAPI API 与 Streamlit UI 已实现并通过测试**；Docker 复现、性能优化待进行 |

## 快速开始

```bash
# 1. 安装 Python 依赖（当前环境 Python 3.8+ 已验证）
pip install -r requirements.txt

# 2. （可选）安装 R 依赖
R -e "install.packages(readLines('requirements-r.txt'))"

# 3. 运行测试
pytest

# 4. 启动 API
uvicorn papermind.api.main:app --reload

# 5. 启动 UI
streamlit run src/papermind/ui/streamlit_app.py
```

## 项目结构

```
papermind-suite/
├── src/papermind/        # 主代码包
│   ├── core/             # 编排引擎、状态机、上下文、审计日志
│   ├── agents/           # 18 个 Agent 执行单元
│   ├── r_bridge/         # R 脚本执行与包管理
│   ├── llm/              # LLM / Embedding 客户端
│   ├── rag/              # 向量知识库
│   ├── ui/               # Streamlit 人机交互
│   ├── api/              # FastAPI 接口
│   └── utils/            # 工具函数
├── config/               # 配置与能力注册表
├── tests/                # 测试
└── examples/             # 示例项目
```

## A1.1 数据质量分析 Agent 示例

```python
from pathlib import Path
import pandas as pd
from papermind.project import Project
from papermind.agents import DataQualityAgent
from papermind.core.orchestrator import WorkflowOrchestrator

# 1. 准备数据
df = pd.read_csv("your_data.csv")

# 2. 初始化项目
project = Project("demo", root_dir="outputs")
project.init()

# 3. 编排并运行 A1.1
orch = WorkflowOrchestrator(project.project_dir)
orch.register_agent(DataQualityAgent())
result = orch.run_agent("A1.1", {"input_data_path": "your_data.csv"})

print(result.outputs)
# {
#   "data_quality_report.html": ".../protocol/data_quality_report.html",
#   "data_profile.json": ".../protocol/data_profile.json"
# }
```

输出说明：
- `data_profile.json`：机器可读的数据画像，包含变量类型、缺失率、异常值、VIF 等。
- `data_quality_report.html`：人类可读的可视化质量报告。

## A2.1/A2.2 文献获取与计量 Agent 示例

```python
from papermind.agents import LiteratureCollectionAgent, BibliometricAgent
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project

project = Project("lit_demo", root_dir="outputs")
project.init()
orch = WorkflowOrchestrator(project.project_dir)

# A2.1: 从 WOS Plain Text 或 CSV 导入文献
orch.register_agent(LiteratureCollectionAgent())
orch.run_agent("A2.1", {
    "source_type": "plaintext",
    "input_file": "examples/demo_project/wos_export.txt"
})

# A2.2: 文献计量分析
orch.register_agent(BibliometricAgent())
orch.run_agent("A2.2", {
    "literature_corpus.jsonl": str(project.path("literature") / "literature_corpus.jsonl")
})
```

输出说明：
- `literature_corpus.jsonl`：标准化文献语料。
- `bibliometric_report.md`：计量分析报告（时序、聚类、核心作者/期刊）。
- `topic_clusters.csv`：主题聚类结果。
- `cooccurrence_matrix.csv`：关键词共现矩阵。

## A2.3 RAG 知识库构建 Agent 示例

```python
from papermind.agents import RAGBuilderAgent
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project

project = Project("rag_demo", root_dir="outputs")
project.init()
orch = WorkflowOrchestrator(project.project_dir)

orch.register_agent(RAGBuilderAgent())
result = orch.run_agent("A2.3", {
    "literature_corpus.jsonl": str(project.path("literature") / "literature_corpus.jsonl")
})
print(result.outputs["rag_knowledge_base"])
```

输出说明：
- `rag_knowledge_base/`：向量知识库目录。
  - 默认使用 TF-IDF 轻量索引（无需额外依赖）。
  - 设置 `"use_chroma": True` 可切换为 Chroma + `sentence-transformers` 语义嵌入。

## A4.1 探索性数据分析 Agent 示例

```python
from papermind.agents import EDAAgent
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project

project = Project("eda_demo", root_dir="outputs")
project.init()
orch = WorkflowOrchestrator(project.project_dir)

orch.register_agent(EDAAgent())
orch.run_agent("A4.1", {
    "data_path": "data/raw_data.csv",
    "target_variable": "outcome",
    "feature_variables": ["age", "bmi", "gender"],
    "llm_config": {"provider": "mock"}
})
```

输出说明：
- `eda_report.html`：包含描述统计、相关矩阵、分布图、箱线图/散点图。
- `eda_findings.md`：关键发现的叙事摘要（配置真实 LLM 后可生成更丰富的解读）。

## A3.1/A3.2 知识缺口与 Proposal Agent 示例

```python
from papermind.agents import GapAnalysisAgent, ProposalAgent
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project

project = Project("gap_demo", root_dir="outputs")
project.init()
orch = WorkflowOrchestrator(project.project_dir)

# A3.1: 知识缺口发现
orch.register_agent(GapAnalysisAgent())
orch.run_agent("A3.1", {
    "data_profile.json": str(project.path("protocol") / "data_profile.json"),
    "literature_corpus.jsonl": str(project.path("literature") / "literature_corpus.jsonl"),
    "llm_config": {"provider": "mock"}
})

# A3.2: Proposal 草拟
orch.register_agent(ProposalAgent())
orch.run_agent("A3.2", {
    "gap_analysis.md": str(project.path("protocol") / "gap_analysis.md"),
    "comparison_matrix.csv": str(project.path("protocol") / "comparison_matrix.csv"),
    "llm_config": {"provider": "mock"}
})
```

输出说明：
- `gap_analysis.md`：数据可回答的问题、文献覆盖情况、推荐优先探索的缺口。
- `comparison_matrix.csv`：候选问题与已有文献的对比。
- `proposal_list.md`：按综合得分排序的 candidate proposals。

## A5.0 框架整合 Agent 示例

```python
from papermind.agents import ProtocolAgent
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project

project = Project("protocol_demo", root_dir="outputs")
project.init()
orch = WorkflowOrchestrator(project.project_dir)

orch.register_agent(ProtocolAgent())
orch.run_agent("A5.0", {
    "proposal_list.md": str(project.path("protocol") / "proposal_list.md"),
    "eda_findings.md": str(project.path("protocol") / "eda_findings.md"),
    "gap_analysis.md": str(project.path("protocol") / "gap_analysis.md"),
    "selected_proposal_index": 0,
    "llm_config": {"provider": "mock"}
})
```

输出说明：
- `final_study_protocol.md`：最终研究方案预注册文档，含研究问题、假设、分析模型、检验标准、纳入排除标准等。

## LLM 客户端

```python
from papermind.llm import LLMClientFactory

client = LLMClientFactory.from_config({
    "provider": "kimi",       # 或 openai / anthropic / mock
    "model": "moonshot-v1-128k",
    "api_key": "your-api-key",
    "temperature": 0.3,
})
response = client.generate("请总结以下研究发现...")
print(response.content)
```

支持通过环境变量 `PAPERMIND_LLM_API_KEY` 传入 API Key。

### 使用 DeepSeek 进行真实流程测试

DeepSeek 采用 OpenAI 兼容接口，已在 LLM 工厂中内置支持。

**1. 设置环境变量（推荐）**

```bash
# Linux / macOS
export DEEPSEEK_API_KEY="sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
export PAPERMIND_LLM_PROVIDER="deepseek"
export PAPERMIND_LLM_MODEL="deepseek-chat"

# Windows PowerShell
$env:DEEPSEEK_API_KEY="sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
$env:PAPERMIND_LLM_PROVIDER="deepseek"
$env:PAPERMIND_LLM_MODEL="deepseek-chat"
```

或使用项目提供的模板：

```bash
cp .env.example .env
# 编辑 .env，填入你的 DEEPSEEK_API_KEY
# 模板已带 export 关键字；如手动编写且不带 export，请使用下面的 setup 脚本加载。

# Linux / macOS / Git Bash
source scripts/setup_deepseek_env.sh

# Windows PowerShell
.\scripts\setup_deepseek_env.ps1
```

**2. 在 Agent 参数中指定 DeepSeek**

```python
orch.run_agent("A3.1", {
    "data_profile.json": ".../data_profile.json",
    "literature_corpus.jsonl": ".../literature_corpus.jsonl",
    "llm_config": {
        "provider": "deepseek",
        "model": "deepseek-chat",
        # api_key 会优先从 DEEPSEEK_API_KEY 环境变量读取
    }
})
```

### API Key 安全说明

- **永远不要**将真实 API Key 写入 `config/default_config.yaml`、源代码或提交到 Git。
- `.env` 与 `scripts/setup_deepseek_env.sh` 已加入 `.gitignore`，可放心本地使用。
- `SuiteConfig` 使用 Pydantic `SecretStr` 保护 `llm.api_key`，`model_dump()` 与 `Project.to_dict()` 默认输出脱敏值。
- 审计日志（`audit_trail.jsonl`）仅记录输入的 SHA256 哈希与输出文件路径，不会记录明文 API Key。
- 如需验证，可运行安全测试：`pytest tests/test_api_key_security.py`。

## A6.1/A7.1 代码生成与统计审核 Agent 示例

```python
from papermind.agents import AnalysisCodeAgent, StatReviewAgent
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project

project = Project("analysis_demo", root_dir="outputs")
project.init()
orch = WorkflowOrchestrator(project.project_dir)

# A6.1: 自动生成并执行分析脚本
orch.register_agent(AnalysisCodeAgent())
orch.run_agent("A6.1", {
    "final_study_protocol.md": str(project.path("protocol") / "final_study_protocol.md"),
    "data_path": str(project.path("data") / "raw_data.csv"),
})

# A7.1: 统计审核
orch.register_agent(StatReviewAgent())
result = orch.run_agent("A7.1", {
    "model_results.json": str(project.path("figures") / "analysis" / "model_results.json"),
    "data_path": str(project.path("data") / "raw_data.csv"),
})
print(result.next_recommendation)  # PROCEED 或 REWORK
```

输出说明：
- `analysis_script.py`：可独立运行的分析脚本。
- `model_results.json`：模型系数、OR/CI、p 值等。
- `stat_review.md`：统计审核报告，含 `PASS` 或 `NEEDS_REWORK` 判定。

## A8.1 学术图表生成 Agent 示例

```python
from papermind.agents import FigureAgent
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project

project = Project("figures_demo", root_dir="outputs")
project.init()
orch = WorkflowOrchestrator(project.project_dir)

orch.register_agent(FigureAgent())
orch.run_agent("A8.1", {
    "model_results.json": str(project.path("figures") / "analysis" / "model_results.json"),
    "data_path": str(project.path("data") / "raw_data.csv"),
})
```

输出说明：
- `figures/figure_1_forest_plot.pdf`：主效应森林图。
- `figure_data/figure_1_data.csv`：图表对应的统计支撑数据。
- `figure_data/figure_stats_mapping.json`：图表与数据映射表。

## A9.x/A10.x 论文撰写与终稿 Agent 示例

```python
from papermind.agents import (
    MethodsAgent, ResultsAgent, DiscussionAgent, IntroductionAgent,
    GroundedTheoryAgent, AbstractAgent, KeywordsAgent, TitleAgent
)
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project

project = Project("writing_demo", root_dir="outputs")
project.init()
orch = WorkflowOrchestrator(project.project_dir)

protocol = project.path("protocol") / "final_study_protocol.md"
sections = []

for AgentClass, agent_id in [
    (IntroductionAgent, "A9.5"), (MethodsAgent, "A9.1"),
    (ResultsAgent, "A9.2"), (DiscussionAgent, "A9.4")
]:
    orch.register_agent(AgentClass())
    orch.run_agent(agent_id, {"final_study_protocol.md": str(protocol), "llm_config": {"provider": "mock"}})
    sections.append(str(project.path("manuscript") / f"{AgentClass.section}.md"))

# A9.3 扎根理论
orch.register_agent(GroundedTheoryAgent())
orch.run_agent("A9.3", {"eda_findings.md": str(project.path("protocol") / "eda_findings.md")})

# A10.1-A10.3 终稿
orch.register_agent(AbstractAgent())
orch.run_agent("A10.1", {"sections": sections, "llm_config": {"provider": "mock"}})
orch.register_agent(KeywordsAgent())
orch.run_agent("A10.2", {"sections": sections})
orch.register_agent(TitleAgent())
orch.run_agent("A10.3", {"sections": sections, "llm_config": {"provider": "mock"}})
```

输出说明：
- `manuscript/{methods,results,discussion,introduction}.md`：各论文章节。
- `manuscript/open_codes.csv`、`axial_codes.csv`、`grounded_theory_framework.md`：扎根理论产物。
- `manuscript/abstract.md`、`keywords.md`、`title.md`：终稿要素。

## 端到端完整演示

```bash
python examples/end_to_end_demo/run_pipeline.py
```

该脚本会：
1. 生成示例临床数据集
2. 依次运行 A1.1 → A2.1 → A2.2 → A2.3 → A3.1 → A3.2 → A4.1 → A5.0
3. 继续运行 A6.1 → A7.1 → A8.1 → A9.x → A10.x
4. 在 `examples/end_to_end_demo/outputs/` 下输出完整论文草稿

运行结果包含数据画像、文献语料、研究方案、分析脚本、统计审核、图表、论文章节、摘要、关键词与题名。

## API 服务

PaperMind 提供 FastAPI REST API。

### 启动服务

```bash
uvicorn papermind.api.main:app --reload --port 8000
```

### 主要接口

```bash
# 1. 初始化项目
curl -X POST http://localhost:8000/v1/project/init \
  -H "Content-Type: application/json" \
  -d '{"data_path": "data/raw_data.csv", "project_name": "demo"}'

# 2. 运行 A1.1 数据质量 Agent
curl -X POST http://localhost:8000/v1/project/{project_id}/stage/1/run \
  -H "Content-Type: application/json" \
  -d '{"agent_id": "A1.1", "agent_params": {"input_data_path": "data/raw_data.csv"}}'

# 3. 查询项目状态
curl http://localhost:8000/v1/project/{project_id}/status

# 4. 获取输出文件
curl http://localhost:8000/v1/project/{project_id}/output/data_profile.json

# 5. 提交人类决策
curl -X POST http://localhost:8000/v1/project/{project_id}/human-decision \
  -H "Content-Type: application/json" \
  -d '{"decision_point": "H2", "decision": {"selected_proposal": 0}}'

# 6. 中止项目
curl -X POST http://localhost:8000/v1/project/{project_id}/abort \
  -H "Content-Type: application/json" \
  -d '{"reason": "manual stop"}'
```

完整接口文档可在启动服务后访问：http://localhost:8000/docs

### 通过 API 选择模型

API 默认读取环境变量中的 provider/model。你也可以在初始化项目时覆盖：

```bash
curl -X POST http://localhost:8000/v1/project/init \
  -H "Content-Type: application/json" \
  -d '{
    "data_path": "data/raw_data.csv",
    "project_name": "demo",
    "config": {
      "llm": {
        "provider": "deepseek",
        "model": "deepseek-chat",
        "base_url": "https://api.deepseek.com/v1"
      }
    }
  }'
```

运行 Agent 时也可以针对单个请求指定模型（优先于项目默认）：

```bash
curl -X POST http://localhost:8000/v1/project/{project_id}/stage/3/run \
  -H "Content-Type: application/json" \
  -d '{
    "agent_id": "A3.1",
    "agent_params": {
      "data_profile.json": ".../data_profile.json",
      "literature_corpus.jsonl": ".../literature_corpus.jsonl",
      "llm_config": {
        "provider": "deepseek",
        "model": "deepseek-v4-flash"
      }
    }
  }'
```

> 注意：不要在请求体中传递 `api_key`，继续通过环境变量 `DEEPSEEK_API_KEY` 或 `PAPERMIND_LLM_API_KEY` 提供。

## Streamlit UI

PaperMind 提供基于 Streamlit 的可视化人机交互界面，方便非技术用户逐步运行 Agent、查看项目状态与浏览输出。

### 启动 UI

```bash
streamlit run src/papermind/ui/streamlit_app.py
```

启动后访问：http://localhost:8501

### 使用流程

1. **选择 LLM**：在左侧栏选择 Provider（DeepSeek / Kimi / OpenAI / Anthropic / Local / Mock）和 Model（如 `deepseek-chat`、`moonshot-v1-128k`、`gpt-4o`）。API Key 通过环境变量读取，不在界面中输入。
2. **创建/加载项目**：输入项目名称与数据路径，点击「初始化项目」。
3. **运行 Agent**：在「运行 Agent」标签页选择 Agent，系统会自动填充包含当前 provider/model 的推荐参数，确认后点击「运行」。
4. **查看状态**：在「项目状态」标签页查看当前工作流状态与审计日志。
5. **浏览输出**：在「输出文件」标签页查看、预览或下载项目生成的报告、图表与文稿。

### 支持的 Agent

UI 已注册全部 18 个 Agent，包括：

- 数据质量 `A1.1`
- 文献获取 `A2.1`、文献计量 `A2.2`、RAG 构建 `A2.3`
- 知识缺口 `A3.1`、Proposal `A3.2`、EDA `A4.1`、框架整合 `A5.0`
- 代码生成 `A6.1`、统计审核 `A7.1`、图表生成 `A8.1`
- 方法 `A9.1`、结果 `A9.2`、扎根理论 `A9.3`、讨论 `A9.4`、引言 `A9.5`
- 摘要 `A10.1`、关键词 `A10.2`、题名 `A10.3`

## 双语言支持

- **Python**：默认数据处理、机器学习、通用统计
- **R**：高级统计、特殊领域方法（通过 `r_bridge/` 统一调用，支持 `subprocess` 与 `rpy2` 两种模式）

## 许可证

MIT
