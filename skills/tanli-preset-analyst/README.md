# tanli-preset-analyst — 探骊多模态预设数据分析仙姑

面向七类数据分析与数据治理任务的预设接口技能：数据接入与治理、测序（默认 QIIME 2 2026.10 原生扩增子链）、质谱、公共地理、紫外/荧光光谱、统计模型（GLM/GAM/ML/SEM）与公共数据挖掘渠道。

## 快速入口

- 入口文档：[SKILL.md](SKILL.md)
- 使用指南：[docs/USAGE.md](docs/USAGE.md)
- 预设目录：[presets/catalog.json](presets/catalog.json)
- 统一 CLI（纯标准库、stdout 只输出 JSON）：`python3 -B src/preset_cli.py catalog`

本技能 `src/` 仅使用 Python 标准库（Python ≥ 3.8）；重型计算（QIIME 2 2026.10 官方 conda 环境、Python 3.12 uv 环境、R 4.5 扩展环境）全部安装在仓库外用户目录，由独立工程 `preset-runner`（套件 `standalone_projects` 登记，`packaged: false`）承载。测试位于 `skills/tanli-preset-analyst/tests/`（离线、不进入发布包）。

## 21 个已实现原子预设与 25 个规划预设

- `implemented`（21）：`core.ingest_profile`、`core.crossmodal_align`、`core.cv_design`、`seq.amplicon.feature_qc`、`seq.amplicon.diversity`、`seq.amplicon.diff_abund`、`seq.amplicon.raw_qc_denoise`、`ms.icpms.cal_qc`、`ms.mzml.ingest_qc`、`ms.lcms.untargeted_preprocess`、`geo.stac_discover_extract`、`geo.landsat_c2_sr_prep`、`geo.sentinel2_sr_prep`、`spectra.uvvis.qc_index`、`spectra.eem.parafac`、`spectra.plate_fluor.enzyme_kinetics`、`stat.glm`、`stat.gam`、`stat.ml`、`stat.sem.cb`、`stat.sem.piecewise`。
- `planned`（25）：SPEC 提供完整契约与清单，调用 `run` 返回非零及 `error.code="PRESET_NOT_IMPLEMENTED"`，绝不输出假结果。

## GitHub QIIME 2 skill 借鉴与许可致谢（均为 MIT）

本技能与 `preset-runner` 在设计与测试经验上参考了以下公开 MIT 许可项目，并已对照 QIIME 2 2026.10 官方源码与本地 `--help` 纠正其中过时或有误之处：

1. `K-Dense-AI/scientific-agent-skills`（commit `157fc7be3a4b6784821be0b58fa19d69b26990e0`，路径 `skills/qiime2-amplicon/`，MIT）：参考 V2 manifest 三列绝对路径、流式 R1/R2 read ID 与长度/Phred 字符核对、引物前缀匹配率、全新输出目录与 `commands.json` 审计、`validate --level max` 与保留率分母区分等工程实践。修正其 `2026.7.\d+` 全插件 patch 硬编码与 `q2cli version` 检查（2026.10 `qiime info` 实际为 `rachis-cli version`，且无 `q2cli` 键），并将其未显式传 `--p-times` 的 cutadapt 调用改为显式传 `--p-times 1`（本机 2026.10 `--help` 显示其默认值为 1，显式传参用于锁定 provenance，而非默认值被移除）。
2. `AlterLab-IEU/AlterLab-Academic-Skills`（commit `ef837de0630953922228d16e20f41ca160a8c187`，路径 `skills/bioinformatics/alterlab-qiime2-amplicon/`，MIT）：参考免安装 QIIME 用标准库 zipfile 读取 `.qza` `metadata.yaml` 与 `provenance/**/action/action.yaml` 的思路（本实现增加 zip-slip/符号链接/解压大小上限保护）与 R1/R2 配对思路。纠正其 `feature-table summarize` 误用 `--m-sample-metadata-file`（2026.10.1 正确参数为 `metadata` → `--m-metadata-file`）以及 `make_manifest.py` 用 dict 推导静默覆盖重复 `sample_id` 的问题（本实现重复即报错）。
3. `GPTomics/bioSkills`（commit `d91ed3d563019e649dc854c56ccd62551359488a`，`microbiome/` 下 `qiime2-workflow`、`diversity-analysis`、`differential-abundance`、`taxonomy-assignment` 等，MIT）：吸收 artifact 语义类型与 provenance 规则、`#q2:types` 防整数 ID 变连续协变量、抽平悄悄丢失低深度样本与三旋钮风险、QIIME log2 Shannon 与 Hill 换算、PERMANOVA 配 `betadisper`、DA 多方法共识（不合并 p、ANCOM-BC2 holm 默认与伪计数稳健、ALDEx2 `we.eBH`+effect、相对≠绝对、稀疏表 DESeq2 零均值陷阱）等方法学警示，并在文献分歧处并列呈现来源观点而非一刀切。

官方 `q2-dada2` 测试夹具（BSD-3-Clause）用于运行器离线基准测试（许可见运行器 `THIRD_PARTY_NOTICES.md`）；SILVA 144 V4 分类器来自 arb-silva.de 官方发布并按官方 GPG 公钥验签。
