# tanli-preset-analyst 使用指南

本指南位于技能发布包内，链接只指向包内文件：入口 [SKILL.md](../SKILL.md)、元数据 [skill.json](../skill.json)、预设目录 [presets/catalog.json](../presets/catalog.json)。

## 1. 环境与安装边界

- 本技能的 `catalog`、`inspect`、`preflight`、`connectors preflight`、本地导入适配器、ISA 解析、`plan`、`approve`、`import-results`、`review`、`export-evidence` 以及 `evolve` 回放与审批状态机只依赖 Python ≥ 3.8 标准库。
- 真正执行计算预设（`run` / `run-bundle`）需要外部独立工程 `preset-runner` 安装好的三类运行时（通过 `runner_config.json` 指向，默认位于 `~/.local/share/tanli-preset-analyst/config/runner_config.json`）：
  1. Python 3.12 `uv` 虚拟环境（由 `preset-runner/uv.lock` 锁定）。
  2. 官方 QIIME 2 `2026.10` `qiime2` 发行版 conda 前缀（保持官方原样不额外装包，供 `qiime` CLI 与自带 R 包 `mgcv`/`vegan`/`ANCOMBC`/`decontam`/`jsonlite` 使用）。
  3. R 4.5 扩展 conda 前缀（或拆分前缀），含 `lavaan`、`DHARMa`、`piecewiseSEM`、`lme4`、`ALDEx2`、`xcms`、`mzR`、`jsonlite`。
- SILVA 144 V4 分类器 `.qza` 缓存于外部缓存目录，公钥导入隔离的 `GNUPGHOME`（不污染默认 `~/.gnupg`，且 `gpg.conf` 禁用自动联网取钥）。

## 2. 常用 CLI 命令（stdout 只输出一个 JSON）

```bash
# 查看预设清单与 21 个 implemented ID
python3 -B src/preset_cli.py catalog

# 查看某预设契约参数子集与后验
python3 -B src/preset_cli.py inspect --preset seq.amplicon.diff_abund

# 离线预检（不联网）
python3 -B src/preset_cli.py preflight --preset core.ingest_profile \
  --inputs '{"data_file":"/path/to/table.csv"}' --params '{"domain":"generic"}'

# 物化计划（写入 <work-dir>/plans/<plan_id>/run-plan.json）
python3 -B src/preset_cli.py plan --request request.json --work-dir /path/to/work

# 审批 G1/G2（--plan 默认账本为同目录 decisions.jsonl，可用 --ledger 指定）
python3 -B src/preset_cli.py approve --plan /path/to/run-plan.json --gate G2 --option-id approve_plan

# 执行（先核对审批链、输入哈希与环境锁哈希）
python3 -B src/preset_cli.py run --plan /path/to/run-plan.json --work-dir /path/to/work

# 回传核验、审查与证据包导出
python3 -B src/preset_cli.py import-results --plan /path/to/run-plan.json --result-dir /path/to/result
python3 -B src/preset_cli.py review --plan /path/to/run-plan.json --run-result /path/to/run-result.json --out-dir /path/to/review
python3 -B src/preset_cli.py export-evidence --plan /path/to/run-plan.json --run-result /path/to/run-result.json \
  --review /path/to/review/review_report.json --out-dir /path/to/evidence
```

对 `planned` 预设执行 `python3 -B src/preset_cli.py run --preset <planned_id>` 会返回非零退出码，stdout JSON 的 `error.code` 为 `PRESET_NOT_IMPLEMENTED`。

## 3. 扩增子 QIIME 2 默认链说明

- 输入配对 FASTQ 目录（`.fastq.gz`）：建议同时提供显式配对表（`pairing_manifest`，列 `sample_id,forward,reverse` 或上游三列 V2 `sample-id,filename,direction`）。运行器按显式配对关系配对并流式核对 R1/R2 条数、read ID 和序列/质量等长，不按文件名中间数字猜配对；同一 `sample_id` 对应多个 R1 或 R2 直接报错而非覆盖。
- 引物顺序：默认先 `cutadapt trim-paired`（`front_f`/`front_r` 或 `primer_preset="SILVA_515F_806R"`，桥接层为 5' 锚定加 `^`，`front_r` 为 R2 5' 端起始序列本身（Cutadapt `-G` 惯例，不隐式反向互补）；显式传 `--p-times`）再 `dada2 denoise-paired`。若输入确实已去引物，传 `primer_mode="primers_already_removed"` 并走 G2 人工确认。
- 下游连接：差异丰度只接受未抽平 `FeatureTable[Frequency]` `.qza`；`core-metrics-phylogenetic` 产生的 `rarefied_table.qza` 若试图传入 `diff_abund`，会因其 provenance 中含 `rarefy` 而被预检拒绝。
- 样本 metadata：请准备不含直接身份标识的 `sample-id` 列；桥接层生成规范化 `qiime-metadata.tsv`（含 `#q2:types` 行，整数型 ID/组别自动标 `categorical`），原文件保持不变。

## 4. 公共连接器与本地适配器

- 6 个只读公共连接器：`source.stac.search`、`source.ena.metadata`、`source.mgnify.v2_catalog`、`source.ncbi_sra.metadata`、`source.openalex.works`、`source.crossref.works`。
  - 默认离线：`connectors preflight --connector <id> --query '<json>'` 只输出规范化参数与脱敏 URL 预览。
  - 联网必须显式加 `--online`：`connectors fetch --connector source.openalex.works --query '{"search":"lignin PARAFAC","per_page":5}' --online --out-dir /path/out`。
  - 产出 `source-snapshot.json`（符合 `source-snapshot-v1` Schema）与规范化 JSON `items.json`；分页达到预算或遇 `offset` 安全上限时标 `partial_truncated=true` 并给 `PARTIAL_TRUNCATED` 标记。
  - 若凭证环境变量存在（如 `OPENALEX_API_KEY`、`NCBI_API_KEY`），请求时可发送给对应上游，但所有落盘 URL 与日志里的凭证参数一律写成 `REDACTED`。
- 2 个本地适配器：`source.local_dropzone`（目录哈希清单，跳过 `.env`）与 `source.manual_manifest_import`（手填 URL/DOI 标 `user_reported_manual_download`、`api_verified=false`）。可用 `isa-inspect --dir <ISA目录>` 解析 `s_`/`a_` 表节点图连接。
