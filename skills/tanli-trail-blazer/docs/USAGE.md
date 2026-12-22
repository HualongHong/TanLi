# Trail-Blazer 使用手册

## 快速开始

### 1. 生成数据画像（本地执行）

技能不要求代码执行环境，但推荐先在本地生成数据画像，把统计摘要交给模型：

```bash
python src/data_profile.py examples/demo_health.csv --format markdown
```

- `--format json`：结构化输出，供程序消费；
- `--format markdown`：人类可读画像，直接粘贴给宿主 Agent。
- 画像只含统计量；原始数据始终留在本地。

### 2. 启动技能对话

```text
请使用 Trail-Blazer 探索这份数据。领域背景：心血管风险因素研究。
[粘贴 data_profile.py 的输出，或在宿主支持时直接上传 CSV]
```

随后按阶段推进：

| 阶段 | 内容 | 人类决策点 |
|------|------|------------|
| 1 | 数据理解摘要 + 质量分级 🟢🟡🔴 | 🟡/🔴 时：清洗后进入 / 限定问题域 / 中止（G1） |
| 2 | EDA 发现清单（证据 + 置信度） | 可对某条发现要求深挖 |
| 3 | 3-5 个 proposal（各附压力测试与 1-5 评级） | 可要求重新生成 |
| 4 | 路径对比表 | **必须**：选择 / 否决（给理由）/ 全部否决 |
| 5 | 研究计划书 | 可要求修订（V2、V3...） |

### 3. 维护探索日志（可选，多轮迭代时推荐）

```python
from src.trail_log import TrailLog

log = TrailLog("logs/trail-log-demo_health.md", dataset_id="demo_health")
log.init({"n_rows": 300, "n_cols": 9, "columns": "patient_id,age,...",
          "sha256": "<data_profile.py 输出的 SHA-256>"}, domain="心血管流行病学")

log.append_run(
    "R1", quality_grade="🟡", g1_decision="清洗后进入",
    proposal_ratings={"P1": {"问题价值": 3, "数据支撑": 3, "新颖性潜力": 2, "可行性": 3}},
    human_decisions=["选择 P1，否决 P2：分层后样本量不足"],
    plan_version="V1",
)
```

## 关键约定

- **隐私**：原始数据不进日志；日志只记数据指纹（行数、列数、列名、SHA-256）。
- **评级**：1-5 分以顶刊标准衡量，3 分即"有明显问题"。
- **衔接**：计划书定稿后，可用 Idea-Inquisitor 对其假设与证伪条件做审稿预演。

## 运行测试

测试只运行本地单元测试，不调用任何模型 API，也不需要 `.env`：

```bash
python -m venv .venv
# macOS / Linux：
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -m pytest -q

# Windows PowerShell：
# .venv\Scripts\python -m pip install -r requirements.txt
# .venv\Scripts\python -B -m pytest -q
```

`examples/demo_health.csv` 是随源码与发布包分发的合成演示数据（300 行 × 9 列）。真实科研数据只在你本地处理，不要放进技能源码目录或提交 Git。
