# 阶段二：RunPlan 物化、压力测试设计与人类 G1/G2/G3 审批（plan-review）

目标：把所有可调参数与运行时版本锁定成不可含糊的 `RunPlan`，把领域争议转化为显式的敏感性变体，并取得绑定 `plan_sha256` 的人类审批。

## 关键规则

1. 参数物化：未在 `parameters_schema` 声明的键报 `UNKNOWN_PARAMETER`；声明了但不在 `certified_parameters` 的参数报 `UNSUPPORTED_PARAMETER`（绝不静默忽略）。默认值只取清单中明确写出的默认，并为每个阈值标注来源（`standard`/`manufacturer`/`literature`/`lab_sop`/`heuristic`/`user_declared`）。
2. 扩增子 G2 重点确认项：
   - 引物策略：`cutadapt_primers`（确认引物序列或 `primer_preset`，R2 `front_r` 方向 IUPAC 前缀匹配率（`front_r` 为 R2 5' 端起始序列本身，不隐式反向互补））还是 `primers_already_removed`（必须 G2 确认审计记录）。
   - DADA2 截断与合并：`trunc_len_f/r`（去引物后位置；固定片段须过 `trunc_f + trunc_r - max_insert_after_primer >= min_overlap` 预检，ITS 等变长片段不硬套固定公式）、`min_overlap`（≥4 插件约束，<12 标启发告警）、`max_ee`。
   - 分类器：`pretrained_sklearn`（默认 SILVA 144 V4，核对 SHA-256/MD5 与隔离 GNUPGHOME GPG 验签，sklearn 版本匹配）/`vsearch_consensus`/`train_local_nb`（测试参考强制 `test_reference: true`）。文献对全长 NB 分类器在特定扩增子区域的表现存在不同观点，报告中说明训练区域与目标区域是否匹配。
   - 污染与细胞器：`decontam` 方法所需的浓度列/对照列就绪，是否剔除候选特征与是否剔除叶绿体/线粒体（光合/微生物席样本叶绿体可能是真信号）由 G1/G2 明确选择。
   - 多样性与 DA：显式 `sampling_depth`（说明被丢弃样本清单与非随机丢失风险；多样性抽平文献支持/反对观点并列）、预登记 `sensitivity_sampling_depth` 与未抽平敏感性；DA 的 `target_contrast`（目标变量、水平 vs `reference_level`）与协变量/`random_effects_formula`。
3. 其他模态 G2 重点：
   - ICP-MS：规则包名称与 `threshold_source`；`standard` 规则必须已核对官方标准原文页码（EPA 6020B 需核对 PDF 原文条款），其余标 `lab_sop` 或 `heuristic`。
   - LC-MS：`ppm` 与 `peakwidth` 必须显式给（仪器分辨率与色谱峰宽来源）；默认 `group_blind_correspondence=true`；确认 `batch×group` 非混杂；QC LOESS 只在 QC run_order 支撑域插值不外推。
   - 光谱/统计：SUVA 光程与 DOC 来源、PARAFAC `k` 与拆半对数、GLM 参考水平/事件水平/多重检验族、GAM `method=REML` 与 `k`、SEM 估计器/缺失策略兼容矩阵。
4. 调用 `plan` 物化 `RunPlan` 后，向人类展示：计划哈希（前 16 位加完整落盘路径）、物化参数、输入 SHA-256、环境锁哈希、DAG、必须审批的 gate 列表与每个 gate 的候选 `option_id`。
5. 人类确认后用 `approve --gate <G> --option-id <opt>` 写入审批账本。说明：本地账本哈希链提供篡改可发现性而非数字签名身份认证；任何输入/参数/环境锁改动都必须重新 `plan` 和重新 `approve`。
