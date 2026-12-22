# Demo Project - PaperMind Suite

本示例展示如何使用 A1.1 数据质量分析 Agent 生成数据画像与质量报告。

## 运行

```bash
python examples/demo_project/run_a11.py
```

## 输出

脚本运行后会在 `examples/demo_project/outputs/demo_project/` 下创建：

```
outputs/demo_project/
├── protocol/
│   ├── data_profile.json         # 机器可读数据画像
│   └── data_quality_report.html  # 可视化质量报告
├── logs/
│   ├── audit_trail.jsonl         # 审计日志
│   └── events.jsonl              # 消息总线事件
└── context.json                  # 共享上下文
```

## 数据说明

`raw_data.csv` 为虚构的临床研究数据集，包含 300 条记录和以下变量：

- `patient_id`: 患者编号（离散）
- `age`: 年龄（连续）
- `gender`: 性别（分类）
- `bmi`: 体重指数（连续）
- `systolic_bp` / `diastolic_bp`: 血压（连续）
- `smoking`: 吸烟状态（分类）
- `income`: 收入（连续，含人为缺失）
- `outcome`: 结局指标（二分类）
