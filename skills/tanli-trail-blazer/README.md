# tanli-trail-blazer（数据探索与研究路径生成）

> 探骊寻珠，Trail-Blazer 开路。

面向“手上有数据集、尚不确定研究路径”的场景：先做数据画像与质量分级，再推进有证据约束的 EDA，生成多个经压力测试的研究计划 proposal，由研究者选择路径并形成研究计划书。

- **技能入口**：[SKILL.md](SKILL.md)
- **使用手册**：[docs/USAGE.md](docs/USAGE.md)
- **开发规划**：留存于本地 `dev-docs/skills/tanli-trail-blazer/PLAN.md`（开发过程文档，不入库）
- **清单**：[skill.json](skill.json)

## 特点

- 运行时工具 `src/data_profile.py`、`src/trail_log.py` 仅使用 Python 标准库；模型推理由宿主 Agent 承担，技能运行本身不需要 API key。
- 明确人类决策关口：数据质量 G1（清洗/限定/中止）和路径选择/否决都由研究者拍板。
- 探索日志只记录数据指纹（行列数、列名、SHA-256）和决策摘要，不记录原始数据行。
- 配套合成示例 `examples/demo_health.csv`（300 × 9）可公开分发；真实数据不要放入本目录或提交 Git。

## 测试

```bash
# 在本目录的隔离 venv 中（仅测试需要 pytest）
python -B -m pytest tests -q
```

测试覆盖数据画像、IQR 异常值、质量分级、探索日志追加/对比/压缩、`skill.json` 完整性，以及合成示例数据画像。
