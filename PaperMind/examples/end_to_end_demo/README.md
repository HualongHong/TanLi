# PaperMind 端到端演示

本脚本演示从原始数据到论文终稿的完整工作流。

## 运行

```bash
python examples/end_to_end_demo/run_pipeline.py
```

## 流程

```
A1.1 数据质量 -> A2.1 文献获取 -> A2.2 文献计量 -> A2.3 RAG 构建 ->
A3.1 知识缺口 -> A3.2 Proposal -> A4.1 EDA -> A5.0 框架整合 ->
A6.1 代码生成 -> A7.1 统计审核 -> A8.1 图表生成 ->
A9.x 论文撰写 -> A10.x 终稿生成
```

## 输出

脚本运行后会在 `examples/end_to_end_demo/outputs/end_to_end_demo/` 下生成：

```
outputs/end_to_end_demo/
├── data/raw_data.csv
├── literature/
│   ├── literature_corpus.jsonl
│   ├── bibliometric_report.md
│   ├── topic_clusters.csv
│   └── cooccurrence_matrix.csv
├── protocol/
│   ├── data_profile.json
│   ├── data_quality_report.html
│   ├── eda_report.html
│   ├── eda_findings.md
│   ├── gap_analysis.md
│   ├── comparison_matrix.csv
│   ├── proposal_list.md
│   ├── final_study_protocol.md
│   └── stat_review.md
├── scripts/analysis_script.py
├── figures/
│   ├── eda/
│   └── analysis/
├── figure_data/
│   └── figure_stats_mapping.json
└── manuscript/
    ├── methods.md
    ├── results.md
    ├── discussion.md
    ├── introduction.md
    ├── grounded_theory_framework.md
    ├── abstract.md
    ├── keywords.md
    └── title.md
```

## 说明

- 示例中使用 `mock` LLM 配置，所有文本生成为模板或简单占位。
- 配置真实 LLM API Key 后，可获得更高质量的 narrative summary、proposal 和论文章节。
