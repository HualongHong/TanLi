# 阶段一：接入、领域预检与公共元数据只读核验（intake-preflight）

目标：明确用户属于哪类预设与哪个入口阶段，形成最小充分输入清单，完成离线预检并识别 G1 决策点。

## 操作步骤

1. 用 `catalog` 与 `inspect --preset <id>` 确认预设 `status`、`entry_stage`、端口与 `certified_parameters`。
   - 若 `status == planned`：向用户清楚说明该子方向本版本仅交付 SPEC 契约与后续路线；如需立即执行 `run` 验证门禁，预期返回 `PRESET_NOT_IMPLEMENTED`，提供可替代的已实现预设（例如扩增子下游三件套已 `implemented`，绝对定量 `seq.absolute.qmp_calibrate` 尚为 `planned`）。
2. 检查输入端口与文件：`.qza` 用纯标准库 zip 检查 UUID、`metadata.yaml` 的 `uuid/type/format`、`checksums.md5` 与 provenance action 列表；不反序列化不可信 pickle。`.qzv` 为终态可视化，不能作为后续计算输入。
3. 领域预检红线（命中 BLOCK 立即停止并给出最小修复方案）：
   - 删失 token（`<0.01`、`ND`）与真正缺失分开计数；单位量纲不同不得直接换算（摩尔↔质量需 `molar_mass_g_mol`）。
   - `diff_abund` 输入 `.qza` provenance 若含 `rarefy`/`core-metrics` → `RAREFIED_TABLE_FOR_DA`；`fixed_effects_formula` 含 `~` 或 `structural_zeros=true` 无 `group` → 预检阻断。
   - `feature_qc` 请求 prevalence 但无对照列 → `DECONTAM_CONTROL_MISSING`。
   - `lcms` 元数据 `batch×group` 交叉设计矩阵秩亏 → `BATCH_GROUP_CONFOUNDED`。
   - `piecewise` SEM 因果图存在有向环 → `RECIPROCAL_LOOP_UNSUPPORTED`。
4. 公共渠道查询：先 `connectors preflight` 看脱敏请求预览。STAC 查询注意 PC 纯日期区间需 RFC3339 或显式 `expand_dates=true`；OpenAlex/Crossref 必须给检索条件（拒绝无界全库拉取）；NCBI 不填假邮箱。未经用户明确要求加 `--online` 不发起任何在线请求。
5. 本地与 ISA 数据：`connectors fetch --connector source.local_dropzone` 生成带 SHA-256 的 `DatasetManifest`（自动跳过 `.env`）；手填来源导入标 `user_reported_manual_download`；`isa-inspect` 用 `s_`/`a_` 节点名图可达性连接样本与 assay，**绝不按行号 merge**。
6. 形成 G1 报告：列出数据禀赋（去标识计数、ID 交集、对照可用性、实验单元列），提出 G1 选项（通过进入计划 / 限定范围 / 补充元数据后重检），等待人类决策。
