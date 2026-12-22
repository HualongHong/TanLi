# 示例数据

- `demo_health.csv`：300 行 × 9 列的**合成模拟**横断面体检数据（心血管风险因素研究场景），可入库并随发布包分发。
  - 故意包含数据质量问题供技能演示：`income` 缺失约 30%，`bmi` 含一个录入错误值（97.3）。
  - 与 `prompts/phase1-data-understanding.md`、`prompts/phase3-proposals.md` 中的示例片段对应。
- 根 `.gitignore` 默认忽略所有 `*.csv`，只对 `**/examples/` 下的小型样例显式放行；`tests/test_data_profile.py` 会校验该样例可完整画像。

快速画像（在本技能根目录执行）：

```bash
python3 src/data_profile.py examples/demo_health.csv --format markdown
```

> 本目录只允许放合成或已获公开授权的小样例。真实科研数据请留在仓库外的私有工作目录或本地忽略目录，不要提交到 Git。
