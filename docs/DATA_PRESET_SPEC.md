# TANLI 数据分析仙姑（tanli-preset-analyst / preset-runner）开发规范（SPEC）

- 文档版本：`v0.1.0`（对应套件 `suite.yaml` `version: "0.1.0"`、成员 `tanli-preset-analyst` `version: "0.1.0"`）。
- 适用工程：`skills/tanli-preset-analyst`（纯 Python 标准库契约/编排/连接器/治理/演化内核，打包进宿主技能包）与 `preset-runner`（独立重型运行时工程，`suite.yaml` `standalone_projects` `packaged: false`，不进技能 zip）。
- 配套调研报告：`docs/DATA_PRESET_RESEARCH.md`（卡点、源码行号审计、公共 API 实测、GitHub 三 QIIME2 skill 逐文件审计、分级引用）。
- 编写原则：**一切以本机真实源码、真实 Schema 文件、真实锁定运行时与实测输出为准**。本文所有 46 张契约卡片直接读取 `presets/<id>.json`，13 个 JSON Schema 与实例直接读取/构建并经 Draft 2020-12 `jsonschema` 与技能纯标准库校验器双重验证；机器可读状态块由 `preset-runner/scripts/verify_goal.py` 与 `catalog.json`、runner `get_plugin_registry()` 三方强一致性核对。

## 1. 定位、范围与机器可读契约索引

### 1.1 “数据分析仙姑”理念的可执行定义

本系统将“严谨、证据优先、自我演化”落成五条不可协商的工程约束：
1. **计算真实**：21 个 `implemented` 原子预设全部映射到（含 M1 原 20 个与 2026-12-20 新增 `spectra.plate_fluor.enzyme_kinetics`） `preset-runner` 真实计算插件（QIIME 2 2026.10 CLI、扩展 R 4.5 包、QIIME 自带 R 包或锁定 Python 科学栈），严禁 mock 返回值或硬编码统计量冒充分析；25 个 `planned` 预设只提供契约与治理边界，`run` 一律返回非零退出码且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`。
2. **先审后跑、哈希绑定审批**：人类审批记录写入 `human-decision-v1` 哈希链账本并绑定 `plan_sha256`；执行前复核计划自哈希、输入内容哈希（防 TOCTOU 时间窗篡改）与环境锁文件哈希，缺审批或哈希变动一律拒绝。
3. **NOT_EVALUABLE 永不等于 PASS**：污染评分不可估、DOC 缺失、坐标缺失、Moran's I 未评估、饱和 d-separation 不可检验等情况输出 `None` 与 `NOT_EVALUABLE`，在 `review` 中触发 `WARN_HUMAN` 而非 `PASS`；审查只看结构化 JSON，永不解析 Markdown 文本（直接纠正 PaperMind 全文子串 `NEEDS_REWORK` 误判）。
4. **血缘与单位诚实**：QIIME 原生 `.qza/.qzv/provenance` 全程保留；导出原生 TSV/CSV 明确打 `provenance_dropped_export` 与父 `.qza` UUID；组成性相对份额不得宣称为绝对细胞量增加；单位换算走白名单量纲转换。
5. **半自动有界自我演化**：只允许候选补丁在临时副本的 `src/`、`r/` 白名单路径改动，回放用 pristine golden/evaluator 与隐藏扰动种子并监测运行时篡改；晋升 canary、canary 晋升 stable、回滚均需独立哈希绑定人类审批，回滚自动隔离问题版本并计算受影响运行血缘闭包。

### 1.2 机器可读状态索引块（解析契约）

下列四个 `json` 块供自动化脚本直接 `json.loads` 解析（无注释、无 NaN/Infinity）。本文其余所有 `json` 围栏块**均为 JSON 对象（dict）**，**全文仅此第 3 块为顶层 JSON 数组**，内容为精确 21 个 `implemented` 原子预设 ID（M1 原 20 个 + 新增 1 个；集合比较与顺序无关）：
第 1 块：对象形式 `implemented_preset_ids`（与 `catalog.json` 中 `status == "implemented"` 的原子预设集合、runner `get_plugin_registry()` 键集合三方严格相等）。
```json
{
  "implemented_preset_ids": [
    "core.ingest_profile",
    "core.crossmodal_align",
    "core.cv_design",
    "seq.amplicon.feature_qc",
    "seq.amplicon.diversity",
    "seq.amplicon.diff_abund",
    "seq.amplicon.raw_qc_denoise",
    "ms.icpms.cal_qc",
    "ms.mzml.ingest_qc",
    "ms.lcms.untargeted_preprocess",
    "geo.stac_discover_extract",
    "geo.landsat_c2_sr_prep",
    "geo.sentinel2_sr_prep",
    "spectra.uvvis.qc_index",
    "spectra.eem.parafac",
    "spectra.plate_fluor.enzyme_kinetics",
    "stat.glm",
    "stat.gam",
    "stat.ml",
    "stat.sem.cb",
    "stat.sem.piecewise"
  ]
}
```

第 2 块：`preset_status_table`（全部 46 个原子预设 ID 到 `implemented` 或 `planned` 的完整映射）。
```json
{
  "preset_status_table": {
    "core.crossmodal_align": "implemented",
    "core.cv_design": "implemented",
    "core.ingest_profile": "implemented",
    "geo.crs_grid_support_audit": "planned",
    "geo.gee_plan_and_run": "planned",
    "geo.landsat_c2_sr_prep": "implemented",
    "geo.maup_sensitivity": "planned",
    "geo.qgis_model_run": "planned",
    "geo.r_spatial_pipeline": "planned",
    "geo.sentinel2_sr_prep": "implemented",
    "geo.stac_discover_extract": "implemented",
    "gov.datalake_lakehouse_plan": "planned",
    "gov.metadata_isa_mixs": "planned",
    "ms.fticr.formula_assign": "planned",
    "ms.gcms.deconv_ri_qc": "planned",
    "ms.icpms.cal_qc": "implemented",
    "ms.it.cid_lcmo_annotate": "planned",
    "ms.lcms.untargeted_preprocess": "implemented",
    "ms.msi.region_qc": "planned",
    "ms.msmms.qc": "planned",
    "ms.mzml.ingest_qc": "implemented",
    "ms.tof.lockmass_adc_qc": "planned",
    "public.literature_corpus_mining": "planned",
    "public.multiomics_crosswalk": "planned",
    "seq.absolute.qmp_calibrate": "planned",
    "seq.amplicon.diff_abund": "implemented",
    "seq.amplicon.diversity": "implemented",
    "seq.amplicon.feature_qc": "implemented",
    "seq.amplicon.raw_qc_denoise": "implemented",
    "seq.amplicon.sepp_insertion": "planned",
    "seq.longread.assemble_polish": "planned",
    "seq.longread.basecall_demux": "planned",
    "seq.longread.hifi_ccs_qc": "planned",
    "seq.metagenome.assembly_mag": "planned",
    "seq.metagenome.profile": "planned",
    "spectra.chemometrics_calibrate": "planned",
    "spectra.eem.parafac": "implemented",
    "spectra.plate_fluor.enzyme_kinetics": "implemented",
    "spectra.uvvis.qc_index": "implemented",
    "stat.gam": "implemented",
    "stat.glm": "implemented",
    "stat.ml": "implemented",
    "stat.multivariate_eco": "planned",
    "stat.sem.cb": "implemented",
    "stat.sem.piecewise": "implemented",
    "stat.sem.pls": "planned"
  }
}
```

第 3 块：裸数组形式 `implemented_preset_ids`（全文唯一顶层数组 JSON 块）。
```json
[
  "core.ingest_profile",
  "core.crossmodal_align",
  "core.cv_design",
  "seq.amplicon.feature_qc",
  "seq.amplicon.diversity",
  "seq.amplicon.diff_abund",
  "seq.amplicon.raw_qc_denoise",
  "ms.icpms.cal_qc",
  "ms.mzml.ingest_qc",
  "ms.lcms.untargeted_preprocess",
  "geo.stac_discover_extract",
  "geo.landsat_c2_sr_prep",
  "geo.sentinel2_sr_prep",
  "spectra.uvvis.qc_index",
  "spectra.eem.parafac",
  "spectra.plate_fluor.enzyme_kinetics",
  "stat.glm",
  "stat.gam",
  "stat.ml",
  "stat.sem.cb",
  "stat.sem.piecewise"
]
```

第 4 块：平台其他能力索引（连接器、本地适配器、配方、Schema 清单；连接器与适配器通过各自 API/CLI 调用，不计入原子预设 `run` 注册表）。
```json
{
  "platform_capability_index": {
    "remote_connector_ids": [
      "source.stac.search",
      "source.ena.metadata",
      "source.mgnify.v2_catalog",
      "source.ncbi_sra.metadata",
      "source.openalex.works",
      "source.crossref.works"
    ],
    "local_adapter_ids": [
      "source.local_dropzone",
      "source.manual_manifest_import"
    ],
    "recipe_ids": [
      "recipe.amplicon_feature_exploration",
      "recipe.crossmodal_gam_glm",
      "recipe.eem_uv_parafac",
      "recipe.public_meta_preflight"
    ],
    "schema_files": [
      "dataset-manifest-v1.schema.json",
      "evidence-bundle-v1.schema.json",
      "evolution-candidate-v1.schema.json",
      "human-decision-v1.schema.json",
      "preset-manifest-v1.schema.json",
      "provenance-bundle-v1.schema.json",
      "quality-metric-v1.schema.json",
      "review-report-v1.schema.json",
      "run-plan-v1.schema.json",
      "run-request-v1.schema.json",
      "run-result-v1.schema.json",
      "sample-metadata-v1.schema.json",
      "source-snapshot-v1.schema.json"
    ],
    "runner_plugin_count": 21
  }
}
```

### 1.3 七大用户领域与目录 `category`、卡片编排映射

`catalog.json` 的 46 个原子预设覆盖 8 个 `category` 标签。为与用户的七大领域一一对应，本文把 `core`（3 个数据接入/跨模态对齐/CV 设计底座预设）并入第 5 类“常用统计分析”的方法设计层统一给出契约卡片，并在第 6/7 类分别给出治理与公共挖掘的已实现软件底座规范；46 张卡片**不重不漏**覆盖全部 46 个 ID：
| 用户领域（对应卡片章节） | 子方向范围 | 原子预设数 | implemented | planned | implemented ID 列表 |
|---|---|---|---|---|---|
| 1. 测序数据分析 | 扩增子、宏基因组、三代长读、绝对定量 | 11 | 4 | 7 | `seq.amplicon.diff_abund`, `seq.amplicon.diversity`, `seq.amplicon.feature_qc`, `seq.amplicon.raw_qc_denoise` |
| 2. 质谱数据分析 | ICP-MS、LC-MS、GC-MS、MS/MS(MSxMS)、TOF-MS、FT-ICR-MS、离子阱、MSI | 9 | 3 | 6 | `ms.icpms.cal_qc`, `ms.lcms.untargeted_preprocess`, `ms.mzml.ingest_qc` |
| 3. 公共地理数据分析 | GEE、QGIS、R 空间栈、STAC、Landsat C2、Sentinel-2、CRS 与 MAUP | 8 | 3 | 5 | `geo.landsat_c2_sr_prep`, `geo.sentinel2_sr_prep`, `geo.stac_discover_extract` |
| 4. 光谱数据分析 | UV-Vis 吸光度/指数、荧光 EEM-PARAFAC、化学计量学定量、酶标仪荧光动力学土壤酶活 | 4 | 3 | 1 | `spectra.eem.parafac`, `spectra.uvvis.qc_index`, `spectra.plate_fluor.enzyme_kinetics` |
| 5. 常用统计分析（含跨模态/CV 设计底座 core） | GLM/GAM、CB-SEM/Piecewise/PLS-SEM、机器学习、多元生态、显式对齐与防泄漏 CV | 10 | 8 | 2 | `core.crossmodal_align`, `core.cv_design`, `core.ingest_profile`, `stat.gam`, `stat.glm`, `stat.ml`, `stat.sem.cb`, `stat.sem.piecewise` |
| 6. 数据治理框架（含元数据/湖仓底座） | ISA-Tab/MIxS 元数据图、数据湖/湖仓规划、政策与血缘（底座代码已实现） | 2 | 0 | 2 | （本类原子预设暂无 implemented，底座能力见正文） |
| 7. 公共数据挖掘渠道 | 文献/跨库 accession 挖掘规划（6 远程连接器 + 2 本地适配器已实现） | 2 | 0 | 2 | （本类原子预设暂无 implemented，底座能力见正文） |

计数核对：implemented = 4(seq) + 3(ms) + 3(geo) + 3(spectra) + 8(stat 5 + core 3) = **21**；planned = 7 + 6 + 5 + 1 + 2 + 2(gov) + 2(public) = **25**；总计 **46**。

## 2. 全部 46 个原子预设契约卡片

每张卡片字段直接来自 `skills/tanli-preset-analyst/presets/<id>.json`（`additionalProperties` 与参数 Schema 原样保留）。参数表中的 **certified** 列表示该参数是否在当前 `certified_parameters` 子集内：**未列入 `certified_parameters` 的参数即使在 `parameters_schema.properties` 中出现，调用 `preflight` 也会以 `UNSUPPORTED_PARAMETER` 显式阻断，绝不静默忽略或偷换默认值**（`preflight.py`）。参数 Schema 根节点 `additionalProperties: false`，未知参数报 `UNKNOWN_PARAMETER`。

### 2.1 领域一：测序数据分析（category=seq，11 个）

#### C-01 `seq.absolute.qmp_calibrate` — 绝对定量锚定 qPCR/ddPCR 扩增子份额校准（MIQE 2.0）（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.absolute.qmp_calibrate` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `seq` / `planned_preflight` |
| `runtime` | {"engine": "mixed", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| load_anchor_csv | true | SPEC 契约声明输入端口（load_anchor_csv） | 详见 SPEC 契约卡片 |
| feature_table_qza | true | SPEC 契约声明输入端口（feature_table_qza） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| qpcr_ct_efficiency | json/table | 规划输出端口契约（未实现） |
| anchored_counts | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.absolute.qmp_calibrate",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "绝对定量依赖载体/内标提取回收率假设，不得无条件宣称细胞绝对浓度真值",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset seq.absolute.qmp_calibrate` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | load anchor 类型（流式细胞计数总细胞、已知细胞数内标 spike-in、qPCR/dPCR 标准曲线或外标加标）、标准曲线斜率/截距/效率约束、样本湿重/干重质量与含水率、16S 拷贝数校正开关与来源、内标回收率下限 |
| 目标上游工具与运行时归属 | uv Python 3.12（scipy/statsmodels 已完成）+ 可选 QIIME 导出特征计数作为输入（明确 provenance_dropped_export 与锚点表 join） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 模拟已知绝对细胞密度（如 1e8 cells/g）与不同 16S 拷贝数群落：内标回收校正后绝对负荷估计误差 <15%（设定目标区间并标注统计容差来源），相对比例乘负荷与绝对计数一致性闭合、单位链 cells/g_dry ↔ copies/mL 换算往返误差 <1e-12、标准曲线效率超出可接受区间告警/阻断 |

#### C-02 `seq.amplicon.diff_abund` — QIIME ANCOM-BC2（BH+diff_robust）主方法与 ALDEx2 敏感性共识差异丰度（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.amplicon.diff_abund` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `seq` / `feature_table` |
| `runtime` | {"engine": "mixed", "profile": "qiime2-2026.10+aldex2", "qiime_family": "2026.10", "oci_ref": "quay.io/qiime2/qiime2:2026.10@sha256:8a2d14be88c39c22b605ace8aa3abd0adf3564f1c371df7baddbf6783b67188b"} |
| 参数根 `additionalProperties` / `required` | `False` / `['target_contrast']` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| table | true | 未抽平 FeatureTable[Frequency] .qza | 原始整数计数表（拒抽平表） |
| metadata | true | 样本 metadata TSV/CSV | 含目标对比列与协变量 |
| taxonomy | false | FeatureData[Taxonomy] .qza | 用于 tabulate/da-barplot |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| ancombc2_output_qza | qza | FeatureData[ANCOMBC2Output] |
| diff_abund_report | json | 目标对比系数切片、diff_robust 与 ALDEx2 共识及 sensitivity_consistency |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `target_contrast` | object | true | true | —（无默认，必填时须显式给） | — |
| `fixed_effects_formula` | string | false | true | —（无默认，必填时须显式给） | — |
| `random_effects_formula` | string | false | true | —（无默认，必填时须显式给） | — |
| `model_spec` | object/string | false | true | —（无默认，必填时须显式给） | — |
| `reference_levels` | array | false | true | —（无默认，必填时须显式给） | {"items": {"type": "string"}} |
| `prevalence_cutoff` | number | false | true | 0.1 | {"minimum": 0, "maximum": 1} |
| `alpha` | number | false | true | 0.05 | {"maximum": 1, "exclusiveMinimum": 0} |
| `p_adjust_method` | string | false | true | "BH" | ["BH"] |
| `num_processes` | integer | false | true | 4 | {"minimum": 1} |
| `structural_zeros` | boolean | false | true | false | — |
| `group` | string | false | true | —（无默认，必填时须显式给） | — |
| `asymptotic_cutoff` | boolean | false | true | false | — |
| `run_aldex2_sensitivity` | boolean | false | true | true | — |
| `aldex_mc_samples` | integer | false | true | 128 | {"minimum": 16} |
| `aldex_test` | string | false | true | "welch" | ["welch", "t"] |
| `deseq2_fallback` | boolean | false | false | —（无默认，必填时须显式给） | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.amplicon.diff_abund",
    "status": "implemented",
    "threshold_sources": {
      "p_adjust_method": "fdr_bh_explicit_overrides_plugin_holm",
      "alpha": "user_preregistered_0.05"
    },
    "human_gates": [
      "G2"
    ],
    "postchecks": [
      "ancombc2_bh_explicit",
      "diff_robust_slice_preserved",
      "target_contrast_column_selected_by_name",
      "no_cross_tool_p_pooling",
      "rarefied_input_rejected_by_provenance"
    ],
    "sensitivity_variants": [
      {
        "name": "aldex2_we_ebh_effect_consensus",
        "tool": "ALDEx2"
      }
    ],
    "forbidden_claims": [
      "差异丰度是相对份额变化而非绝对细胞量变化（无 load anchor）",
      "禁止跨方法合并 p 值",
      "稀疏表默认不上 DESeq2"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "target_contrast",
      "fixed_effects_formula",
      "random_effects_formula",
      "model_spec",
      "reference_levels",
      "prevalence_cutoff",
      "alpha",
      "p_adjust_method",
      "num_processes",
      "structural_zeros",
      "group",
      "asymptotic_cutoff",
      "run_aldex2_sensitivity",
      "aldex_mc_samples",
      "aldex_test"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["seq.amplicon.diff_abund"]` 注册插件类已实现并在离线 pytest 中有 `test_seq__amplicon__diff_abund_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-03 `seq.amplicon.diversity` — QIIME 系统发育树/core-metrics-phylogenetic + betadisper + 未抽平多样性分析（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.amplicon.diversity` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `seq` / `feature_table_and_tree` |
| `runtime` | {"engine": "qiime2-cli", "profile": "qiime2-2026.10", "qiime_family": "2026.10", "oci_ref": "quay.io/qiime2/qiime2:2026.10@sha256:8a2d14be88c39c22b605ace8aa3abd0adf3564f1c371df7baddbf6783b67188b"} |
| 参数根 `additionalProperties` / `required` | `False` / `['sampling_depth']` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| table | true | 未抽平 FeatureTable[Frequency] .qza | 未抽平特征表 |
| representative_sequences | false | FeatureData[Sequence] .qza（de novo 树需要） | 代表序列 |
| phylogeny | false | Phylogeny[Rooted] .qza（用户提供时） | 有根系统发育树 |
| metadata | true | QIIME metadata（TSV/CSV） | 含分组列与去标识 sample-id |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| core_metrics_dir | qiime_artifact_collection | core-metrics-phylogenetic 全部 .qza/.qzv |
| diversity_report_json | json | dropped_samples、α/β 组间与离散度混杂核查、未抽平敏感性 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `sampling_depth` | integer | true | true | —（无默认，必填时须显式给） | {"minimum": 1} |
| `random_seed` | integer | false | true | 42 | — |
| `n_jobs` | integer | false | true | 4 | {"minimum": 1} |
| `permutations` | integer | false | true | 99 | {"minimum": 9} |
| `metadata_group_column` | string | false | true | "group" | — |
| `formula` | string | false | true | "group" | — |
| `tree_source` | string | false | true | "de_novo_mafft_fasttree" | ["de_novo_mafft_fasttree", "provided_rooted_tree"] |
| `run_alpha_rarefaction` | boolean | false | true | false | — |
| `sensitivity_sampling_depth` | integer | false | true | —（无默认，必填时须显式给） | {"minimum": 1} |
| `unrarefied_sensitivity` | boolean | false | true | true | — |
| `sepp_reference` | string | false | false | —（无默认，必填时须显式给） | — |
| `use_sepp` | boolean | false | false | —（无默认，必填时须显式给） | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.amplicon.diversity",
    "status": "implemented",
    "threshold_sources": {
      "sampling_depth": "user_explicit_g2_no_10000_default",
      "dispersion_check": "vegan_betadisper_permutest"
    },
    "human_gates": [
      "G2"
    ],
    "postchecks": [
      "dropped_samples_explicit_list",
      "alpha_vector_sample_set_equals_rarefied_table",
      "shannon_log2_label_and_hill_q1",
      "betadisper_alongside_permanova",
      "unrarefied_sensitivity_reported"
    ],
    "sensitivity_variants": [
      {
        "name": "second_rarefaction_depth",
        "param": "sensitivity_sampling_depth"
      },
      {
        "name": "unrarefied_braycurtis_shannon",
        "engine": "qiime diversity alpha/beta"
      }
    ],
    "forbidden_claims": [
      "禁止将 rarefied_table.qza 用于差异丰度",
      "禁止把抽平丢弃样本当随机缺失",
      "加权与不加权 UniFrac 分歧不得挑显著者报告"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "sampling_depth",
      "random_seed",
      "n_jobs",
      "permutations",
      "metadata_group_column",
      "formula",
      "tree_source",
      "run_alpha_rarefaction",
      "sensitivity_sampling_depth",
      "unrarefied_sensitivity"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["seq.amplicon.diversity"]` 注册插件类已实现并在离线 pytest 中有 `test_seq__amplicon__diversity_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-04 `seq.amplicon.feature_qc` — QIIME feature-table summarize 与 decontam 评分/审批过滤特征质控（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.amplicon.feature_qc` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `seq` / `feature_table` |
| `runtime` | {"engine": "qiime2-cli", "profile": "qiime2-2026.10", "qiime_family": "2026.10", "oci_ref": "quay.io/qiime2/qiime2:2026.10@sha256:8a2d14be88c39c22b605ace8aa3abd0adf3564f1c371df7baddbf6783b67188b"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| table | true | FeatureTable[Frequency] .qza（或 TSV/BIOM 导入） | 未抽平特征表 |
| metadata | false | 含对照角色与可选浓度列的 metadata | 样本 metadata |
| taxonomy | false | FeatureData[Taxonomy] .qza | 分类表用于细胞器计数 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| feature_table_summary_qzv | qzv | QIIME feature-table summarize 可视化 |
| decontam_scores_qza | qza | decontam-identify 分数表（条件生成） |
| filtered_table_qza | qza | 经 G2 批准剔除后的新表（未批准/无批准剔除则不产） |
| feature_qc_report | json | 库大小/零样本/污染候选/ID 交集报告 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `decontam_method` | string | false | true | "auto" | ["auto", "off", "frequency", "prevalence", "combined"] |
| `control_column` | string | false | true | "is_negative_control" | — |
| `concentration_column` | string | false | true | "dna_concentration" | — |
| `control_indicator` | string/number/boolean | false | true | "true" | — |
| `remove_feature_ids` | array | false | true | [] | {"items": {"type": "string"}} |
| `taxa_filter_organelles` | boolean | false | true | false | — |
| `organelle_patterns` | array | false | true | ["mitochondria", "chloroplast"] | {"items": {"type": "string"}} |
| `generate_taxa_barplot` | boolean | false | true | true | — |
| `split_column` | string | false | false | —（无默认，必填时须显式给） | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.amplicon.feature_qc",
    "status": "implemented",
    "threshold_sources": {
      "decontam_scores": "decontam_default_model_no_fixed_threshold_deletion"
    },
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "summarize_uses_m_metadata_file",
      "original_qza_unchanged_sha256",
      "decontam_scores_not_auto_deleted",
      "no_rarefied_input_for_da"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "decontam-identify 只产分数不可宣称已自动清除污染",
      "无阴性对照时 prevalence 不得硬跑"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "decontam_method",
      "control_column",
      "concentration_column",
      "control_indicator",
      "remove_feature_ids",
      "taxa_filter_organelles",
      "organelle_patterns",
      "generate_taxa_barplot"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["seq.amplicon.feature_qc"]` 注册插件类已实现并在离线 pytest 中有 `test_seq__amplicon__feature_qc_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-05 `seq.amplicon.raw_qc_denoise` — 扩增子原始双端 FASTQ QIIME 2 manifest/cutadapt/DADA2 默认去噪与分类链（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.amplicon.raw_qc_denoise` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `seq` / `raw_fastq` |
| `runtime` | {"engine": "qiime2-cli", "profile": "qiime2-2026.10", "qiime_family": "2026.10", "oci_ref": "quay.io/qiime2/qiime2:2026.10@sha256:8a2d14be88c39c22b605ace8aa3abd0adf3564f1c371df7baddbf6783b67188b"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| fastq_dir | true | SampleData[PairedEndSequencesWithQuality] 原始 gz FASTQ 目录 | 双端 .fastq.gz 文件目录 |
| pairing_manifest | false | 上游 MANIFEST 或配对 CSV（sample_id,forward,reverse） | 显式 R1/R2 配对表（优先级高于文件名推断） |
| metadata | false | QIIME 样本 metadata TSV/CSV | 分类可视化 metadata |
| reference_fasta | false | 参考序列 FASTA（vsearch 模式或本地训练） | vsearch_consensus/train_local_nb 参考 |
| reference_taxonomy | false | 参考 taxonomy（vsearch/train_local_nb） | 参考注释 |
| classifier_qza | false | 用户提供的已验签分类器 .qza | 覆盖默认外部 SILVA 分类器路径 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| table_qza | qza | FeatureTable[Frequency] 未抽平 ASV 表 |
| representative_sequences_qza | qza | FeatureData[Sequence] |
| denoising_stats_qza | qza | SampleData[DADA2Stats] |
| taxonomy_qza | qza | FeatureData[Taxonomy]（run_taxonomy=true 时） |
| summary_json | json | 保留率单调校验、0 保留样本与基准对照 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `primer_mode` | string | false | true | "cutadapt_primers" | ["cutadapt_primers", "primers_already_removed"] |
| `primer_preset` | string | false | true | —（无默认，必填时须显式给） | ["SILVA_515F_806R"] |
| `front_f` | string | false | true | —（无默认，必填时须显式给） | — |
| `front_r` | string | false | true | —（无默认，必填时须显式给） | — |
| `times` | integer | false | true | 1 | {"minimum": 1} |
| `cutadapt_error_rate` | number | false | true | 0.1 | {"minimum": 0, "maximum": 0.5} |
| `cutadapt_minimum_length` | integer | false | true | 50 | {"minimum": 1} |
| `cutadapt_pair_filter` | string | false | true | "any" | ["any", "both", "first"] |
| `discard_untrimmed` | boolean | false | true | true | — |
| `cutadapt_cores` | integer | false | true | 4 | {"minimum": 1, "maximum": 24} |
| `trunc_len_f` | integer | false | true | 0 | {"minimum": 0} |
| `trunc_len_r` | integer | false | true | 0 | {"minimum": 0} |
| `trim_left_f` | integer | false | true | 0 | {"minimum": 0} |
| `trim_left_r` | integer | false | true | 0 | {"minimum": 0} |
| `max_ee_f` | number | false | true | 2.0 | {"exclusiveMinimum": 0} |
| `max_ee_r` | number | false | true | 2.0 | {"exclusiveMinimum": 0} |
| `trunc_q` | integer | false | true | 2 | {"minimum": 0} |
| `min_overlap` | integer | false | true | 12 | {"minimum": 4} |
| `chimera_method` | string | false | true | "consensus" | ["consensus", "pooled", "none"] |
| `pooling_method` | string | false | true | "independent" | ["independent", "pseudo"] |
| `n_threads` | integer | false | true | 4 | {"minimum": 1, "maximum": 24} |
| `run_taxonomy` | boolean | false | true | true | — |
| `classifier_mode` | string | false | true | "pretrained_sklearn" | ["pretrained_sklearn", "vsearch_consensus", "train_local_nb"] |
| `classifier_qza_path` | string | false | true | —（无默认，必填时须显式给） | — |
| `test_reference` | boolean | false | true | false | — |
| `import_input_format` | string | false | true | "PairedEndFastqManifestPhred33V2" | — |
| `run_taxa_barplot` | boolean | false | true | true | — |
| `sepp_insertion` | boolean | false | false | —（无默认，必填时须显式给） | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.amplicon.raw_qc_denoise",
    "status": "implemented",
    "threshold_sources": {
      "cutadapt_error_rate": "cutadapt_dada2_default_0.1",
      "min_overlap": "plugin_min_4_preset_heuristic_12"
    },
    "human_gates": [
      "G1",
      "G2"
    ],
    "postchecks": [
      "validate_level_max_all_qza",
      "denoising_counts_monotone_non_increasing",
      "cutadapt_times_explicit",
      "primer_prefix_orientation_verified"
    ],
    "sensitivity_variants": [
      {
        "name": "no_primer_removal_only_if_g2_asserted",
        "requires": "primers_already_removed+G2"
      }
    ],
    "forbidden_claims": [
      "微型测试参考训练分类器不得宣称真实分类准确度",
      "不得把 pickle 反序列化结果当可信输入（默认验签）",
      "不得把 .qzv 当 action 输入"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "primer_mode",
      "primer_preset",
      "front_f",
      "front_r",
      "times",
      "cutadapt_error_rate",
      "cutadapt_minimum_length",
      "cutadapt_pair_filter",
      "discard_untrimmed",
      "cutadapt_cores",
      "trunc_len_f",
      "trunc_len_r",
      "trim_left_f",
      "trim_left_r",
      "max_ee_f",
      "max_ee_r",
      "trunc_q",
      "min_overlap",
      "chimera_method",
      "pooling_method",
      "n_threads",
      "run_taxonomy",
      "classifier_mode",
      "classifier_qza_path",
      "test_reference",
      "import_input_format",
      "run_taxa_barplot"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["seq.amplicon.raw_qc_denoise"]` 注册插件类已实现并在离线 pytest 中有 `test_seq__amplicon__raw_qc_denoise_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-06 `seq.amplicon.sepp_insertion` — QIIME SEPP 片段插入参考树模式（UniFrac 拓扑敏感性）（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.amplicon.sepp_insertion` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `seq` / `planned_preflight` |
| `runtime` | {"engine": "qiime2-cli", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| representative_sequences_qza | true | SPEC 契约声明输入端口（representative_sequences_qza） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| sepp_tree_qza | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.amplicon.sepp_insertion",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "SEPP 插入丢弃特征数必须显式报告",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset seq.amplicon.sepp_insertion` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 参考全序列与参考树（SEPP 参考 `.qza` 或外部参考路径）、片段长度下限、线程数、未插入特征过滤策略（filter-features 前后表行数闭合） |
| 目标上游工具与运行时归属 | 官方 QIIME 2 2026.10 环境 `fragment-insertion sepp` 与 `fragment-insertion filter-features`（本机锁中 sepp 4.5.6 与 q2-fragment-insertion 2026.10.0 已存在） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 已知落在参考近缘支系上的模拟序列 + 远缘/嵌合噪声序列：插入位置 RF 距离或支系归属正确率核对、未插入 ASV 与 removed-table 数量守恒闭合（n_input = n_kept + n_removed 精确相等）、插入后系统发育多样性与 de novo 树敏感性方向对比 |

#### C-07 `seq.longread.assemble_polish` — 三代/混合基因组组装与多轮抛光质控（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.longread.assemble_polish` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `seq` / `planned_preflight` |
| `runtime` | {"engine": "mixed", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| long_reads_fastq | true | SPEC 契约声明输入端口（long_reads_fastq） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| assembly_fasta | json/table | 规划输出端口契约（未实现） |
| assembly_qc_json | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.longread.assemble_polish",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "组装 N50 高不等于无错误拼接或生物污染已排除",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset seq.longread.assemble_polish` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 组装器（Flye/metaFlye 或 Hifiasm-meta 显式选）、最小覆盖度、polishing 轮数与抛光器版本（Medaka/Polypolish 模型哈希）、BUSCO/完整性参考库版本 |
| 目标上游工具与运行时归属 | 独立长读组装 conda 前缀（仓库外锁定，不入 QIIME 前缀） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 已知环形参考基因组或已知多倍体/重复序列合成参考的长读模拟（含已知错误谱）：组装 contig 与参考比对一致性 ≥99%、polishing 后 Q 值非降、过抛光（over-polishing）导致真实变异丢失率单列报告、覆盖深度直方图多峰提示与单倍型塌陷 flag |

#### C-08 `seq.longread.basecall_demux` — ONT POD5 Dorado 碱基识别与 barcode 拆分（模型/化学/采样率锁定）（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.longread.basecall_demux` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `seq` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| pod5_dir | true | SPEC 契约声明输入端口（pod5_dir） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| demux_fastq_dir | json/table | 规划输出端口契约（未实现） |
| basecall_summary_json | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.longread.basecall_demux",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "R9.4 数据禁用 R10.4 模型；FASTQ 不保留 MM/ML 甲基化修饰标签",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset seq.longread.basecall_demux` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | POD5 目录/文件清单、flowcell 与 pore 型号（R9.4.1 vs R10.4.1 显式匹配 Dorado 模型名）、Dorado 模型文件 SHA-256、basecall 模式（fast/hac/sup）、barcode kit 与 double-end 阈值、最小 Q 值、MM/ML 标签保留开关 |
| 目标上游工具与运行时归属 | 独立 ONT Dorado 运行时（CPU/GPU 显式声明，GPU 不存在时 preflight 明确拒绝 GPU 模式而非静默换模型），模型权重缓存仓库外且哈希锁定 |
| 未来转 `implemented` 的验收真值与性质测试设计 | 模拟已知 barcode 序列的 POD5/合成信号基准或公开许可 POD5 小样：碱基准确率与预期模型匹配、barcode 错拆率 < 阈值、R9.4 数据配 R10.4 模型 preflight 阻断；导出 FASTQ 丢失 MM/ML 修饰标签显式打 provenance_dropped_export 与信息损失标记 |

#### C-09 `seq.longread.hifi_ccs_qc` — PacBio 三代 HiFi/CLR 子读长合并与 lima 引物 barcode 质控（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.longread.hifi_ccs_qc` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `seq` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| subreads_bam_or_fastq | true | SPEC 契约声明输入端口（subreads_bam_or_fastq） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| hifi_reads_fastq | json/table | 规划输出端口契约（未实现） |
| lima_qc_json | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.longread.hifi_ccs_qc",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "HiFi 已是 CCS 共识序列禁止二次 ccs；lima 对称/非对称设计需显式声明",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset seq.longread.hifi_ccs_qc` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 子读最小 passes、最小预计准确度 min_rq（如 0.99 对应 Q20/0.999 对应 Q30 显式选择）、ccs 线程、DADA2 `denoise-ccs` 专用参数与池化模式 |
| 目标上游工具与运行时归属 | QIIME 2 2026.10 环境内 `qiime dada2 denoise-ccs`（已属官方插件能力）或外部 PacBio `ccs`（若外部路径未锁则先只开放 QIIME `denoise-ccs` 路线） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 已知拷贝数与突变位点的模拟环形一致读（含插入缺失与随机错误子读）→ CCS 错误率随 passes 单调不增、低 passes 读取剔除数精确等于过滤条件计数、拒绝用 `denoise-paired` 处理 HiFi 单端一致读 |

#### C-10 `seq.metagenome.assembly_mag` — 宏基因组组装、分箱与 MAG 质量分级（MIMAG）（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.metagenome.assembly_mag` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `seq` / `planned_preflight` |
| `runtime` | {"engine": "mixed", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| clean_reads_dir | true | SPEC 契约声明输入端口（clean_reads_dir） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| mag_fasta_dir | json/table | 规划输出端口契约（未实现） |
| mimag_quality_tsv | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.metagenome.assembly_mag",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "MAG 完整度/污染度未达标不得标高质量基因组",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset seq.metagenome.assembly_mag` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 组装器（MEGAHIT/metaSPAdes）与 k-mer 列表、最小 contig 长度（默认建议 >=1000 bp 显式参数无隐藏默认）、binning 方法组合（MetaBAT2 等）、CheckM2 数据库版本、MIMAG 完整度/污染度阈值 |
| 目标上游工具与运行时归属 | 独立组装/binning conda 前缀（MEGAHIT/metaSPAdes、MetaBAT2、CheckM2）；大内存任务需显式内存与线程预算与超时进程组 |
| 未来转 `implemented` 的验收真值与性质测试设计 | CAMI 风格小型已知菌株混合短读模拟集：组装 contig N50 与比对回收率核对；MAG 完整度+5%×污染度评分单调方向正确、菌株数已知时不伪造新 MAG、CheckM2 版本哈希入 environment_locks |

#### C-11 `seq.metagenome.profile` — 宏基因组短读长去宿主与物种/功能谱生产契约（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `seq.metagenome.profile` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `seq` / `planned_preflight` |
| `runtime` | {"engine": "mixed", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| short_reads_dir | true | SPEC 契约声明输入端口（short_reads_dir） | 详见 SPEC 契约卡片 |
| host_reference_dir | true | SPEC 契约声明输入端口（host_reference_dir） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| taxonomic_profile_tsv | json/table | 规划输出端口契约（未实现） |
| functional_profile_tsv | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "seq.metagenome.profile",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "数据库版本未锁不得跨批次直接合并物种谱",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset seq.metagenome.profile` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 数据库版本与哈希（如 Kraken2/Bracken 或 MetaPhlAn 参考库 release 与索引 SHA-256）、宿主参考索引与去宿主阈值、分类置信度/括号过滤、样本独立单元键 |
| 目标上游工具与运行时归属 | 独立宏基因组 conda 前缀（绝不往 QIIME 前缀装包），kraken2/bracken 或 metaphlan + 本地预置只读数据库索引缓存 |
| 未来转 `implemented` 的验收真值与性质测试设计 | 已知比例合成群落（5–10 已知菌株全基因组 reads 按对数正态混合模拟并混入宿主 reads）→ 属/种级丰度 Pearson/Spearman ≥0.9、未去宿主污染比例告警、低生物量阴性对照标记；拒绝未知数据库哈希与无宿主对照声明自动 clean |

### 2.2 领域二：质谱数据分析（category=ms，9 个）

#### C-12 `ms.fticr.formula_assign` — FT-ICR-MS 超高分辨校准、m_p/m_H 质量约定、含卤 DBE 与公式假阳性过滤（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `ms.fticr.formula_assign` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `ms` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| fticr_peak_table | true | SPEC 契约声明输入端口（fticr_peak_table） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| formula_candidates_csv | json/table | 规划输出端口契约（未实现） |
| ppm_error_distribution_csv | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "ms.fticr.formula_assign",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "分子式候选不等于分子结构确定；跨化合物峰强不直接定量",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset ms.fticr.formula_assign` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | C/H/N/O/S/P（及可选卤素/金属显式开启）上下界、最大 ppm 容差（按 m/z 与校准残差设定）、DBE/RDB 上下界与 Senior 规则开关、H/C 与 O/C 边界、同位素 13C/34S 证据权重、内标校准峰列表 |
| 目标上游工具与运行时归属 | uv Python 3.12 纯 Python 化学计量搜索（结合递归同位素包络模拟，无重型外部依赖） |
| 未来转 `implemented` 的验收真值与性质测试设计 | CHNOPS 化学式枚举器（有界整数网格/分支定界）+ 同位素精细结构合成器：对 500 个已知化学式（覆盖 H/C 0.3–2.5、含 S/P、边界 H/C 值）在零噪声与 ±0.2 ppm 噪声下 top-k 召回率统计并报告置信区间、DBE 与 H 奇偶价态规则（含氮规则 N-rule）单位测试、异戊二烯/芳香 van Krevelen 分类边界固定点精确测试；明确声明同分子式异构体不可由精确质量唯一区分 |

#### C-13 `ms.gcms.deconv_ri_qc` — GC-MS 解卷积、保留指数（LRI 正烷烃 vs Fiehn FAME）与共洗脱 QC（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `ms.gcms.deconv_ri_qc` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `ms` / `planned_preflight` |
| `runtime` | {"engine": "mixed", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| gcms_mzml_dir | true | SPEC 契约声明输入端口（gcms_mzml_dir） | 详见 SPEC 契约卡片 |
| standard_mix_metadata | true | SPEC 契约声明输入端口（standard_mix_metadata） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| deconv_peaks_csv | json/table | 规划输出端口契约（未实现） |
| ri_library_match_csv | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "ms.gcms.deconv_ri_qc",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "不同烷烃标准体系 RI 不可混用；硅氧烷柱流失特征需标记",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset ms.gcms.deconv_ri_qc` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 色谱仪极性与固定液类型、正构烷烃 ladder 文件与保留时间列、RI 算法（温度程序线性 RI 或恒温对数 RI）、解卷积最小信噪比与峰宽、内标列表与 RRT 窗口、柱 bleed m/z 黑名单 |
| 目标上游工具与运行时归属 | uv Python 3.12（numpy/scipy）或扩展 R `TargetSearch`/`metaMS`（需先在 r45-extra 独立变体环境评估锁定） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 合成正构烷烃已知碳数色谱（不同温度程序拉伸因子）+ 已知组分重叠共洗脱峰：RI 计算手算值误差 <1e-6、已知组分 RI 偏差窗口内召回、共洗脱谱解卷积余弦相似度 ≥0.95、柱 bleed 离子不误报为目标物 Level 1 鉴定 |

#### C-14 `ms.icpms.cal_qc` — ICP-MS 校准/内标/漂移/加标/记忆/删失 Tobit 质控与规则包（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `ms.icpms.cal_qc` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `ms` / `icpms_sequence_table` |
| `runtime` | {"engine": "python-uv", "profile": "py312"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| sequence_table | true | ICP-MS 长表 CSV/TSV/Parquet | 每次进样×元素的响应与标液/加标浓度长表 |
| metadata | false | 序列样品级属性（稀释、含水率等） | 可选样品属性表 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| calibration_curves_csv | csv | 逐分析物校准系数与残差 |
| qc_flags_csv | csv | ICV/CCV/CCB/IS/ICS/MS/DUP/rinse 检查结果 |
| icpms_qc_summary | json | 汇总与 Tobit/LOD/2 删失敏感性 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `concentration_unit` | string | false | true | "ug/L" | — |
| `rulepack` | string | false | true | "lab_sop_synthetic" | ["lab_sop_synthetic", "EPA6020B_2014"] |
| `calibration_order` | integer | false | true | 1 | {"minimum": 1, "maximum": 2} |
| `calibration_weighting` | string | false | true | "none" | ["none", "1/x", "1/x2"] |
| `censoring_method` | string | false | true | "tobit_mle" | ["tobit_mle", "drop_lt_report"] |
| `lod2_sensitivity` | boolean | false | true | true | — |
| `moisture_basis` | string | false | true | "none" | ["none", "wet_to_dry"] |
| `moisture_column` | string | false | true | "moisture_fraction" | — |
| `run_order_column` | string | false | true | "run_order" | — |
| `custom_oxygen_msms_mode` | boolean | false | false | —（无默认，必填时须显式给） | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "ms.icpms.cal_qc",
    "status": "implemented",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "rulepack_threshold_source_labeled",
      "tobit_lt_not_treated_as_exact",
      "not_evaluable_when_run_order_missing"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "未核对官方 PDF 原文的阈值不得标 standard",
      "无 run_order 不得输出漂移通过结论"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "concentration_unit",
      "rulepack",
      "calibration_order",
      "calibration_weighting",
      "censoring_method",
      "lod2_sensitivity",
      "moisture_basis",
      "moisture_column",
      "run_order_column"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["ms.icpms.cal_qc"]` 注册插件类已实现并在离线 pytest 中有 `test_ms__icpms__cal_qc_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-15 `ms.it.cid_lcmo_annotate` — 离子阱共振 CID 低质量截止（LMCO 约 28% m/z）条件化碎片注释（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `ms.it.cid_lcmo_annotate` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `ms` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| iontrap_msms_spectra | true | SPEC 契约声明输入端口（iontrap_msms_spectra） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| lcmo_aware_annotations_csv | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "ms.it.cid_lcmo_annotate",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "共振 CID 低 m/z 碎片缺失时不得按高 QqQ 碎片规则误判缺失为不存在",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset ms.it.cid_lcmo_annotate` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 母离子 m/z 列表、仪器激活类型（CID 共振激发 vs HCD/beam-type CID 显式区分）、低质量截止比例 lmc_ratio（CID 经典启发约 0.285，须标注启发来源而非物理常数硬断言）、碎片 m/z 容差 |
| 目标上游工具与运行时归属 | uv Python 3.12 |
| 未来转 `implemented` 的验收真值与性质测试设计 | 合成已知碎片集合与理论 LMCO 截断曲线：低于 `lmc_ratio*mz_parent` 的碎片缺失标记与理论阈值边界（±数值精度）一致、LMCO 不适用于 HCD/beam-type 数据（误用 flag 告警）；对母离子 m/z=1000、LMCO≈28.5% 时 m/z 270 被截断而 m/z 300 保留的边界单位测试 |

#### C-16 `ms.lcms.untargeted_preprocess` — XCMS 非靶向 LC-MS 峰提取/对齐/分组、group-blind 默认与 QC 漂移敏感性（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `ms.lcms.untargeted_preprocess` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `ms` / `untargeted_lcms_mzml` |
| `runtime` | {"engine": "mixed", "profile": "xcms-4.8"} |
| 参数根 `additionalProperties` / `required` | `False` / `['ppm', 'peakwidth']` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| mzml_files_dir | true | 样品 .mzML 文件目录 | 非靶向 LC-MS mzML 目录 |
| metadata | true | 含 file/sample_type/batch/group/run_order 的进样表 | 样品与 QC 进样元数据 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| peak_table_raw_unimputed | parquet/csv | 原始未插补特征矩阵 |
| feature_annotations_csv | csv | m/z、RT、检出率、blank 比与漂移 RSD 摘要 |
| sensitivity_imputed_matrix | csv | 显式 contains_imputed_values:true 的敏感性插补矩阵 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `ppm` | number | true | true | —（无默认，必填时须显式给） | {"maximum": 200, "exclusiveMinimum": 0} |
| `peakwidth` | array | true | true | —（无默认，必填时须显式给） | {"minItems": 2, "maxItems": 2, "items": {"type": "number"}} |
| `snthresh` | number | false | true | 3.0 | — |
| `group_blind_correspondence` | boolean | false | true | true | — |
| `min_fraction` | number | false | true | 0.5 | {"minimum": 0, "maximum": 1} |
| `bw` | number | false | true | 5.0 | {"exclusiveMinimum": 0} |
| `adjust_rt_method` | string | false | true | "obiwarp" | ["obiwarp", "none"] |
| `batch_correction` | string | false | true | "none" | ["none", "qc_loess_interpolate_no_extrapolate"] |
| `qc_label` | string | false | true | "QC" | — |
| `sample_type_column` | string | false | true | "sample_type" | — |
| `batch_column` | string | false | true | "batch" | — |
| `group_column` | string | false | true | "group" | — |
| `run_order_column` | string | false | true | "run_order" | — |
| `file_column` | string | false | true | "file" | — |
| `blank_filter_ratio` | number | false | true | 3.0 | {"exclusiveMinimum": 0} |
| `sample_min_fraction_flag` | number | false | true | 0.5 | {"minimum": 0, "maximum": 1} |
| `legacy_xcmsset_only` | boolean | false | false | —（无默认，必填时须显式给） | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "ms.lcms.untargeted_preprocess",
    "status": "implemented",
    "threshold_sources": {
      "blank_filter_ratio": "heuristic_lab_sop_not_universal_standard",
      "ppm": "user_explicit_instrument_resolution"
    },
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "mzR_reads_all_mzml",
      "group_blind_default",
      "batch_group_confounding_blocked_before_correction",
      "raw_unimputed_and_imputed_matrices_separate",
      "qc_loess_never_extrapolates"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "QC 漂移校正禁止外推支撑域之外",
      "batch×group 混杂未解不得强行 ComBat/LOESS",
      "插补矩阵不得冒称原始观测"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "ppm",
      "peakwidth",
      "snthresh",
      "group_blind_correspondence",
      "min_fraction",
      "bw",
      "adjust_rt_method",
      "batch_correction",
      "qc_label",
      "sample_type_column",
      "batch_column",
      "group_column",
      "run_order_column",
      "file_column",
      "blank_filter_ratio",
      "sample_min_fraction_flag"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["ms.lcms.untargeted_preprocess"]` 注册插件类已实现并在离线 pytest 中有 `test_ms__lcms__untargeted_preprocess_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-17 `ms.msi.region_qc` — 质谱成像 MSI 配准、区域分组与空间自相关鉴别控制（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `ms.msi.region_qc` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `ms` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| imzml_or_msi_dir | true | SPEC 契约声明输入端口（imzml_or_msi_dir） | 详见 SPEC 契约卡片 |
| tissue_mask | true | SPEC 契约声明输入端口（tissue_mask） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| msi_region_summary | json/table | 规划输出端口契约（未实现） |
| spatial_autocorr_qc | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "ms.msi.region_qc",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "像素重复测量不可当独立生物重复",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset ms.msi.region_qc` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 空间像素坐标列与仿射/非刚性配准参数文件、ROI 多边形与生物学样本 ID 映射（生物学个体 ID 必填）、基质批次/热点 QC 指标、空间平滑半径（显式禁用跨生物学个体平滑） |
| 目标上游工具与运行时归属 | uv Python 3.12（numpy/rasterio 已锁，配准可用 scipy 优化） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 已知几何变换的合成 MSI 图像与组织掩膜：配准后特征点 RMSE 下降且变换矩阵往返误差 <1e-6、ROI 像素总数守恒、`n_observations`（像素数）与 `n_experimental_units`（独立生物学个体数）严格分开输出且不等同、跨 ROI 边界平滑泄漏测试为 0 |

#### C-18 `ms.msmms.qc` — 串联质谱 MSxMS 谱图碎片覆盖、前体纯度与同位素母离子质控（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `ms.msmms.qc` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `ms` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| mzml_or_mgf | true | SPEC 契约声明输入端口（mzml_or_mgf） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| ms2_qc_table | json/table | 规划输出端口契约（未实现） |
| library_match_summary | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "ms.msmms.qc",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "碎片匹配分数高不自动等同结构 Level 1 确证",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset ms.msmms.qc` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 前体隔离窗口宽度（Da）、同位素纯度阈值、碰撞能量与单位（eV vs NCE% 显式区分不可直接混比）、参考谱库来源/版本/许可、修饰余弦偏移容差、质量误差 ppm 上限、FDR 策略（target-decoy 1% 启发标注来源） |
| 目标上游工具与运行时归属 | uv Python 3.12 + `ms.mzml.ingest_qc` 已认证的 mzML 读取；MS2 提取用 `pymzml`（新增依赖需先锁入 uv.lock）或扩展 R `Spectra`（评估锁包） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 合成已知前体+碎片列表 mzML 子集：前体纯度计算手算误差 <1e-9、13C +1.00335 Da 混入同位素导致的假匹配被标记、isolation window 外碎片排除、PPM 误差计算对称性、FDR q 值单调非降且同分 tie 处理一致；禁止仅凭 precursor m/z 宣称 Level 1 结构确证 |

#### C-19 `ms.mzml.ingest_qc` — mzML 1.1.x 纯标准库解析、本地 XSD、TIC/BPC/扫描 QC 与 mzQC 输出（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `ms.mzml.ingest_qc` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `ms` / `mzml_ingest` |
| `runtime` | {"engine": "mixed", "profile": "py312+mzr"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| mzml | true | mzML 1.1.x 文件（未压缩） | 质谱 mzML 文件 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| mzqc_json | json | mzQC 结构 JSON（已核实 QC accession 或项目命名空间） |
| scan_summary_csv | csv | 逐扫描 RT/MS level/TIC/BPC 摘要 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `xsd_validate` | boolean | false | true | true | — |
| `recompute_tic` | boolean | false | true | true | — |
| `crosscheck_mzr` | boolean | false | true | true | — |
| `vendor_raw_decode` | boolean | false | false | —（无默认，必填时须显式给） | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "ms.mzml.ingest_qc",
    "status": "implemented",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "tic_recomputed_from_arrays",
      "zlib_base64_corruption_rejected",
      "mzR_crosscheck_scan_count",
      "xsd_local_validation_or_not_evaluable"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "mzPeak 草案不得作为默认输入格式",
      "未核实的 QC accession 不得冒用 PSI-MS 编号"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "xsd_validate",
      "recompute_tic",
      "crosscheck_mzr"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["ms.mzml.ingest_qc"]` 注册插件类已实现并在离线 pytest 中有 `test_ms__mzml__ingest_qc_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-20 `ms.tof.lockmass_adc_qc` — TOF-MS 锁质量校准、ADC vs TDC 计数死时间/饱和与质量精度审计（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `ms.tof.lockmass_adc_qc` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `ms` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| tof_raw_or_mzml | true | SPEC 契约声明输入端口（tof_raw_or_mzml） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| lockmass_drift_csv | json/table | 规划输出端口契约（未实现） |
| saturation_flags_csv | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "ms.tof.lockmass_adc_qc",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "TDC 高计数饱和伪低质量偏移须显式报告",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset ms.tof.lockmass_adc_qc` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 检测器模式（ADC 或 TDC 显式声明）、死时间 tau（TDC 必填非负秒，ADC 不需要）、锁质量参考 m/z 列表与容差窗口、校准模型阶数（sqrt 关系二次/线性校正）与最大允许质量漂移 ppm |
| 目标上游工具与运行时归属 | uv Python 3.12（numpy/scipy 已锁） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 已知真实 m/z 网格经漂移模型合成扫描：校正后 RMS 质量误差下降且不越容差、锁质量峰与目标峰重叠时不允许把目标峰当锁质量归一化（重叠 flag）、TDC 非抛物线/死时间计数损失模型 `N_obs = N_true/(1+N_true*tau)` 饱和曲线拟合参数还原误差 <5%、ADC 基线偏移线性扣除性质测试 |

### 2.3 领域三：公共地理数据分析（category=geo，8 个）

#### C-21 `geo.crs_grid_support_audit` — 空间数据 CRS 基准/轴序（always_xy）/像元支撑尺度与穿透深度审计（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `geo.crs_grid_support_audit` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `geo` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| raster_set | true | SPEC 契约声明输入端口（raster_set） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| crs_support_audit_json | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "geo.crs_grid_support_audit",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "经纬度十进制度不可直接做欧氏米距面积统计",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset geo.crs_grid_support_audit` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 输入 CRS 与目标 CRS（显式 EPSG/PROJ 字符串，拒绝空串）、轴序策略（always_xy 显式默认）、面积/长度计算目标等积 CRS、重采样方法（连续值 bilinear/cubic vs 类别 nearest） |
| 目标上游工具与运行时归属 | uv Python 3.12（rasterio 1.5.2 已内置 pyproj/GDAL，锁定版本已入 uv.lock） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 已知 EPSG:4326 经纬点集与 UTM/等积投影参考坐标：always_xy 下经纬不颠倒（伦敦 lon=-0.12, lat=51.5 输出坐标序断言）、1°×1° 网格在高纬面积收缩与等面积 CRS 面积比值误差 <1%、类别栅格 bilinear 重采样 preflight 阻断而 nearest 通过 |

#### C-22 `geo.gee_plan_and_run` — Google Earth Engine 惰性脚本计划、配额预算、导出任务与 GEE STAC 目录预检（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `geo.gee_plan_and_run` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `geo` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| gee_request_spec | true | SPEC 契约声明输入端口（gee_request_spec） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| gee_plan_bundle | json/table | 规划输出端口契约（未实现） |
| gee_export_manifest | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "geo.gee_plan_and_run",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "GEE 惰性计算未触发 getInfo/export 前不等于已计算；非商业月配额数字随官方政策变动需核对",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset geo.gee_plan_and_run` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | GEE 项目 ID（由用户显式提供，禁止编造）、资产集合 ID、时间区间（完整 RFC3339）、ROI、云掩膜波段/QA 位定义、scale 与 CRS、导出驱动（本地 `getInfo` 有界采样或异步 `Export` 任务句柄轮询） |
| 目标上游工具与运行时归属 | 仓库外独立 Earth Engine Python 环境（`earthengine-api` 锁版本），用户自有 OAuth 凭据由用户在运行环境显式授权（本工程绝不编造账号/令牌） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 离线阶段用 GEE 惰性表达式计划 AST 与预算审计（未设 scale/几何最大值时 preflight 阻断无界 `getInfo`）+ 在线显式 `--online` 小样冒烟：与本地同一 Sentinel-2/Landsat STAC 瓦片同点反射率相关系数一致性核对；GEE 静态 STAC 无 POST /search 必须走客户端 filterDate/filterBounds 说明 |

#### C-23 `geo.landsat_c2_sr_prep` — Landsat Collection 2 SR/ST 缩放因子与 QA 位掩膜（先掩 fill 后 float 缩放）（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `geo.landsat_c2_sr_prep` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `geo` / `landsat_c2_geotiff` |
| `runtime` | {"engine": "python-uv", "profile": "py312-rasterio"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| bands_dir | true | 包含波段 GeoTIFF 的目录（SR_B*.TIF / ST_B*.TIF） | Landsat C2 波段栅格目录 |
| qa_pixel_file | false | QA_PIXEL GeoTIFF（缺省自动查找） | QA 波段文件 |
| qa_radsat_file | false | QA_RADSAT GeoTIFF（可选） | 饱和 QA 文件 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| sr_prepared_dir | geotiff_set | 缩放并 QA 掩膜的浮点反射率栅格 |
| landsat_prep_report | json | 缩放因子与掩膜像元计数报告 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `scale_state` | string | false | true | "dn_requires_scale" | ["dn_requires_scale", "already_scaled"] |
| `product_type` | string | false | true | "surface_reflectance" | ["surface_reflectance", "surface_temperature"] |
| `scale_factor` | number | false | true | —（无默认，必填时须显式给） | — |
| `offset_value` | number | false | true | —（无默认，必填时须显式给） | — |
| `nodata_dn` | integer | false | true | 0 | — |
| `qa_mask_enabled` | boolean | false | true | true | — |
| `mask_classes` | array | false | true | —（无默认，必填时须显式给） | {"items": {"type": "string"}} |
| `qa_bits` | object | false | true | —（无默认，必填时须显式给） | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "geo.landsat_c2_sr_prep",
    "status": "implemented",
    "threshold_sources": {
      "landsat_sr_scale_offset": "usgs_landsat_c2_collection2_official_0.0000275_-0.2"
    },
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "dn0_fill_no_negative_offset",
      "uint16_float_cast_before_scale",
      "already_scaled_idempotent_or_refused"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "不得对已缩放反射率重复乘 0.0000275",
      "DN=0 fill 不得变成 -0.2"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "scale_state",
      "product_type",
      "scale_factor",
      "offset_value",
      "nodata_dn",
      "qa_mask_enabled",
      "mask_classes",
      "qa_bits"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["geo.landsat_c2_sr_prep"]` 注册插件类已实现并在离线 pytest 中有 `test_geo__landsat_c2_sr_prep_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-24 `geo.maup_sensitivity` — 可变空间单元问题（MAUP）多尺度多区划聚合与空间自相关敏感性（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `geo.maup_sensitivity` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `geo` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| point_or_fine_zonal_data | true | SPEC 契约声明输入端口（point_or_fine_zonal_data） | 详见 SPEC 契约卡片 |
| zoning_sets | true | SPEC 契约声明输入端口（zoning_sets） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| maup_sensitivity_csv | json/table | 规划输出端口契约（未实现） |
| moran_scatter_summary | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "geo.maup_sensitivity",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "单一最优区划单元的空间相关结论不可外推到其他尺度",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset geo.maup_sensitivity` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 原始点/面数据与空间键、目标聚合单元方案列表（不同网格大小或边界方案 GeoJSON/分区 ID）、最少单元样本数、Moran's I 权重矩阵类型（Queen/Rook/距离阈值） |
| 目标上游工具与运行时归属 | uv Python 3.12（numpy/pandas 已锁，空间权重自写 Queen/Rook 邻接或用 rasterio 栅格邻接） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 合成具有已知空间自相关场的点数据：同一指标在 4 种 zoning 与 3 种尺度聚合下汇总均值保持总体不变（分区守恒性质）而组间相关/回归系数波动幅度如实报告、单元内小样本（<min_cell_n）抑制与 `policy.py` 规则一致、Moran's I 期望 `-1/(n-1)` 公式单元测试精确 |

#### C-25 `geo.qgis_model_run` — QGIS qgis_process 模型执行器（stdin JSON、--ellipsoid、offscreen 与 provider 检查）（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `geo.qgis_model_run` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `geo` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| qgis_model_3qx_or_json | true | SPEC 契约声明输入端口（qgis_model_3qx_or_json） | 详见 SPEC 契约卡片 |
| qgis_layer_inputs | true | SPEC 契约声明输入端口（qgis_layer_inputs） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| qgis_run_manifest | json/table | 规划输出端口契约（未实现） |
| qgis_outputs_dir | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "geo.qgis_model_run",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "QGIS processing provider 不可用或坐标椭球不一致时不得宣称面积量算可比",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset geo.qgis_model_run` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | QGIS 处理算法 ID（`native:...`/`qgis:...` 白名单）、`.model3` 模型文件 SHA-256、`qgis_process` 可执行路径与版本、输入图层/参数映射白名单、输出 GeoPackage/GeoTIFF 路径 |
| 目标上游工具与运行时归属 | 仓库外 QGIS LTR 运行时（conda-forge `qgis` 或系统包，与 uv venv 隔离），固定 argv `qgis_process run <alg> -- ...` shell=False |
| 未来转 `implemented` 的验收真值与性质测试设计 | 合成已知多边形缓冲区/相交面积基准：QGIS `native:buffer` 输出面积在目标投影下与解析圆/多边形面积容差核对、模型 `.model3` SHA-256 入 `input_hashes`、禁止任意未白名单算法 ID 注入 |

#### C-26 `geo.r_spatial_pipeline` — R sf/terra/stars 空间流水线与 renv/GDAL/PROJ 外部依赖契约（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `geo.r_spatial_pipeline` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `geo` / `planned_preflight` |
| `runtime` | {"engine": "r-ext-env", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| spatial_input_layers | true | SPEC 契约声明输入端口（spatial_input_layers） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| r_spatial_outputs | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "geo.r_spatial_pipeline",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "renv.lock 锁定 R 包版本但不锁定系统 GDAL/PROJ/GEOS 库版本",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset geo.r_spatial_pipeline` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | R 脚本白名单名称（仅 `preset-runner/r/geo_*.R` 目录内脚本，不接受任意用户 R 路径）、输入矢量/栅格路径与 CRS、缓冲距离/裁剪范围参数 |
| 目标上游工具与运行时归属 | 扩展 R 4.5 前缀（需先在独立 r45-spatial 变体前缀评估锁定 `sf`/`terra`/`stars`，通过 `Rscript --vanilla` JSON 桥） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 已知经纬多边形与缓冲距离：`sf`/`terra` 输出面积与 Python/pyproj 等面积参考差 <0.5%、CRS 变换前后范围一致性、R 脚本 SHA-256 记入 run manifest、所有参数经 JSON 文件传入不拼 R 源码 |

#### C-27 `geo.sentinel2_sr_prep` — Sentinel-2 SR 元数据 BOA_ADD_OFFSET 缩放与 SCL 掩膜/网格对齐（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `geo.sentinel2_sr_prep` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `geo` / `sentinel2_geotiff` |
| `runtime` | {"engine": "python-uv", "profile": "py312-rasterio"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| bands_dir | true | Sentinel-2 波段 GeoTIFF 目录（B02/B03/B04/B08...） | 反射率波段目录 |
| scl_geotiff | false | SCL 场景分类栅格 | SCL 文件（也可在目录内 scl.tif） |
| metadata_json | false | 含 processing_baseline / BOA_ADD_OFFSET 的元数据 JSON | 产品处理基线元数据 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| s2_prepared_dir | geotiff_set | 处理后反射率栅格（显式目标网格） |
| s2_prep_report | json | offset/quantification/SCL 掩码与重采样报告 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `scale_state` | string | false | true | "dn_requires_scale" | ["dn_requires_scale", "already_scaled"] |
| `quantification_value` | number | false | true | 10000.0 | {"exclusiveMinimum": 0} |
| `boa_add_offset` | number | false | true | —（无默认，必填时须显式给） | — |
| `boa_add_offset_per_band` | object | false | true | —（无默认，必填时须显式给） | — |
| `target_crs` | string | false | true | —（无默认，必填时须显式给） | — |
| `target_grid` | object | false | true | —（无默认，必填时须显式给） | — |
| `mask_scl_classes` | array | false | true | —（无默认，必填时须显式给） | {"items": {"type": "integer"}} |
| `scl_label_inputs` | object | false | true | —（无默认，必填时须显式给） | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "geo.sentinel2_sr_prep",
    "status": "implemented",
    "threshold_sources": {
      "boa_offset_rule": "esa_senitinel2_collection1_pb04_plus_metadata_BOA_ADD_OFFSET"
    },
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "no_uint16_underflow_float_first",
      "offset_from_metadata_not_year",
      "scl_integer_codes_and_labels_consistent",
      "nearest_for_scl_bilinear_for_reflectance"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "不得按采集年份判定是否减 BOA_ADD_OFFSET（Collection-1 重处理含 offset）"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "scale_state",
      "quantification_value",
      "boa_add_offset",
      "boa_add_offset_per_band",
      "target_crs",
      "target_grid",
      "mask_scl_classes",
      "scl_label_inputs"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["geo.sentinel2_sr_prep"]` 注册插件类已实现并在离线 pytest 中有 `test_geo__sentinel2_sr_prep_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-28 `geo.stac_discover_extract` — 本地 STAC Item 集合窗口/点位 GeoTIFF 提取与 CRS 显式转换（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `geo.stac_discover_extract` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `geo` / `stac_local_extract` |
| `runtime` | {"engine": "python-uv", "profile": "py312-rasterio"} |
| 参数根 `additionalProperties` / `required` | `False` / `['target_crs']` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| stac_items_json | true | STAC FeatureCollection 或 SourceSnapshot items JSON | 本地 STAC Item 集合 |
| aoi_geojson | false | GeoJSON 多边形 AOI | AOI 几何（lon/lat 或显式 crs） |
| points_csv | false | 点位 CSV（含 lon/lat 与 sample_id） | 点位坐标表 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| extraction_long_csv | csv | 每样品×Item 提取长表 |
| stac_extract_summary | json | CRS/重采样/有效像元摘要 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `target_crs` | string | true | true | —（无默认，必填时须显式给） | — |
| `asset_key` | string | false | true | "red" | — |
| `statistic` | string | false | true | "mean" | ["mean", "median", "min", "max", "std", "pixel_count"] |
| `buffer_m` | number | false | true | 0.0 | {"minimum": 0} |
| `all_touched` | boolean | false | true | false | — |
| `allow_remote_curl` | boolean | false | true | false | — |
| `point_buffer_or_polygon_stat` | string | false | true | "mean" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "geo.stac_discover_extract",
    "status": "implemented",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "aoi_transformed_to_target_crs",
      "zero_valid_pixels_not_evaluable",
      "crs_transform_recorded"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "不得默认下载未批准的远程大资产",
      "0 有效像元不得输出 0 统计值"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "target_crs",
      "asset_key",
      "statistic",
      "buffer_m",
      "all_touched",
      "allow_remote_curl",
      "point_buffer_or_polygon_stat"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["geo.stac_discover_extract"]` 注册插件类已实现并在离线 pytest 中有 `test_geo__stac_discover_extract_positive`、拒绝/告警测试与置换/单位/性质测试。

### 2.4 领域四：光谱数据分析（category=spectra，4 个）

#### C-29 `spectra.chemometrics_calibrate` — 光谱化学计量学 PLS 回归/分类嵌套交叉验证校准与波长区间选择（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `spectra.chemometrics_calibrate` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `spectra` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| spectra_matrix_table | true | SPEC 契约声明输入端口（spectra_matrix_table） | 详见 SPEC 契约卡片 |
| reference_values | true | SPEC 契约声明输入端口（reference_values） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| pls_calibration_model | json/table | 规划输出端口契约（未实现） |
| calibration_metrics_json | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "spectra.chemometrics_calibrate",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "光谱预处理与波长选择必须在 CV 训练折内拟合；光谱回归预测高 R² 不证明机理模型",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset spectra.chemometrics_calibrate` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 模型类型（PLS 主成分数上限、MLR 弹性网可选）、预处理流水线（SNV/MSC/SG 导数阶数与窗宽，参数白名单整数）、外层 CV folds（消费 `core.cv_design`）、内层调参网格、波长范围与预过滤 SNR 阈值 |
| 目标上游工具与运行时归属 | uv Python 3.12（sklearn Pipeline/ColumnTransformer 已锁；SNV/MSC 以自定义 BaseEstimator Transformer 仅在训练折 fit） |
| 未来转 `implemented` 的验收真值与性质测试设计 | Beer-Lambert 合成混合物光谱（3 已知组分浓度已知）：RMSECV 与 R² 在真值邻域、外部置换标签 y 后 OOF R² 显著下降至 0 附近（防泄漏阳性对照）、全数据预拟合 SNV 与折内 fit SNV 对比测试证明仅折内实现无泄漏、RPD=SD/RMSEP 标注经验分档来源而非普适定律 |

#### C-30 `spectra.eem.parafac` — EEM 内滤/散射 mask 加权非负 PARAFAC（多起点、Hungarian 拆半对齐与投影）（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `spectra.eem.parafac` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `spectra` / `eem_tensor` |
| `runtime` | {"engine": "python-uv", "profile": "py312-numpy-scipy"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| eem_tensor | true | 含 X(n_samples,n_ex,n_em)、ex_nm、em_nm 的 .npz | 荧光激发-发射矩阵张量 |
| absorbance | false | 每样品 Ex/Em 吸光度 CSV 或标量 absorbance_scalar | 内滤校正吸光度表 |
| model_coefficients | false | mode=project 时的冻结模型 JSON | B(Ex) 与 C(Em) 因子矩阵及预处理参数 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| parafac_model_json | json | 因子得分 A、光谱载荷 B/C 与拆半 TCC 指标 |
| parafac_scores_csv | csv | 样本得分与 Fmax/%Fmax |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `mode` | string | false | true | "fit" | ["fit", "project"] |
| `n_components` | integer | false | true | 3 | {"minimum": 2, "maximum": 12} |
| `maxit` | integer | false | true | 150 | {"minimum": 10} |
| `ctol` | number | false | true | 1e-06 | {"exclusiveMinimum": 0} |
| `n_starts` | integer | false | true | 5 | {"minimum": 1, "maximum": 20} |
| `split_halves_pairs` | integer | false | true | 3 | {"minimum": 0, "maximum": 20} |
| `tcc_threshold` | number | false | true | 0.95 | {"minimum": 0, "maximum": 1} |
| `random_seed` | integer | false | true | 42 | — |
| `blank_subtract` | boolean | false | true | false | — |
| `blank_mean_value` | number | false | true | 0.0 | — |
| `raman_normalize` | boolean | false | true | false | — |
| `raman_area` | number | false | true | —（无默认，必填时须显式给） | — |
| `ife_scale` | boolean | false | true | true | — |
| `skip_ife` | boolean | false | true | false | — |
| `absorbance_scalar` | number | false | true | —（无默认，必填时须显式给） | — |
| `absorbance_ex_nm_col` | string | false | true | "ex_nm" | — |
| `total_absorbance_threshold` | number | false | true | 1.5 | {"exclusiveMinimum": 0} |
| `scatter_ex_halfwidth_nm` | number | false | true | 10.0 | {"minimum": 0} |
| `scatter_em_halfwidth_nm` | number | false | true | 12.0 | {"minimum": 0} |
| `model_json_path` | string | false | true | —（无默认，必填时须显式给） | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "spectra.eem.parafac",
    "status": "implemented",
    "threshold_sources": {
      "total_absorbance_1_5": "kothawala_2013_literature_heuristic",
      "tcc_threshold": "0.95_heuristic_not_identity_proof"
    },
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "blank_before_raman_before_ife_order",
      "scatter_mask_w0_not_zero_fill",
      "weighted_nnls_nonnegative_cp_als",
      "split_half_hungarian_tcc_ex_em_separate",
      "project_freezes_b_c_column_order"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "散射 mask 处禁止填 0 当观测",
      "相似性 TCC 高不等于已确定化学结构身份"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "mode",
      "n_components",
      "maxit",
      "ctol",
      "n_starts",
      "split_halves_pairs",
      "tcc_threshold",
      "random_seed",
      "blank_subtract",
      "blank_mean_value",
      "raman_normalize",
      "raman_area",
      "ife_scale",
      "skip_ife",
      "absorbance_scalar",
      "absorbance_ex_nm_col",
      "total_absorbance_threshold",
      "scatter_ex_halfwidth_nm",
      "scatter_em_halfwidth_nm",
      "model_json_path"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["spectra.eem.parafac"]` 注册插件类已实现并在离线 pytest 中有 `test_spectra__eem__parafac_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-31 `spectra.uvvis.qc_index` — UV-Vis 空白扣除、%T↔A、光程/稀释归一与 decadic SUVA254/斜率/比值（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `spectra.uvvis.qc_index` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `spectra` / `uvvis_spectra_table` |
| `runtime` | {"engine": "python-uv", "profile": "py312-formula-registry"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| spectrum_table | true | 波长列为首列或指定列的光谱 CSV/TSV/JCAMP-DX | UV-Vis 光谱表 |
| blank_spectrum | false | 空白吸收光谱文件 | 样品-空白映射或统一空白 |
| metadata | false | DOC (mg/L) 或稀释/光程元数据表 | DOC 与样品属性 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| uvvis_indices_csv | csv | 每样品 SUVA254/吸收系数/斜率/比值 |
| uvvis_qc_json | json | 空白扣除与插值旗标/非有限值质控 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `path_cm` | number | false | true | 1.0 | {"exclusiveMinimum": 0} |
| `doc_mg_l` | number | false | true | —（无默认，必填时须显式给） | — |
| `doc_column` | string | false | true | "doc_mg_l" | — |
| `sample_id_column` | string | false | true | "sample_id" | — |
| `value_scale` | string | false | true | "absorbance" | ["absorbance", "percent_transmittance"] |
| `wavelength_unit` | string | false | true | "nm" | ["nm"] |
| `a254_mode` | string | false | true | "exact_or_fail" | ["exact_or_fail", "linear_interp_with_flag"] |
| `dilution_factor` | number | false | true | 1.0 | {"exclusiveMinimum": 0} |
| `compute_slope_ratio` | boolean | false | true | true | — |
| `wavelength_ratios` | array | false | true | —（无默认，必填时须显式给） | {"items": {"type": "object"}} |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "spectra.uvvis.qc_index",
    "status": "implemented",
    "threshold_sources": {
      "suva254_formula": "iupac_gold_book_08269_decadic_convention"
    },
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "suva254_decadic_no_2.303",
      "slope_on_ln_a_fixed_path",
      "percent_T_zero_blocked",
      "missing_doc_suva_not_evaluable"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "SUVA254 默认十进制禁止乘 2.303",
      "T<=0 禁止取对数"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "path_cm",
      "doc_mg_l",
      "doc_column",
      "sample_id_column",
      "value_scale",
      "wavelength_unit",
      "a254_mode",
      "dilution_factor",
      "compute_slope_ratio",
      "wavelength_ratios"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["spectra.uvvis.qc_index"]` 注册插件类已实现并在离线 pytest 中有 `test_spectra__uvvis__qc_index_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-46 `spectra.plate_fluor.enzyme_kinetics` — 酶标仪荧光动力学土壤酶活初速度线性窗拟合与基质标曲换算（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `spectra.plate_fluor.enzyme_kinetics` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `spectra` / `plate_fluor_kinetics_table` |
| `runtime` | {"engine": "python-uv", "profile": "py312-formula-registry"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| kinetics_table | true | 酶标仪动力学荧光读数表（CSV/TSV/JSON/XLSX/Parquet；长表、时间行×孔列宽表或孔行×时间列矩阵） | 每孔随时间变化的荧光强度 RFU 轨迹 |
| well_map | true | 微孔板孔位角色与样品配对映射表 | 列 well_column（默认 well）、well_role_column（默认 well_role）、sample_id_column（默认 sample_id）及可选 pair_id（或 pair_id_column 指定）、replicate、reaction_volume_ul、soil_dry_mass_g、soil_mass_wet_g、moisture_fraction、aliquot_volume_column 指定体积列 |
| standard_curve | true | 荧光标记物标准曲线表（浓度与荧光信号） | 支持公共标曲或按样品分组的土壤基质匹配标曲 |
| ife_absorbance_table | false | 各孔在激发/发射波长处的十进制吸光度表 | 列名：孔位列（well_column 指定，默认 well）与固定列 a_ex、a_em（对应读数光程下的十进制吸光度且 >=0） |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| enzyme_activity_summary_csv | csv | 每个 sample_id 一行的样品级技术重复活性汇总（n=1 孔时孔间 SD 为 null） |
| well_activity_results_csv | csv | 每个样品孔一行的线性窗斜率、抑制剂背景、η、标曲、体积、干土当量、酶活、CI 与旗标明细 |
| well_window_fits_csv | csv | 全部参与拟合孔（样品/抑制剂/辅助对照）的线性窗拟合参数与门控诊断指标 |
| sliding_window_diagnostics_csv | csv | 各孔滑动时间窗斜率平台剖面数据 |
| calibration_report_json | json | 各分组标曲拟合参数、权重、保留前缀、被剔除高浓度点、R² 与线性范围报告 |
| method_report_json | json | 公式与量纲说明、参数快照、测定条件、软件版本、排除日志与样品汇总的方法报告 |
| kinetics_fit_diagnostics_png | png | 样品与抑制剂荧光动力学轨迹、选中拟合窗与滑动斜率平台多面板诊断图 |
| calibration_curve_png | png | 标曲保留点与被截断高端点分色拟合图 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `input_layout` | string | false | true | "long" | ["long", "wide_time_rows", "wide_time_cols"] |
| `well_column` | string | false | true | "well" | {"minLength": 1} |
| `time_column` | string | false | true | "time" | {"minLength": 1} |
| `signal_column` | string | false | true | "fluorescence" | {"minLength": 1} |
| `time_header_prefix` | string | false | true | "" | — |
| `input_sheet` | ["string", "null"] | false | true | null | — |
| `time_unit` | string | false | true | "min" | ["s", "min", "h"] |
| `duplicate_time_policy` | string | false | true | "error" | ["error", "mean"] |
| `unmapped_kinetics_well_policy` | string | false | true | "error" | ["error", "ignore_with_log"] |
| `enzyme_label` | string | false | true | "BG" | {"minLength": 1} |
| `fluorophore_label` | string | false | true | "4-MU" | {"minLength": 1} |
| `excitation_nm` | number | false | true | 365.0 | {"exclusiveMinimum": 0} |
| `emission_nm` | number | false | true | 450.0 | {"exclusiveMinimum": 0} |
| `temperature_c` | ["number", "null"] | false | true | null | — |
| `buffer_ph` | ["number", "null"] | false | true | null | {"minimum": 0, "maximum": 14} |
| `substrate_conc_um` | ["number", "null"] | false | true | null | {"exclusiveMinimum": 0} |
| `calibration_matrix_mode` | string | false | true | "matrix_matched" | ["matrix_matched", "external_buffer"] |
| `require_sample_matched_cal` | boolean | false | true | false | — |
| `cal_conc_column` | string | false | true | "concentration" | {"minLength": 1} |
| `cal_signal_column` | string | false | true | "signal" | {"minLength": 1} |
| `cal_sample_id_column` | ["string", "null"] | false | true | null | — |
| `cal_conc_unit` | string | false | true | "nmol_per_mL" | ["nmol_per_mL", "umol_per_L", "pmol_per_uL", "nmol_per_L", "umol_per_mL"] |
| `cal_weight_mode` | string | false | true | "none" | ["none", "inv_x", "inv_x2"] |
| `cal_exclude_zero_point` | boolean | false | true | false | — |
| `min_cal_points` | integer | false | true | 4 | {"minimum": 3} |
| `cal_min_r2` | number | false | true | 0.99 | {"minimum": 0, "maximum": 1} |
| `cal_auto_prefix` | boolean | false | true | true | — |
| `cal_conc_min` | ["number", "null"] | false | true | null | {"minimum": 0} |
| `cal_conc_max` | ["number", "null"] | false | true | null | {"minimum": 0} |
| `well_role_column` | string | false | true | "well_role" | {"minLength": 1} |
| `sample_id_column` | string | false | true | "sample_id" | {"minLength": 1} |
| `pair_id_column` | ["string", "null"] | false | true | null | — |
| `normalization_mode` | string | false | true | "dry_soil_mass_per_well" | ["dry_soil_mass_per_well", "extract_aliquot"] |
| `soil_dry_mass_g` | ["number", "null"] | false | true | null | {"exclusiveMinimum": 0} |
| `soil_mass_wet_g` | ["number", "null"] | false | true | null | {"exclusiveMinimum": 0} |
| `moisture_fraction` | ["number", "null"] | false | true | null | {"minimum": 0} |
| `moisture_basis` | string | false | true | "dry_weight" | ["dry_weight", "wet_weight"] |
| `extract_dry_soil_g` | ["number", "null"] | false | true | null | {"exclusiveMinimum": 0} |
| `extract_soil_mass_wet_g` | ["number", "null"] | false | true | null | {"exclusiveMinimum": 0} |
| `extract_volume_ml` | ["number", "null"] | false | true | null | {"exclusiveMinimum": 0} |
| `aliquot_volume_column` | string | false | true | "sample_aliquot_ul" | {"minLength": 1} |
| `reaction_volume_ul` | number | false | true | 200.0 | {"exclusiveMinimum": 0} |
| `dilution_factor` | number | false | true | 1.0 | {"exclusiveMinimum": 0} |
| `output_unit` | string | false | true | "umol_per_kg_per_h" | ["nmol_per_g_per_min", "umol_per_kg_per_h", "nmol_per_g_per_h", "umol_per_kg_per_min"] |
| `background_mode` | string | false | true | "sample_matched_inhibitor" | ["sample_matched_inhibitor", "unsubtracted_only_if_authorized"] |
| `allow_unsubtracted_fallback` | boolean | false | true | false | — |
| `background_estimator` | string | false | true | "mean" | ["mean", "median"] |
| `inhibition_efficiency` | ["number", "null"] | false | true | null | {"maximum": 1, "exclusiveMinimum": 0} |
| `inhibition_efficiency_verified` | boolean | false | true | false | — |
| `inhibitor_quenching_checked` | boolean | false | true | false | — |
| `x_axis_mode` | string | false | true | "time" | ["time", "intensity_change_vs_intensity"] |
| `rate_fit_space` | string | false | true | "signal" | ["signal", "concentration"] |
| `window_strategy` | string | false | true | "initial_preferred_longest" | ["initial_preferred_longest", "longest_overall", "manual_fixed"] |
| `search_t_min` | ["number", "null"] | false | true | null | — |
| `search_t_max` | ["number", "null"] | false | true | null | — |
| `min_window_points` | integer | false | true | 5 | {"minimum": 5} |
| `min_window_duration_min` | ["number", "null"] | false | true | null | {"exclusiveMinimum": 0} |
| `window_min_r2` | number | false | true | 0.98 | {"minimum": 0, "maximum": 1} |
| `curvature_alpha` | number | false | true | 0.1 | {"maximum": 1, "exclusiveMinimum": 0} |
| `max_abs_curvature_ratio` | number | false | true | 0.05 | {"exclusiveMinimum": 0} |
| `min_durbin_watson` | number | false | true | 0.8 | {"minimum": 0, "maximum": 4} |
| `use_slope_plateau_gate` | boolean | false | true | true | — |
| `slope_stability_tol` | number | false | true | 0.15 | {"maximum": 1, "exclusiveMinimum": 0} |
| `span_tie_tolerance_frac` | number | false | true | 0.05 | {"minimum": 0, "maximum": 0.5} |
| `allow_fallback_window` | boolean | false | true | false | — |
| `manual_t_start` | ["number", "null"] | false | true | null | — |
| `manual_t_end` | ["number", "null"] | false | true | null | — |
| `warn_cal_span_exceeded` | boolean | false | true | true | — |
| `alpha` | number | false | true | 0.05 | {"maximum": 1, "exclusiveMinimum": 0} |
| `n_bootstrap` | integer | false | true | 200 | {"minimum": 0, "maximum": 2000} |
| `random_seed` | integer | false | true | 42 | — |
| `compute_early_window_sensitivity` | boolean | false | true | true | — |
| `max_plot_panels` | integer | false | true | 12 | {"minimum": 1, "maximum": 96} |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "spectra.plate_fluor.enzyme_kinetics",
    "status": "implemented",
    "threshold_sources": {
      "cal_min_r2_default": "literature:10.3389/fclim.2026.1973949 (R2>=0.99 方案参考)",
      "window_min_r2": "heuristic",
      "curvature_alpha": "heuristic",
      "max_abs_curvature_ratio": "heuristic",
      "min_durbin_watson": "heuristic",
      "slope_stability_tol": "heuristic",
      "early_window_sensitivity_ratio_band": "heuristic (0.67-1.5)"
    },
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "cal_slope_positive_and_r2_ok",
      "inhibitor_background_paired_or_explicitly_flagged",
      "selected_windows_meet_linearity_gates",
      "negative_or_nonsignificant_or_cal_span_flags_surfaced",
      "dimensional_roundtrip_identity"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "禁止把本方法测得的潜在胞外酶活性表述为土壤野外原位实际酶促反应速率",
      "禁止把以荧光强度 F(t) 为横轴的相对变化斜率（relative_fluor_change_slope）乘除标曲斜率换算为酶活速率",
      "禁止把同一 sample_id 下多个技术重复孔当作独立生物学重复进行组间显著性检验或夸大样本量",
      "禁止在未独立验证抑制效率 η 时声称已精确消除残余酶活或将该前提标为 PASS",
      "禁止将负净速率、不显著净速率或无合格线性窗的样品静默截为 0 或伪造 NOT_EVALUABLE 为正常值",
      "禁止颠倒标曲斜率乘除方向（信号时间斜率换算浓度速率必须除以 b_cal，concentration 拟合空间下已转换浓度后不得重复再除 b_cal）",
      "禁止在基质匹配标曲已包含基质猝灭的情况下又对样品单独乘内滤校正因子造成双重校正；禁止同时扣除抑制剂背景与底物自发水解背景造成双重扣背景",
      "禁止为了使底物浓度–速率关系更符合 Michaelis–Menten 模型而人工回挑拟合时间窗；任何手动改窗必须修改参数重新生成 RunPlan 并经批准（plan_sha256 绑定）",
      "禁止声称化学抑制剂背景在抑制剂本身猝灭荧光团时仍无偏，除非完成加标猝灭检查"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "input_layout",
      "well_column",
      "time_column",
      "signal_column",
      "time_header_prefix",
      "input_sheet",
      "time_unit",
      "duplicate_time_policy",
      "unmapped_kinetics_well_policy",
      "enzyme_label",
      "fluorophore_label",
      "excitation_nm",
      "emission_nm",
      "temperature_c",
      "buffer_ph",
      "substrate_conc_um",
      "calibration_matrix_mode",
      "require_sample_matched_cal",
      "cal_conc_column",
      "cal_signal_column",
      "cal_sample_id_column",
      "cal_conc_unit",
      "cal_weight_mode",
      "cal_exclude_zero_point",
      "min_cal_points",
      "cal_min_r2",
      "cal_auto_prefix",
      "cal_conc_min",
      "cal_conc_max",
      "well_role_column",
      "sample_id_column",
      "pair_id_column",
      "normalization_mode",
      "soil_dry_mass_g",
      "soil_mass_wet_g",
      "moisture_fraction",
      "moisture_basis",
      "extract_dry_soil_g",
      "extract_soil_mass_wet_g",
      "extract_volume_ml",
      "aliquot_volume_column",
      "reaction_volume_ul",
      "dilution_factor",
      "output_unit",
      "background_mode",
      "allow_unsubtracted_fallback",
      "background_estimator",
      "inhibition_efficiency",
      "inhibition_efficiency_verified",
      "inhibitor_quenching_checked",
      "x_axis_mode",
      "rate_fit_space",
      "window_strategy",
      "search_t_min",
      "search_t_max",
      "min_window_points",
      "min_window_duration_min",
      "window_min_r2",
      "curvature_alpha",
      "max_abs_curvature_ratio",
      "min_durbin_watson",
      "use_slope_plateau_gate",
      "slope_stability_tol",
      "span_tie_tolerance_frac",
      "allow_fallback_window",
      "manual_t_start",
      "manual_t_end",
      "warn_cal_span_exceeded",
      "alpha",
      "n_bootstrap",
      "random_seed",
      "compute_early_window_sensitivity",
      "max_plot_panels"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()` 的 ``spectra.plate_fluor.enzyme_kinetics`` 键映射到 `PlateFluorEnzymeKineticsPlugin`（`preset-runner/src/tanli_preset_runner/plugins/plate_fluor_plugins.py`），纯 uv Python 3.12 锁定环境计算，无 QIIME/R 调用、无网络、无新增依赖；方法学规范见 8.8 节，需求与文献调研见 `docs/DATA_PRESET_RESEARCH.md` 3.4.4 节。
- 离线测试绑定：`test_spectra__plate_fluor__enzyme_kinetics_positive`（精确金标准 2 样品×多背景孔×基质匹配标曲向量）、4 个 `_reject_*` 测试（含真实 CLI 审批/证据包子进程链）与 `test_spectra__plate_fluor__enzyme_kinetics_property_invariances` 等共 12 个测试函数全过、0 skipped。

### 2.5 领域五：常用统计与建模设计底座（category=stat 7 个 + core 3 个，共 10 个）

#### C-32 `core.crossmodal_align` — 跨模态实验单元/ID 显式映射对齐与深度/时间/fraction 冲突检查（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `core.crossmodal_align` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `core` / `preflight` |
| `runtime` | {"engine": "python-uv", "profile": "py312"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| left_table | true | 左模态长/宽表 | 左模态观测或样品表 |
| right_table | true | 右模态表 | 右模态表 |
| id_map | false | 键别名映射表 CSV | alias_id -> canonical_id 与层级映射 |
| metadata | false | 样本层级元数据 | 实验单元与 fraction/深度元数据 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| aligned_table | parquet/csv | 对齐后视图（不覆盖原表） |
| alignment_report | json | 未匹配/多匹配与冲突清单 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `left_key` | string | false | true | "canonical_id" | — |
| `right_key` | string | false | true | "canonical_id" | — |
| `join_keys` | array | false | true | —（无默认，必填时须显式给） | {"items": {"type": "string"}} |
| `n_to_m_policy` | string | false | true | "error" | ["error", "aggregate_mean", "aggregate_sum", "aggregate_median"] |
| `fraction_spec_policy` | string | false | true | "strict_error" | ["strict_error", "explicit_fraction_column"] |
| `fraction_column` | string | false | true | —（无默认，必填时须显式给） | — |
| `depth_col` | string | false | true | "depth_m" | — |
| `depth_top_col` | string | false | true | "depth_top_m" | — |
| `depth_bottom_col` | string | false | true | "depth_bottom_m" | — |
| `depth_overlap_tolerance_m` | number | false | true | 0.01 | {"minimum": 0} |
| `time_col` | string | false | true | "sampling_time" | — |
| `time_tolerance_hours` | number | false | true | —（无默认，必填时须显式给） | {"minimum": 0} |
| `allow_positional_join_confirmed` | boolean | false | true | false | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "core.crossmodal_align",
    "status": "implemented",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "row_order_shuffle_invariant",
      "no_cartesian_fanout_unapproved",
      "fraction_conflict_flagged"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "禁止按行序位置合并跨模态表",
      "禁止在 n:m 未声明聚合策略时静默笛卡尔膨胀"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "left_key",
      "right_key",
      "join_keys",
      "n_to_m_policy",
      "fraction_spec_policy",
      "fraction_column",
      "depth_col",
      "depth_top_col",
      "depth_bottom_col",
      "depth_overlap_tolerance_m",
      "time_col",
      "time_tolerance_hours",
      "allow_positional_join_confirmed"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["core.crossmodal_align"]` 注册插件类已实现并在离线 pytest 中有 `test_core__crossmodal_align_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-33 `core.cv_design` — 分组/空间块缓冲/时间前推/留研究交叉验证折设计（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `core.cv_design` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `core` / `plan` |
| `runtime` | {"engine": "python-uv", "profile": "py312"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| data_table | true | 带分组/空间/时间列的数据表 | 样本表（CSV/TSV/Parquet） |
| metadata | false | 可选元数据表 | 含分组、坐标与时间信息 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| folds_json | json | 冻结 folds.json 与折哈希 |
| fold_summary_csv | csv | 逐折独立单元与类别计数 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `cv_strategy` | string | false | true | "group" | ["group", "random_stratified", "spatial_block", "spatial", "spatial_group", "time_forward", "leave_study_out"] |
| `n_splits` | integer | false | true | 5 | {"minimum": 2, "maximum": 50} |
| `group_column` | string | false | true | "experimental_unit_id" | — |
| `stratify_column` | string | false | true | —（无默认，必填时须显式给） | — |
| `study_column` | string | false | true | "study_id" | — |
| `time_column` | string | false | true | "sampling_time" | — |
| `x_col` | string | false | true | "x_m" | — |
| `y_col` | string | false | true | "y_m" | — |
| `buffer_m` | number | false | true | 0.0 | {"minimum": 0} |
| `time_gap_hours` | number | false | true | 0.0 | {"minimum": 0} |
| `random_seed` | integer | false | true | 42 | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "core.cv_design",
    "status": "implemented",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "no_group_across_folds",
      "spatial_min_distance_ge_buffer",
      "time_test_after_train_plus_gap"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "禁止把同一实验单元的重复测量随机拆入训练与测试折"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "cv_strategy",
      "n_splits",
      "group_column",
      "stratify_column",
      "study_column",
      "time_column",
      "x_col",
      "y_col",
      "buffer_m",
      "time_gap_hours",
      "random_seed"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["core.cv_design"]` 注册插件类已实现并在离线 pytest 中有 `test_core__cv_design_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-34 `core.ingest_profile` — 多格式数据接入画像与删失/方向/污染感知预检（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `core.ingest_profile` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `core` / `preflight` |
| `runtime` | {"engine": "python-uv", "profile": "py312"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| data_file | true | CSV/TSV/JSON/XLSX/Parquet/BIOM/QZA 文件 | 主数据文件 |
| metadata | false | 样本元数据表 | 可选元数据表用于 ID 交集 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| profile_json | json | 结构化画像（删失与缺失分开） |
| column_profile_csv | csv | 列级画像表 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `encoding` | string | false | true | "utf-8-sig" | — |
| `max_rows_profile` | integer | false | true | 50000 | {"minimum": 1} |
| `domain` | string | false | true | "generic" | ["generic", "amplicon", "metabolomics", "proteomics", "geo", "ecology"] |
| `censoring_policy` | string | false | true | "separate_qualifier" | ["separate_qualifier", "report_only"] |
| `sample_id_column` | string | false | true | "sample_id" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "core.ingest_profile",
    "status": "implemented",
    "threshold_sources": {
      "grade_thresholds": "domain_specific_rule_pack_not_legacy_20pct"
    },
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "censoring_not_counted_as_missing",
      "no_pearson_on_compositional_counts",
      "id_intersection_reported"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "禁止把 <LOD 当作 0 或完全缺失",
      "禁止用全局缺失率 20% 阈值一刀切阻断组学稀疏表"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "encoding",
      "max_rows_profile",
      "domain",
      "censoring_policy",
      "sample_id_column"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["core.ingest_profile"]` 注册插件类已实现并在离线 pytest 中有 `test_core__ingest_profile_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-35 `stat.gam` — mgcv GAM（REML、choose.k/gam.check、共曲率、模拟残差与偏效应网格）（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `stat.gam` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `stat` / `tabular_smooth_model` |
| `runtime` | {"engine": "r-qiime-env", "profile": "qiime-r-mgcv-1.9_4"} |
| 参数根 `additionalProperties` / `required` | `False` / `['model_spec']` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| data_table | true | GAM 训练观测表 | 含平滑变量与结局的观测表 |
| newdata | false | 新数据预测表（可选） | 用于 predict 的新观测 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| gam_results_json | json | edf/F/p/dev.expl/concurvity/gam.check/ACF/Moran's I |
| gam_smooth_effects_csv | csv | 偏效应网格与点态 CI |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `model_spec` | object | true | true | —（无默认，必填时须显式给） | — |
| `method` | string | false | true | "REML" | ["REML", "GCV.Cp", "ML"] |
| `family` | string | false | true | "gaussian" | — |
| `interval` | string | false | true | "pointwise" | ["pointwise", "simultaneous"] |
| `prediction_type` | string | false | true | "response" | ["link", "response"] |
| `k_doubling_rounds` | integer | false | true | 2 | {"minimum": 0, "maximum": 2} |
| `edfratio_threshold` | number | false | true | 0.8 | {"maximum": 2, "exclusiveMinimum": 0} |
| `random_seed` | integer | false | true | 42 | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "stat.gam",
    "status": "implemented",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "mgcv_session_version_recorded",
      "gam_check_k_index_parsed",
      "concurvity_matrix_recorded",
      "pointwise_labeled_not_simultaneous"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "点态 CI 不得冒称同时置信带",
      "共曲率高分模型不得按各平滑 p 值直接解释因果机制"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "model_spec",
      "method",
      "family",
      "interval",
      "prediction_type",
      "k_doubling_rounds",
      "edfratio_threshold",
      "random_seed"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["stat.gam"]` 注册插件类已实现并在离线 pytest 中有 `test_stat__gam_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-36 `stat.glm` — GLM 主模型（statsmodels + R glm 核对）+ Firth 分离敏感性与模拟/DHARMa 残差（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `stat.glm` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `stat` / `tabular_model_data` |
| `runtime` | {"engine": "mixed", "profile": "statsmodels+r_glm_dharma"} |
| 参数根 `additionalProperties` / `required` | `False` / `['model_spec']` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| data_table | true | 模型观测 CSV/TSV/Parquet | 含结局、协变量与 ID 的观测表 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| glm_results_json | json | 系数/CI/自然尺度效应/收敛/VIF/nobs 流程 |
| glm_coefficients_csv | csv | 系数与多重校正表 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `model_spec` | object | true | true | —（无默认，必填时须显式给） | — |
| `reference_levels` | object | false | true | —（无默认，必填时须显式给） | — |
| `event_level` | string | false | true | —（无默认，必填时须显式给） | — |
| `multiple_testing` | string | false | true | "BH" | ["BH", "holm", "none"] |
| `firth_sensitivity` | boolean | false | true | true | — |
| `r_crosscheck` | boolean | false | true | true | — |
| `dharma_crosscheck` | boolean | false | true | true | — |
| `simulation_residual_b` | integer | false | true | 100 | {"minimum": 20} |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "stat.glm",
    "status": "implemented",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "model_nobs_equals_design_rows",
      "dummy_k_minus_1_columns",
      "reference_level_applied",
      "statsmodels_r_glm_coeff_agreement",
      "firth_finite_under_separation"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "不得把名义分类 cat.codes 当连续斜率",
      "不得把训练集内 ROC 当泛化性能",
      "OR 在常见结局下不等同 RR"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "model_spec",
      "reference_levels",
      "event_level",
      "multiple_testing",
      "firth_sensitivity",
      "r_crosscheck",
      "dharma_crosscheck",
      "simulation_residual_b"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["stat.glm"]` 注册插件类已实现并在离线 pytest 中有 `test_stat__glm_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-37 `stat.ml` — 防泄漏 Pipeline 折外 ML（REFORMS 机器核查、conformal、AOA 与先验 PPV）（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `stat.ml` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `stat` / `supervised_ml` |
| `runtime` | {"engine": "python-uv", "profile": "py312-sklearn"} |
| 参数根 `additionalProperties` / `required` | `False` / `['target_column']` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| data_table | true | 特征+结局表 | 训练/评估数据表 |
| folds_json | false | core.cv_design 产物 folds.json | 外部冻结折分配 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| ml_metrics_json | json | OOF 指标、基线对比、先验 PPV 与 REFORMS 核查 |
| oof_predictions_csv | csv | 逐样本折外预测（每样本恰好一次） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `task` | string | false | true | "classification" | ["classification", "regression"] |
| `target_column` | string | true | true | —（无默认，必填时须显式给） | — |
| `feature_columns` | array | false | true | —（无默认，必填时须显式给） | {"items": {"type": "string"}} |
| `group_column` | string | false | true | —（无默认，必填时须显式给） | — |
| `cv_strategy` | string | false | true | "group" | ["group", "random_stratified", "random", "spatial_block", "time_forward"] |
| `n_splits` | integer | false | true | 5 | {"minimum": 2, "maximum": 20} |
| `models` | array | false | true | ["dummy", "logistic", "random_forest"] | {"items": {"type": "string", "enum": ["dummy", "ridge", "logistic", "random_forest", "hist_gradient_boosting"]}} |
| `param_grid_max_size` | integer | false | true | 8 | {"minimum": 1, "maximum": 32} |
| `n_estimators` | integer | false | true | 80 | {"minimum": 10, "maximum": 300} |
| `conformal` | boolean | false | true | true | — |
| `conformal_alpha` | number | false | true | 0.1 | {"maximum": 0.5, "exclusiveMinimum": 0} |
| `permutation_importance_repeats` | integer | false | true | 5 | {"minimum": 1, "maximum": 20} |
| `prior_ppv_scenarios` | array | false | true | —（无默认，必填时须显式给） | {"items": {"type": "number", "exclusiveMinimum": 0, "maximum": 1}} |
| `aoa` | boolean | false | true | true | — |
| `random_seed` | integer | false | true | 42 | — |
| `allow_random_cv_override` | boolean | false | true | false | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "stat.ml",
    "status": "implemented",
    "threshold_sources": {
      "metrics": "out_of_fold_only"
    },
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "preprocessing_fit_inside_train_fold_only",
      "oof_each_sample_exactly_once",
      "negative_r2_not_truncated",
      "refor_ms_machine_checks_only_auto_items"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "不得用全数据预处理后再交叉验证",
      "不得代勾 REFORMS 需人类声明的条目为 PASS",
      "内部 CV 分数不得称外部验证"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "task",
      "target_column",
      "feature_columns",
      "group_column",
      "cv_strategy",
      "n_splits",
      "models",
      "param_grid_max_size",
      "n_estimators",
      "conformal",
      "conformal_alpha",
      "permutation_importance_repeats",
      "prior_ppv_scenarios",
      "aoa",
      "random_seed",
      "allow_random_cv_override"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["stat.ml"]` 注册插件类已实现并在离线 pytest 中有 `test_stat__ml_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-38 `stat.multivariate_eco` — 生态多元 RDA/dbRDA/CCA、条件 PERMANOVA 与 Mantel 替代分析（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `stat.multivariate_eco` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `stat` / `planned_preflight` |
| `runtime` | {"engine": "r-ext-env", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| community_matrix | true | SPEC 契约声明输入端口（community_matrix） | 详见 SPEC 契约卡片 |
| environment_table | true | SPEC 契约声明输入端口（environment_table） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| ordination_results_json | json/table | 规划输出端口契约（未实现） |
| permutation_tests_csv | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "stat.multivariate_eco",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "Mantel 检验对距离矩阵偏相关功效低且争议大，不作为唯一推断依据",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset stat.multivariate_eco` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 响应群落表（物种×样本或样本×物种显式声明）、转换方式（Hellinger 或比例或 none 白名单）、距离度量（Bray-Curtis/Jaccard/UniFrac 距离端口）、约束矩阵变量与协变量、置换数与置换区组（区组内置换防空间/重复测量伪重复） |
| 目标上游工具与运行时归属 | QIIME 环境 Rscript `vegan`（`rda`/`capscale`/`adonis2`/`betadisper` 已在锁文件 R `vegan 2.7.3` 可用，扩展 `vegan_eco.R` 脚本经 RBridge） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 已知 2×3 因子与区组设计的群落模拟：约束轴比例与 `adonis2` R² 交叉核对（差 <1e-4）、Hellinger 转换后平方距离与 Bray-Curtis 理论恒等式在边界条件核对、负特征根比例与处理标志报告、区组内置换时区组标签不跨组交换的单元断言 |

#### C-39 `stat.sem.cb` — lavaan 协方差结构 SEM（ML/MLR/WLSMV、中介 MC CI、测量不变性阶梯与 CLPM/RI-CLPM）（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `stat.sem.cb` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `stat` / `sem_data` |
| `runtime` | {"engine": "r-ext-env", "profile": "lavaan-r45"} |
| 参数根 `additionalProperties` / `required` | `False` / `['sem_spec']` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| data_table | true | SEM 观测指标表 | 潜变量指标或路径观测表 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| sem_results_json | json | fitMeasures、收敛/Heywood/正定性、路径与不变性阶梯 |
| sem_parameters_csv | csv | 估计参数与 CI 表 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `sem_spec` | object/string | true | true | —（无默认，必填时须显式给） | — |
| `estimator` | string | false | true | "MLR" | ["ML", "MLR", "WLSMV"] |
| `missing` | string | false | true | "fiml" | ["fiml", "listwise", "pairwise"] |
| `reference_loadings` | string | false | true | "std.lv" | ["std.lv", "first_fixed"] |
| `group_column` | string | false | true | —（无默认，必填时须显式给） | — |
| `run_invariance_ladder` | boolean | false | true | false | — |
| `competing_specs` | array | false | true | —（无默认，必填时须显式给） | {"items": {"type": "object"}} |
| `longitudinal` | boolean | false | true | false | — |
| `waves` | array | false | true | —（无默认，必填时须显式给） | {"items": {"type": "string"}} |
| `indirect_mc_draws` | integer | false | true | 2000 | {"minimum": 100} |
| `random_seed` | integer | false | true | 42 | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "stat.sem.cb",
    "status": "implemented",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "lavaan_converged_flag",
      "fit_measures_cfi_rmsea_srmr",
      "heywood_and_cov_positive_definite_checks",
      "invariance_delta_cfi_gate",
      "cross_sectional_claim_not_causal"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "横断面 SEM 不得宣称确定因果机制",
      "测量不变性未通过不得直接比较潜均值"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "sem_spec",
      "estimator",
      "missing",
      "reference_loadings",
      "group_column",
      "run_invariance_ladder",
      "competing_specs",
      "longitudinal",
      "waves",
      "indirect_mc_draws",
      "random_seed"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["stat.sem.cb"]` 注册插件类已实现并在离线 pytest 中有 `test_stat__sem__cb_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-40 `stat.sem.piecewise` — piecewiseSEM 局部方程 Fisher's C / dAIC 与随机效应结构方程（`implemented`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `stat.sem.piecewise` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `implemented` / `stat` / `piecewise_sem_data` |
| `runtime` | {"engine": "r-ext-env", "profile": "piecewisesem-2.3.2"} |
| 参数根 `additionalProperties` / `required` | `False` / `['piecewise_spec']` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| data_table | true | piecewise SEM 观测表 | 局部方程变量与分组列 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| piecewise_sem_json | json | Fisher's C/df/p、dAIC/c 与逐方程系数 |
| piecewise_coefs_csv | csv | 局部模型路径系数表 |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `piecewise_spec` | object/string | true | true | —（无默认，必填时须显式给） | — |
| `standardize` | string | false | true | "scale" | ["scale", "none"] |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "stat.sem.piecewise",
    "status": "implemented",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "dag_acyclic_preflight",
      "fishers_c_df_p_recorded",
      "k_zero_saturated_not_testable_flag",
      "submodel_count_matches"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "k=0 饱和模型不得报告伪造 p=1 拟合通过",
      "有向环未认证不得静默忽略"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": [
      "piecewise_spec",
      "standardize"
    ]
  }
}
```

- 真实执行绑定：`preset-runner` `get_plugin_registry()["stat.sem.piecewise"]` 注册插件类已实现并在离线 pytest 中有 `test_stat__sem__piecewise_positive`、拒绝/告警测试与置换/单位/性质测试。

#### C-41 `stat.sem.pls` — PLS-SEM 复合模型、HTMT 与 PLSpredict 预测力评估契约（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `stat.sem.pls` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `stat` / `planned_preflight` |
| `runtime` | {"engine": "r-ext-env", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| sem_indicator_table | true | SPEC 契约声明输入端口（sem_indicator_table） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| pls_sem_results_json | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "stat.sem.pls",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "小样本或探索目的本身不是使用 PLS-SEM 的充分理由；复合权重与共同方法偏差需明示",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset stat.sem.pls` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 外模型模式（Mode A 反映性 vs Mode B 形成性显式逐潜变量声明）、内模型邻接边列表（DAG 或显式声明允许的内生环）、测量权重方案（factorial/path/centroid）、bootstrap 次数 |
| 目标上游工具与运行时归属 | 扩展 R 4.5 变体前缀（`seminr` 或 `plspm`，需在 r45-extra 兄弟新前缀独立安装锁定并跑通 `library()` 后写入新 lock json；绝不改已有锁前缀） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 已知形成性指标权重与路径系数合成数据（n=400）：PLS 路径系数方向与真值一致且 bootstrap 95% CI 覆盖真值（设定蒙特卡洛容差）、Mode A/Mode B 标签在输出中不混用、交叉载荷矩阵报告与 HTMT 区分效度阈值标注启发来源、与 CB-SEM ML 估计不做数值相等断言 |

### 2.6 领域六：数据治理原子预设契约（category=gov，2 个；均已 planned，治理底座见第 6 节）

#### C-42 `gov.datalake_lakehouse_plan` — Iceberg 湖仓元数据治理、快照过期/孤儿文件清理窗口与分区演进安全计划（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `gov.datalake_lakehouse_plan` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `gov` / `planned_preflight` |
| `runtime` | {"engine": "python-uv", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| lakehouse_catalog_spec | true | SPEC 契约声明输入端口（lakehouse_catalog_spec） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| iceberg_maintenance_plan | json/table | 规划输出端口契约（未实现） |
| safety_guardrails_json | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "gov.datalake_lakehouse_plan",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "孤儿文件清理窗口短于在途任务时禁止执行物理删除；路径 authority 校验不可关闭",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset gov.datalake_lakehouse_plan` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 分层拓扑（raw/silver/gold 目录或命名空间声明）、表格式选择（parquet/iceberg/delta 白名单）、分区键列表（校验基数上限防小文件爆炸）、快照保留窗口（小时）与最长读事务窗口、孤儿文件扫描路径白名单 |
| 目标上游工具与运行时归属 | 技能纯 stdlib 规划与审计器（输出可执行计划 JSON 与配额/分区审计报告；若实际写 Iceberg 表需外部 pyiceberg 独立环境） |
| 未来转 `implemented` 的验收真值与性质测试设计 | 合成含小文件碎片分布与伪孤儿文件的目录树：分区数预估公式 `n_partitions * avg_files_per_part` 与实际规划一致、分区键基数超阈值触发 WARN 与合并建议、孤儿文件识别严格排除仍被快照元数据引用的文件（零误删不变量测试）、快照过期窗口小于最长读事务窗口 preflight 阻断 |

#### C-43 `gov.metadata_isa_mixs` — ISA-Tab / MIxS / SensorThings 2.0 元数据规范编译与图连接预检（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `gov.metadata_isa_mixs` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `gov` / `planned_preflight` |
| `runtime` | {"engine": "skill-stdlib", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| metadata_package_dir | true | SPEC 契约声明输入端口（metadata_package_dir） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| compiled_isa_tab | json/table | 规划输出端口契约（未实现） |
| metadata_compliance_report | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "gov.metadata_isa_mixs",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "必填本体字段未填不得伪造占位 term accession",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset gov.metadata_isa_mixs` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | ISA 目录路径或已解析图、`sample_id` 列映射表、MIxS 扩展包选择（如 soil/water/host_associated 白名单）与必需字段列表、实验单元列名 |
| 目标上游工具与运行时归属 | 技能纯 stdlib `isa_tab.py` + `contracts.py`（复用已实现底座）+ uv Python 元数据表校验 |
| 未来转 `implemented` 的验收真值与性质测试设计 | 合成多分叉 ISA 目录（1 Sample → 2 Extract → 2 Assay）：`sample_to_assays`/`assay_to_samples` 可达映射与手工邻接表完全相等（验证不按行 merge 错配）、缺失 MIxS 必填字段精确列出而非模糊评分、孤立 assay 警告码触发、`.env` 文件混入目录不进入哈希清单 |

### 2.7 领域七：公共数据挖掘原子预设契约（category=public，2 个；均已 planned，6 连接器 + 2 适配器见第 5 节）

#### C-44 `public.literature_corpus_mining` — 公共文献渠道（OpenAlex/Crossref）语料挖掘、DOI 去重与引用雪球合规计划（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `public.literature_corpus_mining` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `public` / `planned_preflight` |
| `runtime` | {"engine": "skill-stdlib", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| literature_query_spec | true | SPEC 契约声明输入端口（literature_query_spec） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| literature_corpus_snapshot | json/table | 规划输出端口契约（未实现） |
| dedup_report | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "public.literature_corpus_mining",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "付费墙文献不得绕过访问控制；预印本与正式发表版本不得重复计作独立证据",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset public.literature_corpus_mining` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 检索式与检索字段白名单、起止日期或年份范围、数据库顺序（openalex/crossref 两连接器）、去重 DOI 规范化规则、前向/后向雪球最大轮数与每轮 max_items 预算、撤稿/预印本过滤策略 |
| 目标上游工具与运行时归属 | 技能纯 stdlib 编排已实现 `source.openalex.works` 与 `source.crossref.works`（离线 FakeTransport 回放录制响应做确定性测试；在线须显式 `--online`） |
| 未来转 `implemented` 的验收真值与性质测试设计 | FakeTransport 多页脚本：规范化 DOI（去 `https://doi.org/`、去 `doi:` 前缀、小写、strip）后跨库重复率与唯一计数精确等于手算、引文雪球终止于无新节点或预算上限并标 `PARTIAL_TRUNCATED`、429/403 分类透传不重试语义不变、导出 PRISMA 风格计数表与快照 SHA-256 一一对应 |

#### C-45 `public.multiomics_crosswalk` — 公共组学跨库 accession 交叉映射（SRA/ENA/BioSample/MGnify/MetaboLights/PRIDE/MW 键空间）（`planned`）

| 字段 | 值 |
|---|---|
| `id` / `kind` / `version` | `public.multiomics_crosswalk` / `atomic` / `0.1.0` |
| `status` / `category` / `entry_stage` | `planned` / `public` / `planned_preflight` |
| `runtime` | {"engine": "skill-stdlib", "profile": "planned-external-or-internal-runtime"} |
| 参数根 `additionalProperties` / `required` | `False` / `[]` |

**输入端口（`accepted_inputs`）**

| port | required | semantic_type | description |
|---|---|---|---|
| accession_seed_list | true | SPEC 契约声明输入端口（accession_seed_list） | 详见 SPEC 契约卡片 |

**输出声明（`outputs`）**

| name | format | description |
|---|---|---|
| crosswalk_edge_table | json/table | 规划输出端口契约（未实现） |
| unresolved_accessions_csv | json/table | 规划输出端口契约（未实现） |

**参数 Schema（`parameters_schema` 与 `certified_parameters` 对照）**

| 参数 | type | required | certified | default | enum / 数值与结构约束 |
|---|---|---|---|---|---|
| `spec_note` | string | false | false | "planned_contract_only" | — |

**门禁、阈值来源、后验检查、敏感性与禁用声明**

```json
{
  "card_contract_extras": {
    "preset_id": "public.multiomics_crosswalk",
    "status": "planned",
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "planned_contract_only"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "ST（study）与 PR（project）键空间不得混用；手填来源不得标 API 已验证",
      "本预设当前为 planned 状态，调用 run 必须返回 PRESET_NOT_IMPLEMENTED，不得产出假结果"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    },
    "certified_parameters": []
  }
}
```

**`planned` 状态行为契约与目标深化设计（未实现，不产出任何计算结果）**

- 当前 CLI 行为：`preflight` 返回 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 且退出码 **0**（咨询性预检）；`plan` 抛 `ContractError("PRESET_NOT_IMPLEMENTED")` 由 `main` 捕获返回退出码 **2**；`run --preset public.multiomics_crosswalk` 直接返回退出码 **2** 且 stdout JSON `error.code == "PRESET_NOT_IMPLEMENTED"`（runner 层 `cmd_run_step` 若直接收到 planned 计划同样返回 rc=3、`status=planned_not_implemented`、`error.code=PRESET_NOT_IMPLEMENTED`）。
| 规划项 | 目标契约说明（属后续里程碑承诺，非当前已实现能力） |
|---|---|
| 目标认证参数设计 | 起始 accession 列表与类型（`PRJNA`/`SRP`/`SRR`/`MGYS` 正则识别）、目标层级（study/experiment/sample/run 必填其一）、ENA 字段白名单与 BioSample 映射字段、一级分析单元键（去重到目标层级） |
| 目标上游工具与运行时归属 | 技能纯 stdlib 编排 `source.ena.metadata`、`source.mgnify.v2_catalog`、`source.ncbi_sra.metadata`（离线 FakeTransport） |
| 未来转 `implemented` 的验收真值与性质测试设计 | FakeTransport 构造一个 BioProject 下 2 Sample × 每 Sample 3 lane Runs 的多层响应：在 `sample` 层级去重后样本数恰为 2 而非 6（防 lane 伪重复！）、`sample_to_runs` 一对多表完整列出 6 个 run 供追溯、`PRJNA`↔`SRP`/`ERP` 次级编号双键同时保留、缺失 BioSample 的 run 单列 unmatched 清单不静默丢弃 |

## 3. 13 个核心 JSON Schema 规范

### 3.1 校验器与关键字子集约束

- 13 个 Schema 文件位于 `skills/tanli-preset-analyst/schemas/*.schema.json`，声明 `$schema: https://json-schema.org/draft/2020-12/schema`，全部 13 个顶层 `additionalProperties: false`。
- 宿主技能运行时只用 Python 标准库：`contracts.py` 实现了 Draft 2020-12 的安全子集校验器，关键字白名单 `_SUPPORTED_KEYS` 为 `type, properties, required, additionalProperties, enum, const, items, minimum, maximum, exclusiveMinimum, exclusiveMaximum, minLength, maxLength, pattern, minItems, maxItems, uniqueItems, oneOf, anyOf, allOf` 加上元数据键 `$schema, $id, title, description, default, examples, $comment`。**遇到白名单外关键字（例如自定义 `format` 或 `$ref`）或 tuple 形式 `items` 直接返回错误/`UNSUPPORTED_SCHEMA_KEYWORD`，拒绝静默跳过**。`boolean` 不作为 `number/integer`，非有限浮点拒绝，`oneOf` 要求恰好匹配一个分支。
- 同时，仓库离线测试、`run_plugin`（`schemas_util.validate_schema`）与 `verify_goal.py` 在外部 uv Python 3.12 环境中用完整 `jsonschema` Draft 2020-12 `Draft202012Validator` 对 `run-result`、`run-plan`、`evidence-bundle`、`review-report`、`provenance` 等做全量交叉验证。

### 3.2 13 个 Schema 总表

| 文件 | title | `schema_version` const | 顶层必填字段 | 顶层字段数 | 顶层 additionalProperties |
|---|---|---|---|---|---|
| `dataset-manifest-v1.schema.json` | DatasetManifest v1 | `dataset-manifest/v1` | `schema_version`, `dataset_id`, `created_at`, `files`, `files_manifest_sha256`, `modality`, `classification` | 10 | False |
| `evidence-bundle-v1.schema.json` | EvidenceBundle v1 | `evidence-bundle/v1` | `schema_version`, `bundle_id`, `run_id`, `preset_id`, `generated_at`, `plan_sha256`, `inputs_sha256`, `n_observations`, `n_experimental_units`, `effects`, `assumptions`, `stress_tests`, `sensitivity_consistency`, `claims`, `artifacts`, `review_outcome`, `provenance_ref` | 20 | False |
| `evolution-candidate-v1.schema.json` | EvolutionCandidate v1 | `evolution-candidate/v1` | `schema_version`, `candidate_id`, `created_at`, `target_paths`, `unified_diff_path`, `unified_diff_sha256`, `hypothesis_zh`, `evidence_event_refs`, `status`, `touched_forbidden_zone` | 13 | False |
| `human-decision-v1.schema.json` | HumanDecision v1 | `human-decision/v1` | `schema_version`, `decision_id`, `gate`, `run_id`, `plan_id`, `plan_sha256`, `decided_at`, `actor_type`, `choice`, `selected_option_id`, `rationale_zh`, `record_sha256`, `prev_record_sha256` | 14 | False |
| `preset-manifest-v1.schema.json` | PresetManifest v1 | `—` | `id`, `kind`, `version`, `status`, `category`, `title_zh`, `entry_stage`, `accepted_inputs`, `outputs`, `parameters_schema`, `certified_parameters`, `runtime`, `human_gates`, `postchecks`, `forbidden_claims` | 18 | False |
| `provenance-bundle-v1.schema.json` | ProvenanceBundle (W3C PROV JSON shaped) v1 | `prov-json-shaped/v1` | `schema_version`, `prefix`, `entity`, `activity`, `agent`, `used`, `wasGeneratedBy`, `wasDerivedFrom`, `wasAttributedTo` | 11 | False |
| `quality-metric-v1.schema.json` | QualityMetric v1 | `—` | `metric_id`, `name`, `value`, `unit`, `status`, `threshold_source`, `scope` | 12 | False |
| `review-report-v1.schema.json` | ReviewReport v1 | `review-report/v1` | `schema_version`, `review_id`, `run_id`, `preset_id`, `reviewed_at`, `outcome`, `checks`, `summary_zh`, `review_sha256` | 9 | False |
| `run-plan-v1.schema.json` | RunPlan v1 | `run-plan/v1` | `schema_version`, `plan_id`, `run_id`, `preset_id`, `preset_version`, `created_at`, `inputs`, `parameters`, `resolved_params`, `environment_locks`, `dag`, `human_gates_required`, `decisions`, `input_hashes`, `plan_sha256` | 17 | False |
| `run-request-v1.schema.json` | RunRequest v1 | `run-request/v1` | `schema_version`, `request_id`, `preset_id`, `inputs`, `parameters`, `created_at` | 10 | False |
| `run-result-v1.schema.json` | RunResult v1 | `run-result/v1` | `schema_version`, `run_id`, `plan_id`, `preset_id`, `status`, `started_at`, `finished_at`, `exit_code`, `outputs`, `metrics`, `diagnostics`, `provenance_ref`, `result_sha256` | 20 | False |
| `sample-metadata-v1.schema.json` | SampleMetadata v1 | `—` | `sample_ids`, `columns`, `experimental_unit_column`, `unit_declarations`, `metadata_sha256` | 7 | False |
| `source-snapshot-v1.schema.json` | SourceSnapshot v1 | `source-snapshot/v1` | `schema_version`, `snapshot_id`, `source_id`, `connector_id`, `retrieved_at`, `query_canonical_sha256`, `request`, `pagination`, `item_count`, `items_sha256`, `payload_path`, `upstream_health`, `partial_truncated`, `redistribution_policy` | 17 | False |

### 3.3 13 个 Schema 逐字段明细表（含嵌套路径）

#### Schema `dataset-manifest-v1.schema.json`

- `$id`：`https://tanli.local/schemas/dataset-manifest-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：DatasetManifest v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| schema_version | const/enum | 是 | const=dataset-manifest/v1 |
| dataset_id | string | 是 | minLength=1 |
| created_at | string | 是 | minLength=1 |
| modality | string | 是 | enum=["amplicon", "metagenome", "long_read", "qpcr_absolute", "icp_ms", "lc_ms", "gc_ms", "msms", "...共18项"] |
| classification | string | 是 | enum=["public", "internal", "confidential", "sensitive_coordinates", "unpublished"] |
| files | array | 是 | minItems=1 |
| files[] | object | 否 | — |
| files[].path | string | 是 | minLength=1 |
| files[].sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| files[].size_bytes | integer | 是 | minimum=0 |
| files[].role | string | 是 | enum=["raw", "metadata", "manifest", "reference", "derived", "model", "other"] |
| files_manifest_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| redistribution_policy | string | 否 | enum=["open", "noncommercial_only", "share_alike", "restricted", "prohibited", "unknown"] |
| license_spdx | string | 否 | — |
| metadata | object | 否 | — |

#### Schema `evidence-bundle-v1.schema.json`

- `$id`：`https://tanli.local/schemas/evidence-bundle-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：EvidenceBundle v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| schema_version | const/enum | 是 | const=evidence-bundle/v1 |
| bundle_id | string | 是 | minLength=1 |
| run_id | string | 是 | minLength=1 |
| preset_id | string | 是 | minLength=1 |
| generated_at | string | 是 | minLength=1 |
| plan_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| inputs_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| n_observations | integer/null | 是 | minimum=0 |
| n_experimental_units | integer/null | 是 | minimum=0 |
| effects | array | 是 | — |
| effects[] | object | 否 | — |
| assumptions | object | 是 | — |
| assumptions.passed | array | 是 | — |
| assumptions.passed[] | string | 否 | — |
| assumptions.failed | array | 是 | — |
| assumptions.failed[] | string | 否 | — |
| assumptions.not_evaluable | array | 是 | — |
| assumptions.not_evaluable[] | string | 否 | — |
| stress_tests | array | 是 | — |
| stress_tests[] | object | 否 | — |
| sensitivity_consistency | string | 是 | enum=["consistent", "direction_consistent_magnitude_varies", "direction_disagrees", "not_tested", "not_applicable"] |
| claims | array | 是 | — |
| claims[] | object | 否 | — |
| claims[].claim_id | string | 是 | minLength=1 |
| claims[].text_zh | string | 是 | minLength=1 |
| claims[].confidence | string | 是 | enum=["high", "moderate", "tentative", "downgraded", "exploratory"] |
| claims[].claim_type | string | 是 | enum=["descriptive", "associational", "predictive", "causal_design_based", "mechanistic_hypothesis"] |
| claims[].evidence_refs | array | 是 | — |
| claims[].evidence_refs[] | string | 否 | — |
| claims[].limitations_zh | string | 是 | — |
| artifacts | array | 是 | — |
| artifacts[] | object | 否 | — |
| artifacts[].name | string | 是 | minLength=1 |
| artifacts[].path | string | 是 | minLength=1 |
| artifacts[].sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| review_outcome | string | 是 | enum=["PASS", "WARN_HUMAN", "NEEDS_REWORK", "BLOCK", "NOT_REVIEWED"] |
| methods_factual_zh_file | string | 否 | — |
| methods_factual_zh_sha256 | string | 否 | pattern=^[0-9a-f]{64}$ |
| provenance_ref | string | 是 | minLength=1 |
| environment_locks | object | 否 | — |

#### Schema `evolution-candidate-v1.schema.json`

- `$id`：`https://tanli.local/schemas/evolution-candidate-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：EvolutionCandidate v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| schema_version | const/enum | 是 | const=evolution-candidate/v1 |
| candidate_id | string | 是 | minLength=1 |
| created_at | string | 是 | minLength=1 |
| target_paths | array | 是 | minItems=1 |
| target_paths[] | string | 否 | minLength=1 |
| unified_diff_path | string | 是 | minLength=1 |
| unified_diff_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| base_tree_sha256 | string | 否 | pattern=^[0-9a-f]{64}$ |
| hypothesis_zh | string | 是 | minLength=1 |
| evidence_event_refs | array | 是 | — |
| evidence_event_refs[] | string | 否 | — |
| status | string | 是 | enum=["proposed", "rejected_forbidden_zone", "replaying", "replay_failed", "awaiting_canary_approval", "canary", "awaiting_stable_approval", "stable", "...共9项"] |
| touched_forbidden_zone | boolean | 是 | — |
| replay_metrics | object | 否 | — |
| approvals | array | 否 | — |
| approvals[] | object | 否 | — |

#### Schema `human-decision-v1.schema.json`

- `$id`：`https://tanli.local/schemas/human-decision-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：HumanDecision v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| schema_version | const/enum | 是 | const=human-decision/v1 |
| decision_id | string | 是 | minLength=1 |
| gate | string | 是 | enum=["G1", "G2", "G3", "EVOLVE_CANARY", "EVOLVE_STABLE", "EVOLVE_ROLLBACK"] |
| run_id | string | 是 | minLength=1 |
| plan_id | string | 是 | minLength=1 |
| plan_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| decided_at | string | 是 | minLength=1 |
| actor_type | string | 是 | enum=["human_user", "test_automation_approver"] |
| choice | string | 是 | enum=["approve", "reject", "modify_and_replan", "hold"] |
| selected_option_id | string | 是 | minLength=1 |
| decision_item_id | string | 否 | — |
| rationale_zh | string | 是 | — |
| record_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| prev_record_sha256 | string | 是 | — |

#### Schema `preset-manifest-v1.schema.json`

- `$id`：`https://tanli.local/schemas/preset-manifest-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：PresetManifest v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| id | string | 是 | pattern=^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$ |
| kind | string | 是 | enum=["atomic", "recipe"] |
| version | string | 是 | minLength=1 |
| status | string | 是 | enum=["implemented", "planned"] |
| category | string | 是 | enum=["core", "seq", "ms", "geo", "spectra", "stat", "gov", "public"] |
| title_zh | string | 是 | minLength=1 |
| entry_stage | string | 是 | — |
| accepted_inputs | array | 是 | minItems=1 |
| accepted_inputs[] | object | 否 | — |
| accepted_inputs[].port | string | 是 | minLength=1 |
| accepted_inputs[].semantic_type | string | 是 | minLength=1 |
| accepted_inputs[].required | boolean | 是 | — |
| accepted_inputs[].description | string | 否 | — |
| outputs | array | 是 | minItems=1 |
| outputs[] | object | 否 | — |
| outputs[].name | string | 是 | minLength=1 |
| outputs[].format | string | 是 | minLength=1 |
| outputs[].description | string | 是 | — |
| parameters_schema | object | 是 | — |
| parameters_schema.type | string | 是 | — |
| parameters_schema.properties | object | 否 | — |
| parameters_schema.required | array | 否 | — |
| parameters_schema.required[] | string | 否 | — |
| parameters_schema.additionalProperties | object | 否 | — |
| parameters_schema.minimum | number | 否 | — |
| parameters_schema.maximum | number | 否 | — |
| parameters_schema.enum | array | 否 | — |
| parameters_schema.default | object | 否 | — |
| certified_parameters | array | 是 | — |
| certified_parameters[] | string | 否 | — |
| runtime | object | 是 | — |
| runtime.engine | string | 是 | enum=["skill-stdlib", "python-uv", "qiime2-cli", "r-qiime-env", "r-ext-env", "mixed"] |
| runtime.profile | string | 是 | minLength=1 |
| runtime.qiime_family | string | 否 | — |
| runtime.oci_ref | string | 否 | — |
| threshold_sources | object | 否 | — |
| human_gates | array | 是 | — |
| human_gates[] | string | 否 | enum=["G1", "G2", "G3"] |
| postchecks | array | 是 | — |
| postchecks[] | string | 否 | — |
| sensitivity_variants | array | 否 | — |
| sensitivity_variants[] | object | 否 | — |
| forbidden_claims | array | 是 | — |
| forbidden_claims[] | string | 否 | — |
| dag | object | 否 | — |

#### Schema `provenance-bundle-v1.schema.json`

- `$id`：`https://tanli.local/schemas/provenance-bundle-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：ProvenanceBundle (W3C PROV JSON shaped) v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| schema_version | const/enum | 是 | const=prov-json-shaped/v1 |
| prefix | object | 是 | — |
| entity | object | 是 | — |
| activity | object | 是 | — |
| agent | object | 是 | — |
| used | object | 是 | — |
| wasGeneratedBy | object | 是 | — |
| wasDerivedFrom | object | 是 | — |
| wasAttributedTo | object | 是 | — |
| qiime_dag_notes | array | 否 | — |
| qiime_dag_notes[] | object | 否 | — |
| prov_bundle_sha256 | string | 否 | pattern=^[0-9a-f]{64}$ |

#### Schema `quality-metric-v1.schema.json`

- `$id`：`https://tanli.local/schemas/quality-metric-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：QualityMetric v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| metric_id | string | 是 | minLength=1 |
| name | string | 是 | minLength=1 |
| value | number/null | 是 | — |
| text_value | string | 否 | — |
| unit | string | 是 | — |
| status | string | 是 | enum=["PASS", "WARN", "FAIL", "NOT_EVALUABLE"] |
| reason_code | string | 否 | — |
| threshold_source | string | 是 | enum=["standard", "manufacturer", "literature", "lab_sop", "heuristic", "user_declared", "not_applicable"] |
| source_citation | string | 否 | — |
| scope | string | 是 | enum=["sample", "feature", "batch", "run", "dataset", "model", "channel"] |
| n | integer/null | 否 | minimum=0 |
| details | object | 否 | — |

#### Schema `review-report-v1.schema.json`

- `$id`：`https://tanli.local/schemas/review-report-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：ReviewReport v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| schema_version | const/enum | 是 | const=review-report/v1 |
| review_id | string | 是 | minLength=1 |
| run_id | string | 是 | minLength=1 |
| preset_id | string | 是 | minLength=1 |
| reviewed_at | string | 是 | minLength=1 |
| outcome | string | 是 | enum=["PASS", "WARN_HUMAN", "NEEDS_REWORK", "BLOCK"] |
| checks | array | 是 | minItems=1 |
| checks[] | object | 否 | — |
| checks[].check_id | string | 是 | minLength=1 |
| checks[].category | string | 是 | enum=["schema", "hash_integrity", "plan_binding", "statistical_assumption", "postcheck", "provenance", "claim_boundary", "security"] |
| checks[].status | string | 是 | enum=["PASS", "WARN", "FAIL", "NOT_EVALUABLE"] |
| checks[].message_zh | string | 是 | minLength=1 |
| checks[].details | object | 否 | — |
| summary_zh | string | 是 | minLength=1 |
| review_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |

#### Schema `run-plan-v1.schema.json`

- `$id`：`https://tanli.local/schemas/run-plan-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：RunPlan v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| schema_version | const/enum | 是 | const=run-plan/v1 |
| plan_id | string | 是 | minLength=1 |
| run_id | string | 是 | minLength=1 |
| preset_id | string | 是 | minLength=1 |
| preset_version | string | 是 | minLength=1 |
| created_at | string | 是 | minLength=1 |
| inputs | object | 是 | — |
| parameters | object | 是 | — |
| resolved_params | object | 是 | — |
| environment_locks | object | 是 | — |
| dag | array | 是 | — |
| dag[] | object | 否 | — |
| human_gates_required | array | 是 | — |
| human_gates_required[] | string | 否 | — |
| decisions | array | 是 | — |
| decisions[] | object | 否 | — |
| input_hashes | object | 是 | — |
| preflight_report | object | 否 | — |
| provenance_policy | object | 否 | — |
| plan_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |

#### Schema `run-request-v1.schema.json`

- `$id`：`https://tanli.local/schemas/run-request-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：RunRequest v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| schema_version | const/enum | 是 | const=run-request/v1 |
| request_id | string | 是 | minLength=1 |
| preset_id | string | 是 | minLength=1 |
| preset_version | string | 否 | minLength=1 |
| inputs | object | 是 | — |
| parameters | object | 是 | — |
| metadata_files | array | 否 | — |
| metadata_files[] | string | 否 | — |
| id_map_file | string | 否 | — |
| created_at | string | 是 | minLength=1 |
| requested_by | string | 否 | — |

#### Schema `run-result-v1.schema.json`

- `$id`：`https://tanli.local/schemas/run-result-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：RunResult v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| schema_version | const/enum | 是 | const=run-result/v1 |
| run_id | string | 是 | minLength=1 |
| plan_id | string | 是 | minLength=1 |
| preset_id | string | 是 | minLength=1 |
| plan_sha256 | string | 否 | pattern=^[0-9a-f]{64}$ |
| status | string | 是 | enum=["succeeded", "failed", "blocked_preflight", "rejected_provenance", "timeout", "planned_not_implemented"] |
| started_at | string | 是 | minLength=1 |
| finished_at | string | 是 | minLength=1 |
| exit_code | integer | 是 | — |
| outputs | array | 是 | — |
| outputs[] | object | 否 | — |
| outputs[].name | string | 是 | minLength=1 |
| outputs[].path | string | 是 | minLength=1 |
| outputs[].sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| outputs[].size_bytes | integer | 是 | minimum=0 |
| outputs[].semantic_type | string | 否 | — |
| outputs[].provenance_dropped_export | boolean | 否 | — |
| outputs[].parent_qza_uuid | string | 否 | — |
| metrics | array | 是 | — |
| metrics[] | object | 否 | — |
| diagnostics | object | 是 | — |
| claim_summary_zh | string | 否 | — |
| provenance_ref | string | 是 | minLength=1 |
| qiime_artifacts | array | 否 | — |
| qiime_artifacts[] | object | 否 | — |
| qza_validation | array | 否 | — |
| qza_validation[] | object | 否 | — |
| replay_provenance | object | 否 | — |
| sensitivity_consistency | string | 否 | enum=["consistent", "direction_consistent_magnitude_varies", "direction_disagrees", "not_tested", "not_applicable"] |
| error | object | 否 | — |
| result_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |

#### Schema `sample-metadata-v1.schema.json`

- `$id`：`https://tanli.local/schemas/sample-metadata-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：SampleMetadata v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| sample_ids | array | 是 | minItems=1 |
| sample_ids[] | string | 否 | minLength=1 |
| columns | array | 是 | minItems=1 |
| columns[] | object | 否 | — |
| columns[].name | string | 是 | minLength=1 |
| columns[].role | string | 是 | enum=["sample_id", "experimental_unit", "group", "covariate", "batch", "run_order", "concentration", "control_flag", "...共15项"] |
| columns[].value_type | string | 是 | enum=["string", "integer", "float", "boolean", "datetime"] |
| columns[].qiime_type | string | 否 | enum=["categorical", "numeric"] |
| columns[].unit | string | 否 | — |
| columns[].missing_tokens | array | 否 | — |
| columns[].missing_tokens[] | string | 否 | — |
| columns[].reference_level | string | 否 | — |
| experimental_unit_column | string | 是 | minLength=1 |
| unit_declarations | object | 是 | — |
| qiime_types_row | array | 否 | — |
| qiime_types_row[] | string | 否 | — |
| metadata_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| deidentified | boolean | 否 | — |

#### Schema `source-snapshot-v1.schema.json`

- `$id`：`https://tanli.local/schemas/source-snapshot-v1.schema.json`；`$schema`：`https://json-schema.org/draft/2020-12/schema`；`title`：SourceSnapshot v1。
| 字段路径 | type | 本层必填 | 约束 / 枚举 / const / pattern / 说明 |
|---|---|---|---|
| schema_version | const/enum | 是 | const=source-snapshot/v1 |
| snapshot_id | string | 是 | minLength=1 |
| source_id | string | 是 | minLength=1 |
| connector_id | string | 是 | minLength=1 |
| retrieved_at | string | 是 | minLength=1 |
| query_canonical_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| request | object | 是 | — |
| pagination | object | 是 | — |
| pagination.strategy | string | 是 | enum=["none", "cursor", "stac_next", "page_count_items", "offset_cap", "entrez_history", "limit_full"] |
| pagination.pages_fetched | integer | 是 | minimum=1 |
| pagination.complete | boolean | 是 | — |
| pagination.stop_reason | string | 否 | — |
| pagination.cursor_or_page_debug | object | 否 | — |
| item_count | integer | 是 | minimum=0 |
| duplicate_primary_keys | integer | 否 | minimum=0 |
| items_sha256 | string | 是 | pattern=^[0-9a-f]{64}$ |
| payload_path | string | 是 | minLength=1 |
| upstream_health | string | 是 | enum=["ok", "degraded", "error", "offline_fixture"] |
| partial_truncated | boolean | 是 | — |
| rate_limit_observed | object | 否 | — |
| redistribution_policy | string | 是 | — |
| citation_or_doi | string | 否 | — |

### 3.4 全部 13 个完整 JSON Schema 原文块

以下 13 个 `json` 块逐字对应磁盘 `schemas/<name>.schema.json` 内容（`json.loads` 后与磁盘文件相等），均为顶层 JSON 对象：
完整 Schema `dataset-manifest-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/dataset-manifest-v1.schema.json",
  "title": "DatasetManifest v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "dataset_id",
    "created_at",
    "files",
    "files_manifest_sha256",
    "modality",
    "classification"
  ],
  "properties": {
    "schema_version": {
      "const": "dataset-manifest/v1"
    },
    "dataset_id": {
      "type": "string",
      "minLength": 1
    },
    "created_at": {
      "type": "string",
      "minLength": 1
    },
    "modality": {
      "type": "string",
      "enum": [
        "amplicon",
        "metagenome",
        "long_read",
        "qpcr_absolute",
        "icp_ms",
        "lc_ms",
        "gc_ms",
        "msms",
        "fticr_ms",
        "ion_trap_ms",
        "msi",
        "uv_vis",
        "eem",
        "geo_raster",
        "geo_stac",
        "tabular_stats",
        "public_metadata",
        "multi_modal"
      ]
    },
    "classification": {
      "type": "string",
      "enum": [
        "public",
        "internal",
        "confidential",
        "sensitive_coordinates",
        "unpublished"
      ]
    },
    "files": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "path",
          "sha256",
          "size_bytes",
          "role"
        ],
        "properties": {
          "path": {
            "type": "string",
            "minLength": 1
          },
          "sha256": {
            "type": "string",
            "pattern": "^[0-9a-f]{64}$"
          },
          "size_bytes": {
            "type": "integer",
            "minimum": 0
          },
          "role": {
            "type": "string",
            "enum": [
              "raw",
              "metadata",
              "manifest",
              "reference",
              "derived",
              "model",
              "other"
            ]
          }
        }
      }
    },
    "files_manifest_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "redistribution_policy": {
      "type": "string",
      "enum": [
        "open",
        "noncommercial_only",
        "share_alike",
        "restricted",
        "prohibited",
        "unknown"
      ]
    },
    "license_spdx": {
      "type": "string"
    },
    "metadata": {
      "type": "object"
    }
  }
}
```

完整 Schema `evidence-bundle-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/evidence-bundle-v1.schema.json",
  "title": "EvidenceBundle v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "bundle_id",
    "run_id",
    "preset_id",
    "generated_at",
    "plan_sha256",
    "inputs_sha256",
    "n_observations",
    "n_experimental_units",
    "effects",
    "assumptions",
    "stress_tests",
    "sensitivity_consistency",
    "claims",
    "artifacts",
    "review_outcome",
    "provenance_ref"
  ],
  "properties": {
    "schema_version": {
      "const": "evidence-bundle/v1"
    },
    "bundle_id": {
      "type": "string",
      "minLength": 1
    },
    "run_id": {
      "type": "string",
      "minLength": 1
    },
    "preset_id": {
      "type": "string",
      "minLength": 1
    },
    "generated_at": {
      "type": "string",
      "minLength": 1
    },
    "plan_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "inputs_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "n_observations": {
      "type": [
        "integer",
        "null"
      ],
      "minimum": 0
    },
    "n_experimental_units": {
      "type": [
        "integer",
        "null"
      ],
      "minimum": 0
    },
    "effects": {
      "type": "array",
      "items": {
        "type": "object"
      }
    },
    "assumptions": {
      "type": "object",
      "required": [
        "passed",
        "failed",
        "not_evaluable"
      ],
      "properties": {
        "passed": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "failed": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "not_evaluable": {
          "type": "array",
          "items": {
            "type": "string"
          }
        }
      }
    },
    "stress_tests": {
      "type": "array",
      "items": {
        "type": "object"
      }
    },
    "sensitivity_consistency": {
      "type": "string",
      "enum": [
        "consistent",
        "direction_consistent_magnitude_varies",
        "direction_disagrees",
        "not_tested",
        "not_applicable"
      ]
    },
    "claims": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "claim_id",
          "text_zh",
          "confidence",
          "claim_type",
          "evidence_refs",
          "limitations_zh"
        ],
        "properties": {
          "claim_id": {
            "type": "string",
            "minLength": 1
          },
          "text_zh": {
            "type": "string",
            "minLength": 1
          },
          "confidence": {
            "type": "string",
            "enum": [
              "high",
              "moderate",
              "tentative",
              "downgraded",
              "exploratory"
            ]
          },
          "claim_type": {
            "type": "string",
            "enum": [
              "descriptive",
              "associational",
              "predictive",
              "causal_design_based",
              "mechanistic_hypothesis"
            ]
          },
          "evidence_refs": {
            "type": "array",
            "items": {
              "type": "string"
            }
          },
          "limitations_zh": {
            "type": "string"
          }
        }
      }
    },
    "artifacts": {
      "type": "array",
      "items": {
        "type": "object",
        "required": [
          "name",
          "path",
          "sha256"
        ],
        "properties": {
          "name": {
            "type": "string",
            "minLength": 1
          },
          "path": {
            "type": "string",
            "minLength": 1
          },
          "sha256": {
            "type": "string",
            "pattern": "^[0-9a-f]{64}$"
          }
        }
      }
    },
    "review_outcome": {
      "type": "string",
      "enum": [
        "PASS",
        "WARN_HUMAN",
        "NEEDS_REWORK",
        "BLOCK",
        "NOT_REVIEWED"
      ]
    },
    "methods_factual_zh_file": {
      "type": "string"
    },
    "methods_factual_zh_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "provenance_ref": {
      "type": "string",
      "minLength": 1
    },
    "environment_locks": {
      "type": "object"
    }
  }
}
```

完整 Schema `evolution-candidate-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/evolution-candidate-v1.schema.json",
  "title": "EvolutionCandidate v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "candidate_id",
    "created_at",
    "target_paths",
    "unified_diff_path",
    "unified_diff_sha256",
    "hypothesis_zh",
    "evidence_event_refs",
    "status",
    "touched_forbidden_zone"
  ],
  "properties": {
    "schema_version": {
      "const": "evolution-candidate/v1"
    },
    "candidate_id": {
      "type": "string",
      "minLength": 1
    },
    "created_at": {
      "type": "string",
      "minLength": 1
    },
    "target_paths": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "string",
        "minLength": 1
      }
    },
    "unified_diff_path": {
      "type": "string",
      "minLength": 1
    },
    "unified_diff_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "base_tree_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "hypothesis_zh": {
      "type": "string",
      "minLength": 1
    },
    "evidence_event_refs": {
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "status": {
      "type": "string",
      "enum": [
        "proposed",
        "rejected_forbidden_zone",
        "replaying",
        "replay_failed",
        "awaiting_canary_approval",
        "canary",
        "awaiting_stable_approval",
        "stable",
        "rolled_back"
      ]
    },
    "touched_forbidden_zone": {
      "type": "boolean"
    },
    "replay_metrics": {
      "type": "object"
    },
    "approvals": {
      "type": "array",
      "items": {
        "type": "object"
      }
    }
  }
}
```

完整 Schema `human-decision-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/human-decision-v1.schema.json",
  "title": "HumanDecision v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "decision_id",
    "gate",
    "run_id",
    "plan_id",
    "plan_sha256",
    "decided_at",
    "actor_type",
    "choice",
    "selected_option_id",
    "rationale_zh",
    "record_sha256",
    "prev_record_sha256"
  ],
  "properties": {
    "schema_version": {
      "const": "human-decision/v1"
    },
    "decision_id": {
      "type": "string",
      "minLength": 1
    },
    "gate": {
      "type": "string",
      "enum": [
        "G1",
        "G2",
        "G3",
        "EVOLVE_CANARY",
        "EVOLVE_STABLE",
        "EVOLVE_ROLLBACK"
      ]
    },
    "run_id": {
      "type": "string",
      "minLength": 1
    },
    "plan_id": {
      "type": "string",
      "minLength": 1
    },
    "plan_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "decided_at": {
      "type": "string",
      "minLength": 1
    },
    "actor_type": {
      "type": "string",
      "enum": [
        "human_user",
        "test_automation_approver"
      ]
    },
    "choice": {
      "type": "string",
      "enum": [
        "approve",
        "reject",
        "modify_and_replan",
        "hold"
      ]
    },
    "selected_option_id": {
      "type": "string",
      "minLength": 1
    },
    "decision_item_id": {
      "type": "string"
    },
    "rationale_zh": {
      "type": "string"
    },
    "record_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "prev_record_sha256": {
      "type": "string"
    }
  }
}
```

完整 Schema `preset-manifest-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/preset-manifest-v1.schema.json",
  "title": "PresetManifest v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "id",
    "kind",
    "version",
    "status",
    "category",
    "title_zh",
    "entry_stage",
    "accepted_inputs",
    "outputs",
    "parameters_schema",
    "certified_parameters",
    "runtime",
    "human_gates",
    "postchecks",
    "forbidden_claims"
  ],
  "properties": {
    "id": {
      "type": "string",
      "pattern": "^[a-z][a-z0-9_]*(\\.[a-z0-9_]+)+$"
    },
    "kind": {
      "type": "string",
      "enum": [
        "atomic",
        "recipe"
      ]
    },
    "version": {
      "type": "string",
      "minLength": 1
    },
    "status": {
      "type": "string",
      "enum": [
        "implemented",
        "planned"
      ]
    },
    "category": {
      "type": "string",
      "enum": [
        "core",
        "seq",
        "ms",
        "geo",
        "spectra",
        "stat",
        "gov",
        "public"
      ]
    },
    "title_zh": {
      "type": "string",
      "minLength": 1
    },
    "entry_stage": {
      "type": "string"
    },
    "accepted_inputs": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "port",
          "semantic_type",
          "required"
        ],
        "properties": {
          "port": {
            "type": "string",
            "minLength": 1
          },
          "semantic_type": {
            "type": "string",
            "minLength": 1
          },
          "required": {
            "type": "boolean"
          },
          "description": {
            "type": "string"
          }
        }
      }
    },
    "outputs": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "name",
          "format",
          "description"
        ],
        "properties": {
          "name": {
            "type": "string",
            "minLength": 1
          },
          "format": {
            "type": "string",
            "minLength": 1
          },
          "description": {
            "type": "string"
          }
        }
      }
    },
    "parameters_schema": {
      "type": "object",
      "required": [
        "type"
      ],
      "properties": {
        "type": {
          "type": "string"
        },
        "properties": {
          "type": "object"
        },
        "required": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "additionalProperties": {},
        "minimum": {
          "type": "number"
        },
        "maximum": {
          "type": "number"
        },
        "enum": {
          "type": "array"
        },
        "default": {}
      },
      "additionalProperties": true
    },
    "certified_parameters": {
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "runtime": {
      "type": "object",
      "required": [
        "engine",
        "profile"
      ],
      "properties": {
        "engine": {
          "type": "string",
          "enum": [
            "skill-stdlib",
            "python-uv",
            "qiime2-cli",
            "r-qiime-env",
            "r-ext-env",
            "mixed"
          ]
        },
        "profile": {
          "type": "string",
          "minLength": 1
        },
        "qiime_family": {
          "type": "string"
        },
        "oci_ref": {
          "type": "string"
        }
      }
    },
    "threshold_sources": {
      "type": "object"
    },
    "human_gates": {
      "type": "array",
      "items": {
        "type": "string",
        "enum": [
          "G1",
          "G2",
          "G3"
        ]
      }
    },
    "postchecks": {
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "sensitivity_variants": {
      "type": "array",
      "items": {
        "type": "object"
      }
    },
    "forbidden_claims": {
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "dag": {
      "type": "object"
    }
  }
}
```

完整 Schema `provenance-bundle-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/provenance-bundle-v1.schema.json",
  "title": "ProvenanceBundle (W3C PROV JSON shaped) v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "prefix",
    "entity",
    "activity",
    "agent",
    "used",
    "wasGeneratedBy",
    "wasDerivedFrom",
    "wasAttributedTo"
  ],
  "properties": {
    "schema_version": {
      "const": "prov-json-shaped/v1"
    },
    "prefix": {
      "type": "object"
    },
    "entity": {
      "type": "object"
    },
    "activity": {
      "type": "object"
    },
    "agent": {
      "type": "object"
    },
    "used": {
      "type": "object"
    },
    "wasGeneratedBy": {
      "type": "object"
    },
    "wasDerivedFrom": {
      "type": "object"
    },
    "wasAttributedTo": {
      "type": "object"
    },
    "qiime_dag_notes": {
      "type": "array",
      "items": {
        "type": "object"
      }
    },
    "prov_bundle_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    }
  }
}
```

完整 Schema `quality-metric-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/quality-metric-v1.schema.json",
  "title": "QualityMetric v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "metric_id",
    "name",
    "value",
    "unit",
    "status",
    "threshold_source",
    "scope"
  ],
  "properties": {
    "metric_id": {
      "type": "string",
      "minLength": 1
    },
    "name": {
      "type": "string",
      "minLength": 1
    },
    "value": {
      "type": [
        "number",
        "null"
      ]
    },
    "text_value": {
      "type": "string"
    },
    "unit": {
      "type": "string"
    },
    "status": {
      "type": "string",
      "enum": [
        "PASS",
        "WARN",
        "FAIL",
        "NOT_EVALUABLE"
      ]
    },
    "reason_code": {
      "type": "string"
    },
    "threshold_source": {
      "type": "string",
      "enum": [
        "standard",
        "manufacturer",
        "literature",
        "lab_sop",
        "heuristic",
        "user_declared",
        "not_applicable"
      ]
    },
    "source_citation": {
      "type": "string"
    },
    "scope": {
      "type": "string",
      "enum": [
        "sample",
        "feature",
        "batch",
        "run",
        "dataset",
        "model",
        "channel"
      ]
    },
    "n": {
      "type": [
        "integer",
        "null"
      ],
      "minimum": 0
    },
    "details": {
      "type": "object"
    }
  }
}
```

完整 Schema `review-report-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/review-report-v1.schema.json",
  "title": "ReviewReport v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "review_id",
    "run_id",
    "preset_id",
    "reviewed_at",
    "outcome",
    "checks",
    "summary_zh",
    "review_sha256"
  ],
  "properties": {
    "schema_version": {
      "const": "review-report/v1"
    },
    "review_id": {
      "type": "string",
      "minLength": 1
    },
    "run_id": {
      "type": "string",
      "minLength": 1
    },
    "preset_id": {
      "type": "string",
      "minLength": 1
    },
    "reviewed_at": {
      "type": "string",
      "minLength": 1
    },
    "outcome": {
      "type": "string",
      "enum": [
        "PASS",
        "WARN_HUMAN",
        "NEEDS_REWORK",
        "BLOCK"
      ]
    },
    "checks": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "required": [
          "check_id",
          "category",
          "status",
          "message_zh"
        ],
        "properties": {
          "check_id": {
            "type": "string",
            "minLength": 1
          },
          "category": {
            "type": "string",
            "enum": [
              "schema",
              "hash_integrity",
              "plan_binding",
              "statistical_assumption",
              "postcheck",
              "provenance",
              "claim_boundary",
              "security"
            ]
          },
          "status": {
            "type": "string",
            "enum": [
              "PASS",
              "WARN",
              "FAIL",
              "NOT_EVALUABLE"
            ]
          },
          "message_zh": {
            "type": "string",
            "minLength": 1
          },
          "details": {
            "type": "object"
          }
        }
      }
    },
    "summary_zh": {
      "type": "string",
      "minLength": 1
    },
    "review_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    }
  }
}
```

完整 Schema `run-plan-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/run-plan-v1.schema.json",
  "title": "RunPlan v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "plan_id",
    "run_id",
    "preset_id",
    "preset_version",
    "created_at",
    "inputs",
    "parameters",
    "resolved_params",
    "environment_locks",
    "dag",
    "human_gates_required",
    "decisions",
    "input_hashes",
    "plan_sha256"
  ],
  "properties": {
    "schema_version": {
      "const": "run-plan/v1"
    },
    "plan_id": {
      "type": "string",
      "minLength": 1
    },
    "run_id": {
      "type": "string",
      "minLength": 1
    },
    "preset_id": {
      "type": "string",
      "minLength": 1
    },
    "preset_version": {
      "type": "string",
      "minLength": 1
    },
    "created_at": {
      "type": "string",
      "minLength": 1
    },
    "inputs": {
      "type": "object",
      "additionalProperties": {
        "type": "string"
      }
    },
    "parameters": {
      "type": "object"
    },
    "resolved_params": {
      "type": "object"
    },
    "environment_locks": {
      "type": "object"
    },
    "dag": {
      "type": "array",
      "items": {
        "type": "object"
      }
    },
    "human_gates_required": {
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "decisions": {
      "type": "array",
      "items": {
        "type": "object"
      }
    },
    "input_hashes": {
      "type": "object"
    },
    "preflight_report": {
      "type": "object"
    },
    "provenance_policy": {
      "type": "object"
    },
    "plan_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    }
  }
}
```

完整 Schema `run-request-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/run-request-v1.schema.json",
  "title": "RunRequest v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "request_id",
    "preset_id",
    "inputs",
    "parameters",
    "created_at"
  ],
  "properties": {
    "schema_version": {
      "const": "run-request/v1"
    },
    "request_id": {
      "type": "string",
      "minLength": 1
    },
    "preset_id": {
      "type": "string",
      "minLength": 1
    },
    "preset_version": {
      "type": "string",
      "minLength": 1
    },
    "inputs": {
      "type": "object",
      "additionalProperties": {
        "type": "string"
      }
    },
    "parameters": {
      "type": "object"
    },
    "metadata_files": {
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "id_map_file": {
      "type": "string"
    },
    "created_at": {
      "type": "string",
      "minLength": 1
    },
    "requested_by": {
      "type": "string"
    }
  }
}
```

完整 Schema `run-result-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/run-result-v1.schema.json",
  "title": "RunResult v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "run_id",
    "plan_id",
    "preset_id",
    "status",
    "started_at",
    "finished_at",
    "exit_code",
    "outputs",
    "metrics",
    "diagnostics",
    "provenance_ref",
    "result_sha256"
  ],
  "properties": {
    "schema_version": {
      "const": "run-result/v1"
    },
    "run_id": {
      "type": "string",
      "minLength": 1
    },
    "plan_id": {
      "type": "string",
      "minLength": 1
    },
    "preset_id": {
      "type": "string",
      "minLength": 1
    },
    "plan_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "status": {
      "type": "string",
      "enum": [
        "succeeded",
        "failed",
        "blocked_preflight",
        "rejected_provenance",
        "timeout",
        "planned_not_implemented"
      ]
    },
    "started_at": {
      "type": "string",
      "minLength": 1
    },
    "finished_at": {
      "type": "string",
      "minLength": 1
    },
    "exit_code": {
      "type": "integer"
    },
    "outputs": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "name",
          "path",
          "sha256",
          "size_bytes"
        ],
        "properties": {
          "name": {
            "type": "string",
            "minLength": 1
          },
          "path": {
            "type": "string",
            "minLength": 1
          },
          "sha256": {
            "type": "string",
            "pattern": "^[0-9a-f]{64}$"
          },
          "size_bytes": {
            "type": "integer",
            "minimum": 0
          },
          "semantic_type": {
            "type": "string"
          },
          "provenance_dropped_export": {
            "type": "boolean"
          },
          "parent_qza_uuid": {
            "type": "string"
          }
        }
      }
    },
    "metrics": {
      "type": "array",
      "items": {
        "type": "object"
      }
    },
    "diagnostics": {
      "type": "object"
    },
    "claim_summary_zh": {
      "type": "string"
    },
    "provenance_ref": {
      "type": "string",
      "minLength": 1
    },
    "qiime_artifacts": {
      "type": "array",
      "items": {
        "type": "object"
      }
    },
    "qza_validation": {
      "type": "array",
      "items": {
        "type": "object"
      }
    },
    "replay_provenance": {
      "type": "object"
    },
    "sensitivity_consistency": {
      "type": "string",
      "enum": [
        "consistent",
        "direction_consistent_magnitude_varies",
        "direction_disagrees",
        "not_tested",
        "not_applicable"
      ]
    },
    "error": {
      "type": "object"
    },
    "result_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    }
  }
}
```

完整 Schema `sample-metadata-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/sample-metadata-v1.schema.json",
  "title": "SampleMetadata v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "sample_ids",
    "columns",
    "experimental_unit_column",
    "unit_declarations",
    "metadata_sha256"
  ],
  "properties": {
    "sample_ids": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "string",
        "minLength": 1
      }
    },
    "columns": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "name",
          "role",
          "value_type"
        ],
        "properties": {
          "name": {
            "type": "string",
            "minLength": 1
          },
          "role": {
            "type": "string",
            "enum": [
              "sample_id",
              "experimental_unit",
              "group",
              "covariate",
              "batch",
              "run_order",
              "concentration",
              "control_flag",
              "coordinate",
              "time",
              "depth",
              "fraction",
              "technical_replicate",
              "outcome",
              "weight"
            ]
          },
          "value_type": {
            "type": "string",
            "enum": [
              "string",
              "integer",
              "float",
              "boolean",
              "datetime"
            ]
          },
          "qiime_type": {
            "type": "string",
            "enum": [
              "categorical",
              "numeric"
            ]
          },
          "unit": {
            "type": "string"
          },
          "missing_tokens": {
            "type": "array",
            "items": {
              "type": "string"
            }
          },
          "reference_level": {
            "type": "string"
          }
        }
      }
    },
    "experimental_unit_column": {
      "type": "string",
      "minLength": 1
    },
    "unit_declarations": {
      "type": "object"
    },
    "qiime_types_row": {
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "metadata_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "deidentified": {
      "type": "boolean"
    }
  }
}
```

完整 Schema `source-snapshot-v1.schema.json`：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://tanli.local/schemas/source-snapshot-v1.schema.json",
  "title": "SourceSnapshot v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "snapshot_id",
    "source_id",
    "connector_id",
    "retrieved_at",
    "query_canonical_sha256",
    "request",
    "pagination",
    "item_count",
    "items_sha256",
    "payload_path",
    "upstream_health",
    "partial_truncated",
    "redistribution_policy"
  ],
  "properties": {
    "schema_version": {
      "const": "source-snapshot/v1"
    },
    "snapshot_id": {
      "type": "string",
      "minLength": 1
    },
    "source_id": {
      "type": "string",
      "minLength": 1
    },
    "connector_id": {
      "type": "string",
      "minLength": 1
    },
    "retrieved_at": {
      "type": "string",
      "minLength": 1
    },
    "query_canonical_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "request": {
      "type": "object"
    },
    "pagination": {
      "type": "object",
      "required": [
        "strategy",
        "pages_fetched",
        "complete"
      ],
      "properties": {
        "strategy": {
          "type": "string",
          "enum": [
            "none",
            "cursor",
            "stac_next",
            "page_count_items",
            "offset_cap",
            "entrez_history",
            "limit_full"
          ]
        },
        "pages_fetched": {
          "type": "integer",
          "minimum": 1
        },
        "complete": {
          "type": "boolean"
        },
        "stop_reason": {
          "type": "string"
        },
        "cursor_or_page_debug": {
          "type": "object"
        }
      }
    },
    "item_count": {
      "type": "integer",
      "minimum": 0
    },
    "duplicate_primary_keys": {
      "type": "integer",
      "minimum": 0
    },
    "items_sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "payload_path": {
      "type": "string",
      "minLength": 1
    },
    "upstream_health": {
      "type": "string",
      "enum": [
        "ok",
        "degraded",
        "error",
        "offline_fixture"
      ]
    },
    "partial_truncated": {
      "type": "boolean"
    },
    "rate_limit_observed": {
      "type": "object"
    },
    "redistribution_policy": {
      "type": "string"
    },
    "citation_or_doi": {
      "type": "string"
    }
  }
}
```

### 3.5 13 个对应合法实例 JSON 块（经双重 Schema 与自哈希实测）

每个实例块结构为 `{"schema_file": "<name>.schema.json", "instance": {...}}`。生成时与 `verify_goal.py` 复核时均执行：① `jsonschema.Draft202012Validator(schema).validate(instance)`；② 技能纯标准库 `contracts.validate(instance, schema)` 无错误；③ 对携带自哈希/计划哈希/清单哈希的实例复算哈希（`record_sha256`、`review_sha256`、`result_sha256`、`prov_bundle_sha256` 用 `canonical_sha256`（去自哈希字段本身），`plan_sha256` 用 `decisions.compute_plan_hash`（按 `PLAN_HASH_FIELDS` 子集哈希），`dataset-manifest.files_manifest_sha256` 为 `files` 数组的 `canonical_sha256`）。其中运行类实例（`run-plan/run-result/review-report/evidence-bundle/provenance/human-decision/quality-metric`）直接取自 E2E 真实 CLI 运行落盘产物（挑选体积最小者以紧凑展示），`evolution-candidate` 来自真实 SUVA bug 修复回放记录，`preset-manifest` 为磁盘真实 preset manifest 之一，`dataset-manifest` 来自真实 `local_dropzone` 适配器输出，`source-snapshot` 来自 FakeTransport 下 `RemoteConnector.fetch_snapshot` 真实分页封装。

实例 `dataset-manifest-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "dataset-manifest-v1.schema.json",
  "instance": {
    "schema_version": "dataset-manifest/v1",
    "dataset_id": "ds-c5c16478897a45c0",
    "created_at": "2026-12-20T03:20:57Z",
    "modality": "tabular_stats",
    "classification": "internal",
    "files": [
      {
        "path": "counts.csv",
        "sha256": "2f71a11cacea90534e8ee61dd170c767dd8ee532e979e96f9e79c0d989779663",
        "size_bytes": 32,
        "role": "metadata"
      },
      {
        "path": "env_metadata.csv",
        "sha256": "17a7047957e613a950d6e8f260414532488f8ac89bdcb70ec8acbbe7271e0553",
        "size_bytes": 30,
        "role": "metadata"
      }
    ],
    "files_manifest_sha256": "19137ebfdf7e46fb5006616b22bf96f7c09114df1f8320b69eda42151f0daa47",
    "redistribution_policy": "open",
    "license_spdx": "CC0-1.0",
    "metadata": {
      "source_kind": "local_dropzone",
      "recursive": false,
      "skipped_secret_count": 0,
      "skipped_symlinks": []
    }
  }
}
```

实例 `evidence-bundle-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "evidence-bundle-v1.schema.json",
  "instance": {
    "schema_version": "evidence-bundle/v1",
    "bundle_id": "evb-b16d375dfafc450f",
    "run_id": "run-df811186bbba4021",
    "preset_id": "core.cv_design",
    "generated_at": "2026-12-20T02:54:00Z",
    "plan_sha256": "4f92c531b7cb50099aa455057428caae8093157b26d95f0f11e4819e5b3a6674",
    "inputs_sha256": "71fd6907ca9b81325cfffa893888744599f2155a1fc044bbec373c4d483b01bf",
    "n_observations": 180,
    "n_experimental_units": 60,
    "effects": [],
    "assumptions": {
      "passed": [
        "折内训练/测试行互斥",
        "策略级隔离约束按设计执行"
      ],
      "failed": [],
      "not_evaluable": []
    },
    "stress_tests": [],
    "sensitivity_consistency": "not_applicable",
    "claims": [
      {
        "claim_id": "C_descriptive_summary",
        "text_zh": "生成 5 个 group 交叉验证折（folds_sha256=e9791d6032e400cc…）。",
        "confidence": "moderate",
        "claim_type": "descriptive",
        "evidence_refs": [
          "run-result.json"
        ],
        "limitations_zh": "需结合实验设计与外部重复验证解读。"
      }
    ],
    "artifacts": [
      {
        "name": "folds_json",
        "path": "artifacts/00_000_folds.json",
        "sha256": "962cf520f62bd9a91ce546cf3691e1669871d48e82df02e0f8e3737fe79dfdc7"
      },
      {
        "name": "fold_summary_csv",
        "path": "artifacts/01_001_fold_summary.csv",
        "sha256": "14d78d822b4e3dd1c4caae88f4c82dd1040d2527239b7cdc55187dd2a28d8bd0"
      }
    ],
    "review_outcome": "PASS",
    "methods_factual_zh_file": "methods_factual_zh.md",
    "methods_factual_zh_sha256": "beccee20bac46103a5bee1ecc58e2d463c577f2f9dc648c684dda5186198b624",
    "provenance_ref": "provenance.json",
    "environment_locks": {
      "runner_config.json": "89cc8fbb073940d9557c67277893fa1a1f218f51cccbd093348cdcfcee900f5d",
      "envs/qiime2-2026.10.lock.json": "ff4f0e1cda96e16bccfdb1c6ae0180ecdbe22008e97b1874189b5fc0af5428ef",
      "envs/r45-extra.lock.json": "010de5b5a24219ac2dbd3c444f593032071cf96b8c3c129bf69c8f2a8a1b19ff",
      "envs/environment_manifest.json": "be6685199b38a9b5dbddb7ddef356efdc5f82a4fa191d481a17195e073ead3a3",
      "uv.lock": "ff1f4c8e9925e0684314d50c3019de34ef5294cb554b2ebccac05121acfeef37"
    }
  }
}
```

实例 `evolution-candidate-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "evolution-candidate-v1.schema.json",
  "instance": {
    "schema_version": "evolution-candidate/v1",
    "candidate_id": "spec_example_cand",
    "created_at": "2026-12-20T03:20:57Z",
    "target_paths": [
      "src/suva_tool.py"
    ],
    "unified_diff_path": "/tmp/tanli_spec_inst_6fu0k4ep/evo_work/spec_example_cand/candidate.diff",
    "unified_diff_sha256": "c11a17438c0751eda88f38e9ef5353ce7f9dfc7f0bf1063f136d5e9b8e475a13",
    "base_tree_sha256": "a4067b377f1850b802f298b6cf9a0ab0a51c6137c9ffc09ece8fd82706f6d5a0",
    "hypothesis_zh": "离线候选补丁回放（候选 ID spec_example_cand）",
    "evidence_event_refs": [],
    "status": "awaiting_canary_approval",
    "touched_forbidden_zone": false,
    "replay_metrics": {
      "visible_passed": true,
      "hidden_passed": true,
      "visible_metrics": {
        "passed": 3,
        "total": 3
      },
      "hidden_metrics": {
        "passed": 50,
        "total": 50
      },
      "n_hidden_cases": 50,
      "hidden_seeds_used": [
        101,
        202
      ],
      "evaluator_exit_code": 0,
      "integrity_ok": true,
      "stdout_tail": "",
      "stderr_tail": "",
      "promotable": true
    },
    "approvals": []
  }
}
```

实例 `human-decision-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "human-decision-v1.schema.json",
  "instance": {
    "actor_type": "test_automation_approver",
    "choice": "approve",
    "decided_at": "2026-12-20T02:54:17Z",
    "decision_id": "dec-e35e6f3b861c479e",
    "gate": "G1",
    "plan_id": "plan-0b226c2a144c49e1",
    "plan_sha256": "901ad2fc4a22766ebd3c366d46317490e5e3b4ab7ce40b31d96abaabe7dbb931",
    "prev_record_sha256": "GENESIS",
    "rationale_zh": "审批 G1",
    "record_sha256": "9c84655e4d3f240ed9596e7d967849c6fb475a6b5dddbfd6f3e3cc9a17756336",
    "run_id": "run-6f0872b6d4804e85",
    "schema_version": "human-decision/v1",
    "selected_option_id": "approve_reviewed_plan"
  }
}
```

实例 `preset-manifest-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "preset-manifest-v1.schema.json",
  "instance": {
    "id": "stat.sem.piecewise",
    "kind": "atomic",
    "version": "0.1.0",
    "status": "implemented",
    "category": "stat",
    "title_zh": "piecewiseSEM 局部方程 Fisher's C / dAIC 与随机效应结构方程",
    "entry_stage": "piecewise_sem_data",
    "accepted_inputs": [
      {
        "port": "data_table",
        "semantic_type": "piecewise SEM 观测表",
        "required": true,
        "description": "局部方程变量与分组列"
      }
    ],
    "outputs": [
      {
        "name": "piecewise_sem_json",
        "format": "json",
        "description": "Fisher's C/df/p、dAIC/c 与逐方程系数"
      },
      {
        "name": "piecewise_coefs_csv",
        "format": "csv",
        "description": "局部模型路径系数表"
      }
    ],
    "parameters_schema": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "piecewise_spec": {
          "type": [
            "object",
            "string"
          ]
        },
        "standardize": {
          "type": "string",
          "enum": [
            "scale",
            "none"
          ],
          "default": "scale"
        }
      },
      "required": [
        "piecewise_spec"
      ]
    },
    "certified_parameters": [
      "piecewise_spec",
      "standardize"
    ],
    "runtime": {
      "engine": "r-ext-env",
      "profile": "piecewisesem-2.3.2"
    },
    "threshold_sources": {},
    "human_gates": [
      "G1"
    ],
    "postchecks": [
      "dag_acyclic_preflight",
      "fishers_c_df_p_recorded",
      "k_zero_saturated_not_testable_flag",
      "submodel_count_matches"
    ],
    "sensitivity_variants": [],
    "forbidden_claims": [
      "k=0 饱和模型不得报告伪造 p=1 拟合通过",
      "有向环未认证不得静默忽略"
    ],
    "dag": {
      "steps": [
        {
          "id": "step_1_execute",
          "depends_on": [],
          "kind": "plugin_step"
        }
      ]
    }
  }
}
```

实例 `provenance-bundle-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "provenance-bundle-v1.schema.json",
  "instance": {
    "schema_version": "prov-json-shaped/v1",
    "prefix": {
      "tanli": "https://tanli.local/ns/",
      "prov": "http://www.w3.org/ns/prov#",
      "xsd": "http://www.w3.org/2001/XMLSchema#"
    },
    "entity": {
      "tanli:input-data_table": {
        "prov:type": "tanli:DatasetSnapshot",
        "tanli:inputPort": "data_table",
        "tanli:sha256": "0363cc3fa3468d465e1de8d7db051bca7e6f58b840e2375788a6dce43a67789a"
      },
      "tanli:output-0": {
        "prov:type": "tanli:RunOutputFile",
        "tanli:name": "folds_json",
        "tanli:sha256": "962cf520f62bd9a91ce546cf3691e1669871d48e82df02e0f8e3737fe79dfdc7"
      },
      "tanli:output-1": {
        "prov:type": "tanli:RunOutputFile",
        "tanli:name": "fold_summary_csv",
        "tanli:sha256": "14d78d822b4e3dd1c4caae88f4c82dd1040d2527239b7cdc55187dd2a28d8bd0"
      }
    },
    "activity": {
      "tanli:activity-run-df811186bbba4021": {
        "prov:type": "tanli:PresetRun",
        "tanli:presetId": "core.cv_design",
        "tanli:planId": "plan-4fa9d8aca86a4f8e",
        "tanli:planSha256": "4f92c531b7cb50099aa455057428caae8093157b26d95f0f11e4819e5b3a6674",
        "tanli:startedAtTime": "2026-12-20T02:54:00Z",
        "tanli:endedAtTime": "2026-12-20T02:54:00Z",
        "tanli:status": "succeeded"
      }
    },
    "agent": {
      "tanli:preset_analyst_agent": {
        "prov:type": "tanli:SkillAgent",
        "prov:label": "tanli-preset-analyst / preset-runner"
      }
    },
    "used": {
      "tanli:use-0": {
        "prov:activity": "tanli:activity-run-df811186bbba4021",
        "prov:entity": "tanli:input-data_table"
      }
    },
    "wasGeneratedBy": {
      "tanli:wgb-0": {
        "prov:entity": "tanli:output-0",
        "prov:activity": "tanli:activity-run-df811186bbba4021"
      },
      "tanli:wgb-1": {
        "prov:entity": "tanli:output-1",
        "prov:activity": "tanli:activity-run-df811186bbba4021"
      }
    },
    "wasDerivedFrom": {
      "tanli:wdf-0-0": {
        "prov:generatedEntity": "tanli:output-0",
        "prov:usedEntity": "tanli:input-data_table"
      },
      "tanli:wdf-1-0": {
        "prov:generatedEntity": "tanli:output-1",
        "prov:usedEntity": "tanli:input-data_table"
      }
    },
    "wasAttributedTo": {
      "tanli:attr-0": {
        "prov:entity": "tanli:output-0",
        "prov:agent": "tanli:preset_analyst_agent"
      },
      "tanli:attr-1": {
        "prov:entity": "tanli:output-1",
        "prov:agent": "tanli:preset_analyst_agent"
      }
    },
    "qiime_dag_notes": [],
    "prov_bundle_sha256": "df36433cfcd036f88735e36689de25b773a8fc219f1e6f0ff1a4164be2e45645"
  }
}
```

实例 `quality-metric-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "quality-metric-v1.schema.json",
  "instance": {
    "metric_id": "parafac_project_n_samples",
    "name": "冻结模型投影新样品数",
    "value": 45.0,
    "unit": "samples",
    "status": "PASS",
    "threshold_source": "not_applicable",
    "scope": "dataset"
  }
}
```

实例 `review-report-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "review-report-v1.schema.json",
  "instance": {
    "schema_version": "review-report/v1",
    "review_id": "rev-818088f40def4abc",
    "run_id": "run-78ceee4a8b3144ad",
    "preset_id": "spectra.eem.parafac",
    "reviewed_at": "2026-12-20T02:53:56Z",
    "outcome": "PASS",
    "checks": [
      {
        "check_id": "C01_SCHEMA_VALID",
        "category": "schema",
        "status": "PASS",
        "message_zh": "run-result 通过 run-result-v1 Schema 校验",
        "details": {}
      },
      {
        "check_id": "C02_RESULT_SELF_HASH",
        "category": "hash_integrity",
        "status": "PASS",
        "message_zh": "run-result result_sha256 自哈希校验通过",
        "details": {}
      },
      {
        "check_id": "C03_PLAN_BINDING",
        "category": "plan_binding",
        "status": "PASS",
        "message_zh": "plan_sha256/run_id 与已批准 RunPlan 一致",
        "details": {}
      },
      {
        "check_id": "C04_EXECUTION_SUCCEEDED",
        "category": "postcheck",
        "status": "PASS",
        "message_zh": "运行器真实执行成功退出码 0",
        "details": {}
      },
      {
        "check_id": "C05_INPUT_HASH_BINDING",
        "category": "hash_integrity",
        "status": "PASS",
        "message_zh": "实际执行输入内容哈希与计划声明完全一致",
        "details": {}
      },
      {
        "check_id": "C06_OUTPUT_FILE_HASHES",
        "category": "hash_integrity",
        "status": "PASS",
        "message_zh": "全部 2 个声明产物重算 SHA-256 一致",
        "details": {}
      },
      {
        "check_id": "C07_PLUGIN_POSTCHECKS",
        "category": "postcheck",
        "status": "PASS",
        "message_zh": "插件后验检查汇总（1 项，NOT_EVALUABLE 不计入 PASS）",
        "details": {
          "statuses": [
            "PASS"
          ]
        }
      },
      {
        "check_id": "C08_ASSUMPTIONS",
        "category": "statistical_assumption",
        "status": "PASS",
        "message_zh": "统计/模型前提通过 2 项、失败 0 项、未评估 0 项",
        "details": {
          "failed": [],
          "not_evaluable": []
        }
      },
      {
        "check_id": "C09_SENSITIVITY_CONSISTENCY",
        "category": "statistical_assumption",
        "status": "PASS",
        "message_zh": "敏感性一致性状态: not_applicable",
        "details": {}
      },
      {
        "check_id": "C10_PROVENANCE_PRESENT",
        "category": "provenance",
        "status": "PASS",
        "message_zh": "PROV 引用存在（非 QIIME 链或无 QZA 清单）",
        "details": {}
      },
      {
        "check_id": "C11_CLAIM_AND_SECURITY_BOUNDARY",
        "category": "claim_boundary",
        "status": "PASS",
        "message_zh": "禁用措辞检查通过",
        "details": {}
      }
    ],
    "summary_zh": "审查结论 PASS：共 11 项检查，PASS 11、WARN 0、FAIL 0、NOT_EVALUABLE 0。（NOT_EVALUABLE 不计作 PASS；本结论仅由结构化 JSON 计算，不解析任何 Markdown 文本。）",
    "review_sha256": "7dec43524fc179a030dd351cbb3ea4c8d9a383a584e2cff259061dc1626903ec"
  }
}
```

实例 `run-plan-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "run-plan-v1.schema.json",
  "instance": {
    "schema_version": "run-plan/v1",
    "plan_id": "plan-4fa9d8aca86a4f8e",
    "run_id": "run-df811186bbba4021",
    "preset_id": "core.cv_design",
    "preset_version": "0.1.0",
    "created_at": "2026-12-20T02:53:59Z",
    "inputs": {
      "data_table": "/WORKSPACE/Dev/TanLi/preset-runner/outputs/e2e_smoke_234/s3_crossmodal_glm_gam_ml/work_root/runs/run-29bfe1184c7441d2/files/000_aligned_table.csv"
    },
    "parameters": {
      "cv_strategy": "group",
      "group_column": "unit_id",
      "n_splits": 5,
      "random_seed": 42
    },
    "resolved_params": {
      "study_column": "study_id",
      "time_column": "sampling_time",
      "x_col": "x_m",
      "y_col": "y_m",
      "buffer_m": 0.0,
      "time_gap_hours": 0.0,
      "cv_strategy": "group",
      "group_column": "unit_id",
      "n_splits": 5,
      "random_seed": 42
    },
    "environment_locks": {
      "runner_config.json": "89cc8fbb073940d9557c67277893fa1a1f218f51cccbd093348cdcfcee900f5d",
      "envs/qiime2-2026.10.lock.json": "ff4f0e1cda96e16bccfdb1c6ae0180ecdbe22008e97b1874189b5fc0af5428ef",
      "envs/r45-extra.lock.json": "010de5b5a24219ac2dbd3c444f593032071cf96b8c3c129bf69c8f2a8a1b19ff",
      "envs/environment_manifest.json": "be6685199b38a9b5dbddb7ddef356efdc5f82a4fa191d481a17195e073ead3a3",
      "uv.lock": "ff1f4c8e9925e0684314d50c3019de34ef5294cb554b2ebccac05121acfeef37"
    },
    "dag": [
      {
        "id": "step_1_execute",
        "depends_on": [],
        "kind": "plugin_step"
      }
    ],
    "human_gates_required": [
      "G1"
    ],
    "decisions": [],
    "input_hashes": {
      "data_table": "0363cc3fa3468d465e1de8d7db051bca7e6f58b840e2375788a6dce43a67789a"
    },
    "preflight_report": {
      "grade": "GREEN",
      "warnings": [],
      "not_evaluable_hints": [],
      "preflight_report_sha256": "a20052136a4a79a00ea7a750d2141097e218c39b3b6754c11ce1b12ee072e7a5"
    },
    "provenance_policy": {
      "qiime_native_provenance": false,
      "export_boundary_policy": "provenance_dropped_export marked with parent .qza UUID and SHA-256",
      "retain_qza_qzv": true,
      "no_semantic_type_laundering": true,
      "no_rarefied_table_for_da": true
    },
    "plan_sha256": "4f92c531b7cb50099aa455057428caae8093157b26d95f0f11e4819e5b3a6674"
  }
}
```

实例 `run-request-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "run-request-v1.schema.json",
  "instance": {
    "schema_version": "run-request/v1",
    "request_id": "plan-4fa9d8aca86a4f8e",
    "preset_id": "core.cv_design",
    "preset_version": "0.1.0",
    "inputs": {
      "data_table": "/WORKSPACE/Dev/TanLi/preset-runner/outputs/e2e_smoke_234/s3_crossmodal_glm_gam_ml/work_root/runs/run-29bfe1184c7441d2/files/000_aligned_table.csv"
    },
    "parameters": {
      "study_column": "study_id",
      "time_column": "sampling_time",
      "x_col": "x_m",
      "y_col": "y_m",
      "buffer_m": 0.0,
      "time_gap_hours": 0.0,
      "cv_strategy": "group",
      "group_column": "unit_id",
      "n_splits": 5,
      "random_seed": 42
    },
    "created_at": "2026-12-20T02:53:59Z"
  }
}
```

实例 `run-result-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "run-result-v1.schema.json",
  "instance": {
    "schema_version": "run-result/v1",
    "run_id": "run-df811186bbba4021",
    "plan_id": "plan-4fa9d8aca86a4f8e",
    "plan_sha256": "4f92c531b7cb50099aa455057428caae8093157b26d95f0f11e4819e5b3a6674",
    "preset_id": "core.cv_design",
    "status": "succeeded",
    "started_at": "2026-12-20T02:54:00Z",
    "finished_at": "2026-12-20T02:54:00Z",
    "exit_code": 0,
    "outputs": [
      {
        "name": "folds_json",
        "path": "files/000_folds.json",
        "sha256": "962cf520f62bd9a91ce546cf3691e1669871d48e82df02e0f8e3737fe79dfdc7",
        "size_bytes": 30169
      },
      {
        "name": "fold_summary_csv",
        "path": "files/001_fold_summary.csv",
        "sha256": "14d78d822b4e3dd1c4caae88f4c82dd1040d2527239b7cdc55187dd2a28d8bd0",
        "size_bytes": 273
      }
    ],
    "metrics": [],
    "diagnostics": {
      "n_observations": 180,
      "n_experimental_units": 60,
      "assumptions": {
        "passed": [
          "折内训练/测试行互斥",
          "策略级隔离约束按设计执行"
        ],
        "failed": [],
        "not_evaluable": []
      },
      "exclusions": {},
      "folds_sha256": "e9791d6032e400cc893e3d7a34cb47b127ccdddca862121fcea465c09bb4407f",
      "n_splits_actual": 5,
      "postchecks": [
        {
          "code": "folds_nonempty_and_disjoint_rows",
          "status": "PASS",
          "message_zh": "实际非空折数 5，每折训练/测试行索引零重叠"
        },
        {
          "code": "groups_never_cross_folds",
          "status": "PASS",
          "message_zh": "分组跨折重叠检查结果 all_groups_ok=True"
        }
      ],
      "effects": [],
      "stress_tests": [],
      "method_facts": {
        "software_versions": {
          "python_runner": "3.12.16",
          "runner_package": "tanli-preset-runner 0.1.0"
        },
        "executed_steps": [
          "加载预设插件 core.cv_design 并执行计算",
          "生成 group 交叉验证折设计（n_splits=5, seed=42）"
        ],
        "exclusions": {}
      },
      "started_at": "2026-12-20T02:54:00Z",
      "finished_at": "2026-12-20T02:54:00Z",
      "executed_steps": [
        "加载预设插件 core.cv_design 并执行计算",
        "生成 group 交叉验证折设计（n_splits=5, seed=42）"
      ],
      "duration_s": 0.009
    },
    "provenance_ref": "provenance.json",
    "claim_summary_zh": "生成 5 个 group 交叉验证折（folds_sha256=e9791d6032e400cc…）。",
    "sensitivity_consistency": "not_applicable",
    "result_sha256": "a48fe28907470fc4d9ceff7d7a102189f76f3e83b4dbbf9584f27905aa8b6038"
  }
}
```

实例 `sample-metadata-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "sample-metadata-v1.schema.json",
  "instance": {
    "sample_ids": [
      "S01",
      "S02",
      "S03"
    ],
    "columns": [
      {
        "name": "sample_id",
        "role": "sample_id",
        "value_type": "string",
        "qiime_type": "categorical"
      },
      {
        "name": "subject_id",
        "role": "experimental_unit",
        "value_type": "string",
        "qiime_type": "categorical"
      },
      {
        "name": "doc_mg_l",
        "role": "covariate",
        "value_type": "float",
        "unit": "mg/L",
        "qiime_type": "numeric"
      }
    ],
    "experimental_unit_column": "subject_id",
    "unit_declarations": {
      "doc_mg_l": "mg/L"
    },
    "qiime_types_row": [
      "#q2:types",
      "categorical",
      "categorical",
      "numeric"
    ],
    "metadata_sha256": "14cdc9b812e10baa0b6aa24e0163a155edc1f2b49ea7f1bd90a3773b5dea0de1",
    "deidentified": true
  }
}
```

实例 `source-snapshot-v1.schema.json`（已实测校验通过）：

```json
{
  "schema_file": "source-snapshot-v1.schema.json",
  "instance": {
    "schema_version": "source-snapshot/v1",
    "snapshot_id": "snap-9f26bacc6e5441e1",
    "source_id": "qsrc:mgnify:f025bc87534ab81d",
    "connector_id": "source.mgnify.v2_catalog",
    "retrieved_at": "2026-12-20T03:20:57Z",
    "query_canonical_sha256": "f025bc87534ab81d8db41c9eb4eb000aa11c22ea4e3936cc0d8c78f9d2e08498",
    "request": {
      "query_normalized_keys": [
        "page_size",
        "resource"
      ],
      "api_version": "MGnify API v2 (v1 deprecated 2026-06)",
      "redistribution_policy_note": "EMBL-EBI MGnify public metadata; cite study accessions and MGnify DOI",
      "credentials_sent": []
    },
    "pagination": {
      "strategy": "page_count_items",
      "pages_fetched": 1,
      "complete": true,
      "stop_reason": "COUNT_REACHED"
    },
    "item_count": 1,
    "duplicate_primary_keys": 0,
    "items_sha256": "985cb86aa09276fc1e2709116b2eb7f7035dfc0968df9603ace84dc2953d0dbd",
    "payload_path": "items.json",
    "upstream_health": "offline_fixture",
    "partial_truncated": false,
    "rate_limit_observed": {},
    "redistribution_policy": "respect_upstream_license_and_cite_source_doi_or_accession",
    "citation_or_doi": "MGnify https://www.ebi.ac.uk/metagenomics/ ; https://doi.org/10.1093/nar/gkad1003 (verify current NAR entry)"
  }
}
```

## 4. 配方（Recipes）与多预设编排契约

### 4.1 配方执行模型（宿主按 DAG 分步驱动，非一键黑盒）

- 4 个配方 JSON 存放于 `presets/recipes/*.json`，随 `presets` 白名单目录打进发布包，并通过 `catalog` CLI 的 `recipes` 字段索引（`catalog.json` 的 `recipes` 列表含 `id` 与 `file`）。
- **当前 `preset_cli.py` 不提供 `run-recipe` 自动执行子命令**：配方是可审计的声明式编排模板，由宿主 Agent（按 `SKILL.md` 四阶段 `intake-preflight → plan-review → execute-or-bundle → evidence-and-evolve`）按 `steps[*].depends_on` 拓扑顺序逐步调用真实 CLI：对 `kind == "recipe"` 中每个含 `preset_id` 的步骤分别执行 `preflight → plan → approve(所有要求 gate) → run → review → export-evidence`，再把该步真实产物路径按 `bindings` 传给下游步骤的 `inputs`。每一步都有独立的 `plan_sha256` 与人类审批链，配方绝不把后步与前步合并绕过审批。
- `manifest.outputs` 与 `run-result.json.outputs` 的关系：`manifest.outputs` 是预设的逻辑产物契约摘要；实际 `run-result.json.outputs` 是由 `plugin_base.py` 统一阶段复制的**全部产物文件清单**（= `ctx.artifacts_extra`（含 `ctx.add_qza` 注册的每个 `.qza/.qzv`，以及 `record_artifact` 记录的附加文件）+ 插件 `execute` 返回的 `outputs`，逐项复制到 `<result_dir>/files/` 并记录相对路径、SHA-256 与 `size_bytes`，同名同路径去重）。因此绑定下游端口时**以 `run-result.json` 实际 `outputs` 与 `qiime_artifacts` 中存在的文件为准**，绝不用未落盘的逻辑名拼路径。
- `bindings` 的值采用符号引用 `"<step_id>:<输出标识>"`。宿主编排器的确定性解析规则为：① 在 `<step_id>` 已完成且审查通过的 `run-result.json` 的 `qiime_artifacts` 与 `outputs` 中按 `name` 精确匹配；② 若未精确命中，仅查下表的**显式逻辑别名映射**（白名单内才允许回退）；③ 仍不命中则报错终止该配方分支（绝不模糊搜索文件名猜文件）。解析得到的真实绝对路径写入下一步 `inputs` 并重新计算 `input_hashes`：
| 配方文件 | 符号引用（原文） | 解析到的真实 `run-result` 名称 | 解析方式与说明 |
|---|---|---|---|
| `recipe.amplicon_feature_exploration.json` | `s1_raw:table_qza` | `asv_table_qza` | 显式逻辑别名：逻辑契约 `table_qza`（DADA2 特征表）在 QIIME 产物中的注册名是 `asv_table_qza`（注意 `outputs` 中另有 `denoising_summary_json` 等文件，逻辑名精确匹配不到 `outputs` 同名项） |
| `recipe.amplicon_feature_exploration.json` | `s1_raw:taxonomy_qza` | `taxonomy_qza` | 按 `qiime_artifacts[].name` / `outputs[].name` 精确匹配（`run_taxonomy=True` 时生成） |
| `recipe.amplicon_feature_exploration.json` | `s1_raw:representative_sequences_qza` | `representative_sequences_qza` | 按 `name` 精确匹配 |
| `recipe.crossmodal_gam_glm.json` | `s1_align:aligned_table` | `aligned_table_csv` | 显式逻辑别名：对齐宽表 CSV（`core.crossmodal_align` 另产 `aligned_table_parquet` 与 `alignment_report_json`） |
| `recipe.crossmodal_gam_glm.json` | `s2_cv:folds_json` | `folds_json` | 按 `outputs[].name` 精确匹配（供 `stat.ml` 消费并核验 `folds_sha256`） |

- **`params` 中的字符串占位符 `"REQUIRED_EXPLICIT_G2"` 是强制人工决策占位符，不是合法参数值**：宿主必须在 `plan` 前向用户确认具体数值（如 `sampling_depth` 正整数）或显式对比对象（`target_contrast` 对象）替换它；若把字面字符串 `"REQUIRED_EXPLICIT_G2"` 原样传给 `seq.amplicon.diversity` 等预设，`preflight` 会按参数 Schema 类型正确拒绝（`SAMPLING_DEPTH_INVALID`，退出码 2）。
- `recipe.amplicon_feature_exploration` 中 `s4_da.depends_on = ["s2_qc"]` 但 `table` 绑定原 DADA2 计数表：这是刻意设计——`feature_qc` 默认只产出 decontam 评分而不自动删除任何特征（`remove_feature_ids` 需 G2 审批才生成过滤表），DA 使用**未抽平且未经未审批删除的原整数计数表**；若用户经 G2 批准删除特征并希望 DA 改用过滤表，必须显式修改绑定并重新 plan/审批。`forbidden_wiring` 明令禁止把 `s3_div` 的 `rarefied_table.qza` 连入 `s4_da`（另有 `.qza` provenance 抽平硬门禁 `RAREFIED_TABLE_FOR_DA` 双重防护）。
- `recipe.public_meta_preflight.json` 的步骤 `action`（`connectors_preflight_then_explicit_online_fetch`、`register_source_snapshot_in_sqlite_cas`、`evaluate_redistribution_and_license_policy`）对应 `connectors preflight`（离线预览脱敏 URL）→ 用户显式同意后 `connectors fetch --online` → `catalog_store.register_snapshot` 入 SQLite+CAS → `policy-check` 评估许可/敏感坐标/披露规则，不走原子预设 `run`。
- 下表与 JSON 块为 4 个配方文件原文内容（均为顶层 JSON 对象）：

#### 配方 `recipe.amplicon_feature_exploration`（`扩增子默认 QIIME 2 原始序列到多样性/差异丰度探索配方`，`preset_status=atomic_implemented_chain`）

```json
{
  "id": "recipe.amplicon_feature_exploration",
  "kind": "recipe",
  "version": "0.1.0",
  "title_zh": "扩增子默认 QIIME 2 原始序列到多样性/差异丰度探索配方",
  "preset_status": "atomic_implemented_chain",
  "default_flow": "qiime2-2026.10",
  "steps": [
    {
      "id": "s1_raw",
      "preset_id": "seq.amplicon.raw_qc_denoise",
      "depends_on": [],
      "params": {
        "primer_preset": "SILVA_515F_806R",
        "times": 1,
        "classifier_mode": "pretrained_sklearn"
      }
    },
    {
      "id": "s2_qc",
      "preset_id": "seq.amplicon.feature_qc",
      "depends_on": [
        "s1_raw"
      ],
      "bindings": {
        "table": "s1_raw:table_qza",
        "taxonomy": "s1_raw:taxonomy_qza"
      },
      "params": {
        "decontam_method": "auto"
      }
    },
    {
      "id": "s3_div",
      "preset_id": "seq.amplicon.diversity",
      "depends_on": [
        "s1_raw"
      ],
      "bindings": {
        "table": "s1_raw:table_qza",
        "representative_sequences": "s1_raw:representative_sequences_qza"
      },
      "params": {
        "sampling_depth": "REQUIRED_EXPLICIT_G2"
      }
    },
    {
      "id": "s4_da",
      "preset_id": "seq.amplicon.diff_abund",
      "depends_on": [
        "s2_qc"
      ],
      "bindings": {
        "table": "s1_raw:table_qza",
        "taxonomy": "s1_raw:taxonomy_qza"
      },
      "params": {
        "p_adjust_method": "BH",
        "target_contrast": "REQUIRED_EXPLICIT_G2"
      }
    }
  ],
  "forbidden_wiring": [
    "禁止把 s3_div 的 rarefied_table.qza 连入 s4_da table 端口"
  ]
}
```

#### 配方 `recipe.crossmodal_gam_glm`（`跨模态实验单元对齐 + CV 设计 + GAM/GLM/ML 联合分析配方`，`preset_status=atomic_implemented_chain`）

```json
{
  "id": "recipe.crossmodal_gam_glm",
  "kind": "recipe",
  "version": "0.1.0",
  "title_zh": "跨模态实验单元对齐 + CV 设计 + GAM/GLM/ML 联合分析配方",
  "preset_status": "atomic_implemented_chain",
  "default_flow": "crossmodal_stats",
  "steps": [
    {
      "id": "s1_align",
      "preset_id": "core.crossmodal_align",
      "depends_on": [],
      "bindings": {}
    },
    {
      "id": "s2_cv",
      "preset_id": "core.cv_design",
      "depends_on": [
        "s1_align"
      ],
      "bindings": {
        "data_table": "s1_align:aligned_table"
      }
    },
    {
      "id": "s3_glm",
      "preset_id": "stat.glm",
      "depends_on": [
        "s1_align"
      ],
      "bindings": {
        "data_table": "s1_align:aligned_table"
      }
    },
    {
      "id": "s4_gam",
      "preset_id": "stat.gam",
      "depends_on": [
        "s1_align"
      ],
      "bindings": {
        "data_table": "s1_align:aligned_table"
      }
    },
    {
      "id": "s5_ml",
      "preset_id": "stat.ml",
      "depends_on": [
        "s1_align",
        "s2_cv"
      ],
      "bindings": {
        "data_table": "s1_align:aligned_table",
        "folds_json": "s2_cv:folds_json"
      }
    }
  ]
}
```

#### 配方 `recipe.eem_uv_parafac`（`UV-Vis 吸收指数与 EEM PARAFAC 组分联合光谱配方`，`preset_status=atomic_implemented_chain`）

```json
{
  "id": "recipe.eem_uv_parafac",
  "kind": "recipe",
  "version": "0.1.0",
  "title_zh": "UV-Vis 吸收指数与 EEM PARAFAC 组分联合光谱配方",
  "preset_status": "atomic_implemented_chain",
  "default_flow": "uv_eem_joint",
  "steps": [
    {
      "id": "s1_uv",
      "preset_id": "spectra.uvvis.qc_index",
      "depends_on": [],
      "bindings": {}
    },
    {
      "id": "s2_eem",
      "preset_id": "spectra.eem.parafac",
      "depends_on": [],
      "bindings": {},
      "params": {
        "mode": "fit"
      }
    }
  ],
  "joint_analysis_note": "在证据包层面并列 UV-Vis SUVA254 与 PARAFAC Fmax/%Fmax 组分相对变化，UV-Vis 组分与 PARAFAC 组分不强行一一对应化学分子。"
}
```

#### 配方 `recipe.public_meta_preflight`（`公共数据渠道发现→元数据快照→本地落区→来源策略治理预检配方`，`preset_status=governance_connectors_chain`）

```json
{
  "id": "recipe.public_meta_preflight",
  "kind": "recipe",
  "version": "0.1.0",
  "title_zh": "公共数据渠道发现→元数据快照→本地落区→来源策略治理预检配方",
  "preset_status": "governance_connectors_chain",
  "default_flow": "public_preflight",
  "connectors": [
    "source.openalex.works",
    "source.crossref.works",
    "source.ena.metadata",
    "source.stac.search"
  ],
  "adapters": [
    "source.local_dropzone",
    "source.manual_manifest_import"
  ],
  "steps": [
    {
      "id": "p1_search",
      "action": "connectors_preflight_then_explicit_online_fetch"
    },
    {
      "id": "p2_snapshot_store",
      "action": "register_source_snapshot_in_sqlite_cas"
    },
    {
      "id": "p3_policy",
      "action": "evaluate_redistribution_and_license_policy"
    }
  ]
}
```

## 5. 连接器、本地适配器、ISA-Tab 与传输安全契约

### 5.1 6 个只读公共远程连接器与 2 个本地适配器总表

| ID | kind | base_url | allowed_hosts 白名单 | api_version | 分页策略 | timeout_s | max_bytes_per_response | credential_env_vars |
|---|---|---|---|---|---|---|---|---|
| `source.stac.search` | `remote_rest` | `https://earth-search.aws.element84.com/v1/search` | `earth-search.aws.element84.com`, `planetarycomputer.microsoft.com`, `stac.dataspace.copernicus.eu`, `cmr.earthdata.nasa.gov` | `STAC API 1.0.0` | `stac_next` | 30 | 33554432 | 无（公开只读；如配置 key 仅从环境变量读取） |
| `source.ena.metadata` | `remote_rest` | `https://www.ebi.ac.uk/ena/portal/api/search` | `www.ebi.ac.uk` | `ENA Portal API (2026)` | `limit_full` | 45 | 33554432 | 无（公开只读；如配置 key 仅从环境变量读取） |
| `source.mgnify.v2_catalog` | `remote_rest` | `https://www.ebi.ac.uk/metagenomics/api/v2` | `www.ebi.ac.uk` | `MGnify API v2 (v1 deprecated 2026-06)` | `page_count_items` | 45 | 33554432 | 无（公开只读；如配置 key 仅从环境变量读取） |
| `source.ncbi_sra.metadata` | `remote_rest` | `https://eutils.ncbi.nlm.nih.gov/entrez/eutils` | `eutils.ncbi.nlm.nih.gov` | `NCBI E-utilities (esearch/esummary)` | `entrez_history` | 30 | 33554432 | `NCBI_API_KEY` |
| `source.openalex.works` | `remote_rest` | `https://api.openalex.org/works` | `api.openalex.org` | `OpenAlex REST v2 (api.openalex.org)` | `cursor` | 30 | 33554432 | `OPENALEX_API_KEY` |
| `source.crossref.works` | `remote_rest` | `https://api.crossref.org/works` | `api.crossref.org` | `Crossref REST API v1` | `cursor` | 30 | 33554432 | 无（公开只读；如配置 key 仅从环境变量读取） |
| `source.local_dropzone` | `local_adapter` | `` | —（纯本地） | `local/v1` | `none` | — | — | 无（公开只读；如配置 key 仅从环境变量读取） |
| `source.manual_manifest_import` | `local_adapter` | `` | —（纯本地） | `local/v1` | `none` | — | — | 无（公开只读；如配置 key 仅从环境变量读取） |

许可与再分发政策（逐连接器配置原文）：

| ID | redistribution_policy | citation / 备注摘要 |
|---|---|---|
| `source.stac.search` | STAC metadata open; underlying raster assets follow collection-specific license (Landsat public domain, Sentinel COPERNICUS, commercial collections restricted) | STAC Specification 1.0.0 https://stacspec.org/ ; cite specific collection DOI |
| `source.ena.metadata` | EMBL-EBI ENA open metadata (check specific project embargo/consortium terms) | ENA https://www.ebi.ac.uk/ena/browser/ ; DOI 10.1093/nar/gkae1087 (cite current NAR database issue) |
| `source.mgnify.v2_catalog` | EMBL-EBI MGnify public metadata; cite study accessions and MGnify DOI | MGnify https://www.ebi.ac.uk/metagenomics/ ; https://doi.org/10.1093/nar/gkad1003 (verify current NAR entry) |
| `source.ncbi_sra.metadata` | NCBI public metadata (SRA data usage policies and third-party submitter restrictions apply to sequences) | NCBI SRA https://www.ncbi.nlm.nih.gov/sra ; E-utilities NBK25497 https://www.ncbi.nlm.nih.gov/books/NBK25497/ |
| `source.openalex.works` | OpenAlex CC0 metadata (abstracts reconstructed from inverted index may carry publisher terms; check upstream) | OpenAlex https://docs.openalex.org/ ; https://doi.org/10.7717/peerj.10876 (OpenAlex? cite Priem et al 2022 Quantitative Science Studies DOI  |
| `source.crossref.works` | Crossref metadata largely open (some abstracts copyrighted by publishers — do not bulk republish abstracts) | Crossref REST API https://api.crossref.org/ ; https://doi.org/10.13003/5jchv8 (Crossref documentation site https://www.crossref.org/services |
| `source.local_dropzone` | local user data; classification defaults to internal; .env files skipped and never hashed/copied |  |
| `source.manual_manifest_import` | user-declared; hand-typed source_url/DOI marked user_reported_manual_download with api_verified=false |  |

### 5.2 `RemoteConnector.normalize_query` 参数白名单与错误码

`normalize_query` 第一步检查未知字段：不在该连接器 `allowed_query_fields` 内的任何查询键抛 `UNKNOWN_QUERY_FIELD`（拒绝静默透传任意参数）。随后按连接器校验，主要规则与错误码如下（完整源码见 `connectors_impl.py`）：
| 连接器 | 核心查询参数与限制 | 参数预检错误码（抛 `ConnectorError`，`fetch_snapshot` 亦包为该类型） |
|---|---|---|
| `source.stac.search` | `endpoint`（预设名 `element84_earth_search` 或显式 https URL，或预设字典内键名）、`collections`（字符串 list）、`datetime`（完整 RFC3339 或 `start/end` 区间，裸 `YYYY-MM-DD` 区间拒绝）、`bbox`（4 或 6 个数值且 lon/lat 范围合法）、`limit`（1..1000）、`query`/`filter` 等配置白名单字段（以配置文件 `allowed_query_fields` 为准） | `STAC_UNKNOWN_ENDPOINT`、`STAC_HOST_NOT_ALLOWED`、`STAC_STATIC_CATALOG_NO_SEARCH`（GEE `storage.googleapis.com` 静态目录无 POST /search）、`STAC_INVALID_COLLECTIONS`、`STAC_INVALID_DATETIME`、`STAC_BARE_DATE_INTERVAL_REJECTED`、`STAC_INVALID_BBOX`、`STAC_INVALID_LIMIT` |
| `source.ena.metadata` | `result`（默认 `read_run`；白名单 `analysis/assembly/coding/noncoding/sequence/read_experiment/read_run/...` 以源码 `valid_results` 元组为准；旧值 `run` 被 ENA 在线 400 拒绝，本实现拦截 `ENA_INVALID_RESULT_KIND`）、`query`（非空必需）、`fields`（list 或逗号串）、`limit`（整数 ≥0，ENA 中 `0` 表示不限，故调用方须同时给 `max_items` 预算）、分页参数 `offset` 等按 `allowed_query_fields` | `ENA_INVALID_RESULT_KIND`、`ENA_QUERY_REQUIRED`、`ENA_INVALID_FIELDS`、`ENA_INVALID_LIMIT` |
| `source.mgnify.v2_catalog` | `resource`（受支持 v2 资源白名单，如 `studies`、`samples`、`runs` 等按源码检查集合）、`page_size`（1..100，默认配置值）、`params`（对象，附加键名须匹配安全标识正则，否则 `MGNIFY_INVALID_PARAM_KEY`） | `MGNIFY_UNKNOWN_RESOURCE`、`MGNIFY_INVALID_PAGE_SIZE`、`MGNIFY_INVALID_PARAMS`、`MGNIFY_INVALID_PARAM_KEY` |
| `source.ncbi_sra.metadata` | `term`（非空必需）、`db`（仅 `sra`、`bioproject`、`biosample` 三者之一）、`page_size`（1..500）、`max_ids`（≥1）、`email`（可选但不得为占位邮箱；未显式提供则不编造）、`api_key` 仅从环境变量读取 | `NCBI_TERM_REQUIRED`、`NCBI_UNKNOWN_DB`、`NCBI_INVALID_PAGE_SIZE`、`NCBI_INVALID_MAX_IDS`、`NCBI_EMAIL_INVALID_OR_PLACEHOLDER` |
| `source.openalex.works` | 必须提供 `search` 或 `filter`（防无界全库拉取）、`per_page`（1..200，OpenAlex cursor 上限 200）、`cursor`（默认 `*`）、`select` 等白名单字段 | `OPENALEX_FILTER_OR_SEARCH_REQUIRED`、`OPENALEX_INVALID_PER_PAGE`、`OPENALEX_INVALID_PARAM` |
| `source.crossref.works` | 必须提供 `query`、`query.bibliographic` 或 `filter` 至少一项（防无界拉取）、`rows`（1..100）、`cursor`（默认 `*`）、`select` 等白名单字段 | `CROSSREF_QUERY_OR_FILTER_REQUIRED`、`CROSSREF_INVALID_ROWS` |

### 5.3 分页算法与 `PARTIAL_TRUNCATED` 显式标记矩阵

`pagination.py` 提供 6 个分页器（5 个分页策略函数 + Entrez 断言辅助函数）。统一返回 envelope 字段：`items`、`pages_fetched`、`complete`（bool）、`partial_truncated`（bool）、`partial_truncated_marker`（`"PARTIAL_TRUNCATED"` 或 `null`）、`stop_reason`、`duplicate_primary_keys`（按 `key_fn` canonical JSON 计重）、`errors`（列表）、`upstream_health`（完整且未截断为 `ok`，中途出错降级为 `degraded`）、`rate_limit_observed`、`cursor_or_page_debug`，部分策略附 `total_reported`/`next_offset`/`reported_total` 等。

| 分页函数 | 服务对象 | 核心算法、循环保护、去重与中途错误处理 | `stop_reason` 取值集合 |
|---|---|---|---|
| `paginate_cursor` | OpenAlex、Crossref（`cursor`） | `first_cursor="*"`，循环调用 `request_page(cursor, page_idx)`；检测游标重复 `CURSOR_LOOP_DETECTED`、下一游标与当前相同但本页非空 `CURSOR_REPEATED_WITH_ITEMS`（若游标相同且本页为空视为最终页 `SAME_CURSOR_EMPTY_FINAL_PAGE`）；第 0 页异常直接抛出，中途页异常捕获并保留已取 `items` 返回 `MID_PAGINATION_ERROR:<code>` + `partial_truncated=True` + `upstream_health="degraded"` | `NO_NEXT_CURSOR`、`MAX_ITEMS_BUDGET_REACHED`、`MAX_PAGES_BUDGET_REACHED`、`CURSOR_LOOP_DETECTED`、`CURSOR_REPEATED_WITH_ITEMS`、`SAME_CURSOR_EMPTY_FINAL_PAGE`、`EMPTY_FIRST_PAGE`、`MID_PAGINATION_ERROR:*` |
| `paginate_stac_next` | STAC `/search`（E84/PC/Copernicus/CMR） | 严格按 `links` 中 `rel == "next"` 的第一项取 `href`、`method`（默认 GET）、`merge`（默认 false）、`headers`（合并入请求头）与 `body`：`GET` 时 body 为 None；`merge=True` 且新旧 body 均为 dict 时合并 `body.update(link.body)`；否则**逐字采用 `link["body"]`**（E84 游标键名是 `next`，**绝不重命名为 `cursor`**！）；每页请求前对 `(method, url, canonical_dumps(body))` 签名做去重循环检测 `STAC_NEXT_LOOP_DETECTED`；`next` 链接请求同样经过 SSRF 防护（失败抛 `SSRF_BLOCKED_NEXT_LINK`）；缺 `href` 返回 `STAC_NEXT_LINK_MISSING_HREF`；页面 schema 校验失败（无 `features` list）报 `UPSTREAM_SCHEMA_MISMATCH` | `NO_NEXT_LINK`、`MAX_ITEMS_BUDGET_REACHED`、`MAX_PAGES_BUDGET_REACHED`、`STAC_NEXT_LOOP_DETECTED`、`STAC_NEXT_LINK_MISSING_HREF`、`MID_PAGINATION_ERROR:*` |
| `paginate_page_count_items` | MGnify v2（`{count, items}` 结构） | `count` 为权威总数，`page_num` 从 `start_page`（默认 1）递增；`count == 0` 且本页空返回 `ZERO_COUNT`；`len(items) >= total_count` 返回 `COUNT_REACHED`（`complete=True`）；尚未达 `count` 却返回空页返回 `EMPTY_PAGE_BEFORE_COUNT` 并标 `stale_count_suspected=True`（防上游 count 虚高导致死循环）；短页但 `count` 更大时继续按页码取直到 count 或预算 | `ZERO_COUNT`、`COUNT_REACHED`、`EMPTY_PAGE_BEFORE_COUNT`、`MAX_ITEMS_BUDGET_REACHED`、`MAX_PAGES_BUDGET_REACHED`、`MID_PAGINATION_ERROR:*` |
| `paginate_offset_cap` | offset 深分页源保护（GBIF 硬上限模式保护器） | 强制 `max_offset_cap <= 100000`（GBIF 服务端边界约 100000/100001），构造时超过即抛 `PaginationConfigError`；每页检查 `offset >= max_offset_cap` 或 `offset + page_size > max_offset_cap` 则触发截断；推荐动作固定输出 `recommended_action="async_download_with_doi"`（引导用户走异步下载 API 获取带 DOI 的可引用快照而非翻页爬取） | `END_OF_RECORDS`、`EMPTY_PAGE`、`MAX_ITEMS_BUDGET_REACHED`、`OFFSET_CAP_REACHED_USE_DOWNLOAD_API`、`MAX_PAGES_BUDGET_REACHED`、`MID_PAGINATION_ERROR:*` |
| `paginate_entrez_history` | NCBI E-utilities（ESearch `usehistory=y` → ESummary `WebEnv` + `query_key`） | `setup_history()` 必须给出 `count` 及非空 `WebEnv` 与 `query_key`（兼容 `querykey` 拼写），否则抛 `PaginationConfigError("ENTREZ_HISTORY_MISSING_WEBENV_OR_QUERYKEY")`；按 `retstart` 步长 `page_size`（默认 200）在 `max_pages`（默认 25）与 `max_ids` 预算内取 ESummary 页；每页 `WebEnv`/`query_key` 须一致（`assert_single_webenv_and_querykey` 供离线测试对全部录制调用 URL 与 body 参数核验，发现漂移返回 False）；`count == 0` 返回 `complete=True, reason=ZERO_COUNT`；未达目标提前空页标 `EMPTY_HISTORY_PAGE_BEFORE_COUNT` | `ZERO_COUNT`、`HISTORY_TARGET_REACHED`、`MAX_IDS_CAP_REACHED`、`MAX_PAGES_BUDGET_REACHED`、`EMPTY_HISTORY_PAGE_BEFORE_COUNT`、`MID_PAGINATION_ERROR:*` |
| ENA Portal 单请求/offset 策略（`connectors_impl.py` 内分支） | `source.ena.metadata` | ENA Portal `/search` 返回 JSON 数组（`expected_top` 列表对象逐项校验，非 list of dict 抛 `UPSTREAM_SCHEMA_MISMATCH`）；按 `limit`/`offset` 或单次响应条数与 `max_items` 比较判定截断并写入 `partial_truncated`/`partial_truncated_marker` | 由 `fetch_snapshot` 内 ENA 分支封装同一组 snapshot envelope 字段 |

**中途出错保护语义**：除第 0 页失败立即抛出异常外，任何后续页抛错（网络超时、429 预算耗尽、JSON 解析失败、schema 不符）都不会丢弃已抓到的页——已收集 `items` 原样保留并返回 `complete=False, partial_truncated=True, partial_truncated_marker="PARTIAL_TRUNCATED", upstream_health="degraded", stop_reason="MID_PAGINATION_ERROR:<原错误码>"`，`errors` 中附截断到 400 字符的错误说明及 `error.code`。`connectors fetch` 返回的快照 JSON（`source-snapshot/v1`）同样写入 `pagination.complete/stop_reason`、`partial_truncated` 与 `upstream_health`。

### 5.4 传输层：HTTPS/TLS、SSRF、重定向、大小上限与 gzip 安全

`http_transport.py` 的 `UrllibTransport` 使用标准库 `urllib.request` 与 `ssl.create_default_context()`（系统 CA 证书验证开启，**绝不设置 `verify=False` 或 `ssl.CERT_NONE`**）。`assert_url_allowed` 每一跳都检查：
1. URL 必须含非空 host（`URL_MISSING_HOST`）；禁止 URL userinfo（`u.username`/`u.password` 存在抛 `SSRF_USERINFO_CREDENTIALS`，防 `https://user:pass@host` 凭证泄漏）。scheme 为 `http` 时仅当 host 在显式 `allow_http_hosts` 中才放行，否则抛 `INSECURE_HTTP_FORBIDDEN`（所有远程连接器 `allow_http_hosts` 均为空，强制 HTTPS）；非 `http/https` scheme 抛 `SSRF_SCHEME_FORBIDDEN`。
2. 主机名黑名单：`localhost`, `localhost.localdomain`, `metadata.google.internal`, `metadata`, `instance-data`，以及任何以 `.localhost`、`.internal`、`.local` 结尾的域名抛 `SSRF_INTERNAL_HOSTNAME`（去尾点后比较小写）。
3. 连接器 `allowed_hosts` 白名单：不在列表内抛 `HOST_NOT_IN_ALLOWLIST`；STAC 分页 `next.href` 换主机时也须通过 SSRF 检查（连接器对非白名单主机的分页链接拦截并抛 `SSRF_BLOCKED_NEXT_LINK`）。
4. DNS 解析出的**每一个** IP（IP 字面量直接检查，支持注入自定义 `resolver` 供测试与内网解析控制）都经 `_check_ip_forbidden`：
| 类别 | 规则与错误码 |
|---|---|
| IPv4 禁用网段 | `0.0.0.0/8`, `10.0.0.0/8`, `100.64.0.0/10`（CGNAT 共享地址段）, `127.0.0.0/8`, `169.254.0.0/16`, `172.16.0.0/12`, `192.168.0.0/16`, `192.88.99.0/24`（6to4 中继任播）, `198.18.0.0/15`（基准测试段）, `224.0.0.0/4`, `240.0.0.0/4` |
| IPv6 禁用网段 | `::/128`, `::1/128`, `::ffff:0:0/96`（IPv4-mapped IPv6 先解映射再递归按 IPv4 检查，防 `::ffff:127.0.0.1` 绕过！）, `fc00::/7`（ULA）, `fe80::/10`（链路本地）, `ff00::/8`（组播） |
| 专门错误码 | `169.254.169.254` 云元数据地址 → `SSRF_METADATA_IP`；其余私网/非公共 IPv4 → `SSRF_PRIVATE_OR_NONPUBLIC_IP`；IPv6 非公共 → `SSRF_NONPUBLIC_IPV6`；`ip.is_loopback/is_link_local/is_private/is_unspecified/is_multicast` 兜底 → `SSRF_NONPUBLIC_IP`；无法解析的 IP → `SSRF_UNPARSEABLE_IP`；DNS 无地址 → `SSRF_DNS_NO_ADDRESSES` |

5. 重定向手工跟随（`_NoRedirect` 禁止 `urllib` 自动跳转）：最多 5 次跳转（循环 `hop in range(6)`，第 6 次仍 301/302/303/307/308 抛 `TOO_MANY_REDIRECTS`）。**每一跳 Location 解析后的新 URL 都重新执行完整 `assert_url_allowed`**（防 302 跳转到内网 `169.254.169.254` 或内网主机名）；跨主机跳转时自动从请求头剥离 `authorization, cookie, x-api-key, api-key` 防凭证跨域泄漏；301/302/303 对非 GET/HEAD 请求改为 GET 并清空 body（307/308 保留原 method 与 body）。`fetch_with_retry` 若收到未被 transport 跟随的 3xx 抛 `UNEXPECTED_REDIRECT_NOT_FOLLOWED`。
6. 体积与压缩保护：读取响应最多 `max_bytes + 1` 字节（默认 32 MiB，连接器 `max_bytes_per_response` 配置覆盖），超限抛 `RESPONSE_SIZE_CAP_EXCEEDED`；`Content-Encoding` 含 gzip 时解压并再次限制 `max_bytes`，解压后超限抛 `DECOMPRESSED_SIZE_CAP_EXCEEDED`，gzip 损坏抛 `GZIP_DECOMPRESS_FAILED`（防 gzip 炸弹）。
### 5.5 限流响应头解析、重试矩阵与 403 分类不重试

`parse_rate_limit_headers` 输出：`x-ratelimit-*` 族（OpenAlex/NCBI，数值自动转 int/float，含 `x-ratelimit-limit-usd` 或 `x-ratelimit-remaining-usd` 时标 `budget_dual_track=True` 表示美元预算双轨限流）；`x-rate-limit-*` 连字符族（Crossref，若同时有 `limit` 与 `interval` 则生成 `crossref_limit_per_interval: {limit, interval}`）；`retry-after` 原值；`x-throttling-control`（PubChem 风格百分比与 `Green/Yellow/Red` 状态标签提取为 `pubchem_throttling`）。

`RetryPolicy` 默认参数：`max_attempts=4, base_delay=0.5, max_delay=30.0, deadline_s=60.0, max_total_sleep_s=120.0`。`fetch_with_retry` 支持注入 `sleep_fn`、`clock`（单调时钟）、`wall_clock`（墙钟）与 `seed`（确定性 jitter）以便离线 FakeTransport 精确测试退避序列而无需真实等待：
| 响应/异常 | 策略 | 精确行为与错误码 |
|---|---|---|
| 2xx | 成功 | 返回 `HttpResponse`（注意：HTTP 200 之后还要过 `parse_json_strict` 与 schema 检查！） |
| `TimeoutError` / `OSError` / `urllib.error.URLError`（不含 `SsrfError`） | 有界重试 | `SsrfError` 单独捕获**直接抛出绝不重试**；其余网络异常在 `attempt < max_attempts` 且 `elapsed < deadline_s` 时退避 `min(max_delay, base_delay*2^(attempt-1)) * (1 + 0.1*random)` 后重试；耗尽抛 `NETWORK_ERROR_EXHAUSTED` |
| `429` 与 `408/500/502/503/504` | 有界重试（尊重 Retry-After） | 优先 `Retry-After`（秒数 float 或 HTTP 日期 `email.utils.parsedate_to_datetime` 减墙钟时间，非负）；无则 `x-ratelimit-reset`（若数值 `>1e8` 视为 epoch 秒减墙钟，否则视为相对秒）；再无则指数退避（无 Retry-After/reset 时才加 10% jitter，显式 `Retry-After` 不擅自缩短）。等待前检查：`attempt >= max_attempts` 或 `elapsed + delay > deadline_s` 或 `slept_total + delay > max_total_sleep_s` → 抛 `HTTP_429_EXHAUSTED` 或 `HTTP_<status>_RETRY_EXHAUSTED`（错误详情含观测到的限流头与 URL 脱敏） |
| `403` | **绝不重试**（立即抛 `HttpFetchError`） | 调用 `classify_403(resp)` 分类为 `UPSTREAM_LICENSE_NOT_ACCEPTED` / `UPSTREAM_QUOTA_EXHAUSTED` / `AUTH_REQUIRED` 之一作为异常 `.code`，`status=403`，`details` 含 `classification` 与 `rate_limit`；离线测试断言 `transport.calls` 次数恰为 1 |
| `400, 404, 405, 409, 410, 413, 422` 等 4xx（除 403/429/408） | **绝不重试** | 抛 `HTTP_<status>_NO_RETRY`；`401` 专门抛 `AUTH_REQUIRED_401` |
| 其他未预期状态码（如 `418` 或 `501`） | **绝不重试** | 抛 `HTTP_<status>_UNEXPECTED` |
| 到达重试层的 3xx | **绝不重试** | 抛 `UNEXPECTED_REDIRECT_NOT_FOLLOWED` |

`classify_403` 按源码顺序依次匹配（body 仅解码前 2048 字节并转小写）：① 含 `license`、`terms of use`、`accept terms`、`consent required` → `UPSTREAM_LICENSE_NOT_ACCEPTED`（许可条款未接受，重试无意义）；② 含 `quota`、`credit`、`budget`、`rate limit`、`ratelimit`、`throttl`、`too many` → `UPSTREAM_QUOTA_EXHAUSTED`；③ 含 `api key`、`apikey`、`invalid key`、`authentication`、`unauthorized`、`token expired` → `AUTH_REQUIRED`；④ 响应头 `x-ratelimit-remaining-usd`（优先）或 `x-ratelimit-remaining` 存在且可解析为 float 且 `<= 0` → `UPSTREAM_QUOTA_EXHAUSTED`（覆盖 OpenAlex 美元预算耗尽但 body 只写鉴权提示的场景）；⑤ 默认 `AUTH_REQUIRED`。所有三类 403 都**不重试**。

### 5.6 HTTP 200 异常体严格分类（真实实测教训驱动）

调研期在 Metabolomics Workbench 与部分公共端点真实观测到 HTTP 200 返回 HTML 报错页、空数组、未闭合 `b'[\n'` 和空 body。因此 `parse_json_strict(resp, expected_top=None)` 强制执行以下顺序检查（`UpstreamPayloadError`，含 `details`）：
| 错误码 | 触发条件 | `details` 附加字段 |
|---|---|---|
| `UPSTREAM_EMPTY_BODY` | `body` 为 None、长度为 0 或 `strip()` 后为空 | `http_status`；HTTP 200 时 `details.alias="HTTP200_EMPTY_BODY"` |
| `UPSTREAM_HTML_BODY` | body 前 64 字节小写后以 `<!doctype html`、`<html`、`<head`、`<body` 开头；或 `content-type` 含 `text/html` 且首字符 `<`；或去空白后以 `<` 开头但不以 `<?xml` 开头 | HTTP 200 时 `details.alias="HTTP200_HTML_ERROR_BODY"`，附 `content_type` |
| `UPSTREAM_INVALID_UTF8` | 去除 UTF-8 BOM（`\xef\xbb\xbf`）后 `decode('utf-8')` 失败 | 异常原因 |
| `UPSTREAM_INVALID_JSON` | `json.loads(..., parse_constant=_reject_nonfinite_constant)` 拒绝非法 JSON 或 `NaN/Infinity` 常量 | `truncated_suspected`（启发规则：去尾空白后以 `[`、`{`、`,`、`:` 结尾，或异常信息含 `Unterminated`，或长度 ≤4 → True）、`body_len`、`exc_type` |
| `UPSTREAM_TOP_TYPE_MISMATCH` | `expected_top == "dict"` 但解析结果非 dict（如 `[]` 空数组！），或 `expected_top == "list"` 但结果非 list | 期望与实际类型名 |
| 连接器级 `UPSTREAM_SCHEMA_MISMATCH` | 顶层 JSON 类型对但结构不符：STAC 非 dict 或无 list `features`；OpenAlex 无 list `results` 或无 `meta.next_cursor`；Crossref 无 `message.items` list；MGnify v2 非 `{count:int, items:list}`；ENA 非 list of dict；NCBI 缺 `esearchresult`/`error`/`count` 非整数或 `esummary.result.uids` 缺失 | 由 `fetch_snapshot` 的 `validate_*` 回调抛出并归一为 `ConnectorError`（错误码保留） |

注：`b'[]'` 在语法上是合法 JSON 数组——若调用方 `expected_top='dict'` 会被 `UPSTREAM_TOP_TYPE_MISMATCH` 拦截；即便对 list 接口语法合法，空列表也只代表 0 条结果，不得自动当作目标研究/项目存在（如 Metabolomics Workbench `ST` study 键与 `PR` project 键混用返回 `[]` 的实测陷阱）。`diagnose_metabolomics_workbench_response` 专门提供离线分类器：返回 `valid_mw_payload`、`anomaly_code`（`MW_EMPTY_ARRAY_FOR_KNOWN_STUDY_SUSPECT`、`MW_UNEXPECTED_JSON_SHAPE`、`UPSTREAM_EMPTY_BODY`、`MW_UNCLOSED_SHORT_JSON_200`（`UPSTREAM_INVALID_JSON` 且 body strip 后长度 <8）、`UPSTREAM_HTML_BODY` 并正则提取 `input_item...` HTML 提示片段 `html_error_hint`）。**本轮未把 Metabolomics Workbench 纳入 6 个在线连接器**（键空间歧义与 200 伪成功需先做离线模式库沉淀，列入公共挖掘调研建议而非上线未充分认证接口）。

### 5.7 脱敏与凭证处理、快照封装与 CLI 网络开关

- `redact_url(url)`：query 参数键小写后命中 `SENSITIVE_QUERY_KEYS`（`api_key, apikey, key, token, access_token, auth_token, refresh_token, sig, signature, sas, password, passwd, secret, client_secret` 及 Azure SAS `sv, sp, se, sr, st, spr, srt, ss, sip, skoid, sktid, skt, ske, sks, skv, ses`、AWS `awsaccesskeyid, credential, x-amz-signature, x-amz-credential, x-amz-security-token`）或包含子串 `signature/password/secret/api_key/apikey/token` 时，值替换为字面量 `REDACTED`；同时**丢弃 userinfo**（netloc 仅保留 hostname 与 port）与 **fragment**（`#` 后内容整体置空）。
- `redact_headers(headers)`：`authorization, proxy-authorization, cookie, set-cookie, x-api-key, api-key`（大小写不敏感）值全部替换为 `REDACTED`。`fetch_with_retry` 与 `ConnectorError.details` 中 URL 一律经 `redact_url`；`redacted_url` 预览同理。
- 凭证只从连接器配置 `credential_env_vars` 声明的环境变量读取；`source-snapshot-v1.request.credentials_sent` 仅记录已发送的 `api_key` 参数键名（不记值）。
- **网络默认关闭**：`preset_cli.py connectors fetch` 对远程连接器若未显式加 `--online` flag，返回退出码 **2** 且 stdout JSON `error.code == "ONLINE_FLAG_REQUIRED_FOR_NETWORK_FETCH"`，绝不发起网络请求；`connectors preflight` 永远离线，输出规范化请求预览与 `redacted_url`、`executed: false`。在线抓取成功后 `write_source_snapshot_bundle` 将 `snapshot.json`（过 `source-snapshot-v1` Schema）与 `items.json` 落盘，供 `catalog_store.register_snapshot` 写入 CAS 与 SQLite。
## 6. 数据治理底座、单位/删失/公式工具与血缘契约

### 6.1 重要边界声明：治理底座代码已实现，`gov.*` 原子预设仍为 `planned`

治理与公共挖掘相关的**软件底座**（SQLite 目录/CAS/墓碑、政策引擎、ISA-Tab 图解析、PROV 血缘、6 个远程连接器与 2 个本地适配器）已经在技能 `src` 真实实现并测试通过；但 `presets/catalog.json` 中名为 `gov.metadata_isa_mixs`、`gov.datalake_lakehouse_plan`、`public.literature_corpus_mining`、`public.multiomics_crosswalk` 的 **4 个原子预设**当前 `status = planned`（`run` 返回 `PRESET_NOT_IMPLEMENTED`）。本 SPEC 严格区分“底座 API 已可用”与“对应原子预设已可 `run`”，绝不混淆状态。

### 6.2 `catalog_store.py`：SQLite WAL + 内容寻址 CAS + 不可变冲突拒绝 + 墓碑与血缘影响闭包

- 存储位置：调用方传入 `store_dir`（仓库外本地目录）；数据库文件 `<store_dir>/catalog.sqlite3`（`PRAGMA journal_mode=WAL`、连接超时 30s，`_connect` 自动建目录与表）；CAS 文件位于 `<store_dir>/cas/<sha256前2位>/<完整sha256>`。
- CAS 原子写入 `put_cas_bytes(store_dir, data) -> sha256_hex`：以内容 SHA-256 为地址，若目标文件不存在则写同目录临时文件 `.tmp-<hash>-<pid>`，`flush()` + `os.fsync()` 后 `os.replace()` 原子重命名；已存在相同哈希文件直接复用不重写（内容寻址幂等）。
- SQLite 表结构（DDL 来自 `_SCHEMA_SQL`）：
| 表名 | 列（主键加粗） | 约束与语义 |
|---|---|---|
| `datasets` | **`dataset_id`** (PK), `manifest_sha256`, `path`, `created_at` | 同一 `dataset_id` 若已存在且 `manifest_sha256` 不同，抛 `CatalogStoreError(code=IMMUTABLE_DATASET_CONFLICT)` 拒绝原地篡改（`manifest_sha256 = canonical_sha256(manifest)`） |
| `snapshots` | **`snapshot_id`** (PK), `source_id`, `connector_id`, `items_sha256`, `item_count`, `created_at`, `tombstoned`(默认 0), `cas_path` | `register_snapshot` 先重算 `items` 的 `canonical_sha256` 与传入 `snapshot.items_sha256` 比对，不符抛 `SNAPSHOT_ITEMS_HASH_MISMATCH`；已存在同 `snapshot_id` 不同 `items_sha256` 抛 `IMMUTABLE_SNAPSHOT_CONFLICT`；`INSERT OR REPLACE` 时保留旧 `tombstoned` 状态（`COALESCE(..., 0)`），墓碑不会因重写元数据而意外复活；`cas_path` 指向 CAS 字节 |
| `runs` | **`run_id`** (PK), `plan_id`, `plan_sha256`, `preset_id`, `status`, `created_at`, `evidence_dir`, `evolution_version` | `register_run` 若已存在 `run_id` 且新旧 `plan_sha256` 均非空且不同，抛 `IMMUTABLE_RUN_CONFLICT`；允许同 `plan_sha256` 下更新 `status/evidence_dir` |
| `run_inputs` | **`run_id`** (PK 联合), **`input_ref`** (PK 联合), `ref_type` | 记录一次 run 消费的上游实体引用（数据集 ID、快照 ID 或上游 `run_id`）及类型；`INSERT OR IGNORE` 去重，构成有向血缘图边 `input_ref -> run_id` |
| `tombstones` | **`target_id`** (PK), `reason_zh`, `created_at` | 记录撤回/废弃原因；`add_tombstone` 写入 `tombstones` 并将对应 `snapshot_id` 的 `tombstoned=1`，**不物理删除 CAS 字节**（保留历史审计与重放证据，同时由政策层阻止继续使用） |

- 影响面查询算法（真实实现，非外部图数据库）：`query_impacted_runs(store_dir, seed_ids)` 从种子节点集合（如某快照 ID 或某 run_id 集合）做**迭代式 BFS 不动点闭包**：每轮用参数化 `IN (...)` 查询 `SELECT run_id FROM run_inputs WHERE input_ref IN (...)`，把新发现的 `run_id` 加入 `impacted_runs` 与已访问节点集 `seen_nodes`，未访问过的 `run_id` 作为下一轮 frontier，直到 frontier 为空。`query_runs_for_evolution_version(store_dir, version_id)` 先找 `runs.evolution_version == version_id` 的直接运行集合 `direct`，再并入以 `direct` 中 run_id 为种子的 `query_impacted_runs` 传递下游闭包，返回排序后的 `run_id` 列表（供演化回滚影响报告调用）。`add_tombstone` 返回 `{"tombstone_target", "reason_zh", "impacted_run_ids"}`。
- **范围边界（诚实声明）**：该底座是**单节点本地 SQLite + POSIX 文件系统 CAS**，提供本地并发连接级 WAL 与文件级原子替换；未实现分布式 Apache Iceberg REST catalog、对象存储 S3 条件写一致性协议、跨节点事务或自动 Parquet 小文件 compaction。数据湖/湖仓架构规划与离线审计属于 `gov.datalake_lakehouse_plan`（`planned`）目标范围，SPEC 第 13 节给出设计要点（见调研报告第 2.6 节湖仓卡点分析）。

### 6.3 `policy.py` 数据政策、许可与敏感信息泄露防线

`evaluate_policy(action, context) -> dict` 返回结构固定为 `{"decision": "ALLOW"|"ALLOW_WITH_CONDITIONS"|"DENY", "code"?: <DENY 错误码>, "conditions": [...去重排序], "reasons_zh": [...], "rule_ids": [...]}`（`DENY` 时含顶层 `code` 且 `rule_ids` 为 `["POLICY_" + code]`）。规则按源码执行顺序求值（一旦 `DENY` 立即短路返回）：
| action | 条件 | 决策、条件列表与错误码 |
|---|---|---|
| 任意动作 | `ctx.tombstoned` 为真 | DENY `SOURCE_WITHDRAWN_TOMBSTONE`：数据源/快照已撤回，禁止继续用旧缓存结果，需重新获取核验上游 |
| 任意动作 | `ctx.untrusted_pickle_request` 且非 `ctx.signature_verified` | DENY `UNSIGNED_PICKLE_MODEL_BLOCKED`：未验签 sklearn pickle 存在反序列化代码执行风险，拒绝加载 |
| `redistribute_source_snapshot`, `export_source_raw`, `external_llm_disclosure`, `external_upload` | `redistribution_policy == "prohibited"`，或许可含 `ODbL` 且 `odbl_derivative_share_open is False` | DENY `LICENSE_PROHIBITS_REDISTRIBUTION` |
| 同上 4 个动作 | `classification` 为 `confidential` 或 `unpublished` 且动作为 `external_llm_disclosure`/`external_upload`：未获 `human_g3_external_disclosure_approved` → DENY `UNPUBLISHED_CONFIDENTIAL_EXTERNAL_DISCLOSURE_DENIED`；已获 G3 → `ALLOW_WITH_CONDITIONS` | 批准后附加条件：`only_deidentified_aggregate_summary_to_external_llm`、`no_raw_rows_no_identifiers`、`record_external_service_terms`（`rule_id` `POL_CONF_G3_DISCLOSURE`）；注：这是政策决策条件约束，实际调用外部 LLM 的去标识仍需宿主落实 |
| 同上 4 个动作 | `redistribution_policy == "restricted"` 且无 `human_g3_redistribution_approved` | DENY `RESTRICTED_REDISTRIBUTION_NEEDS_HUMAN_G3`（有 G3 批准时继续后续许可检查） |
| 同上 4 个动作 | `redistribution_policy` 为 `noncommercial_only` 或许可串含 `NonCommercial` / `-NC-` | 转为/保持 `ALLOW_WITH_CONDITIONS`（若此前已是 `DENY` 不会覆盖 DENY），追加条件 `noncommercial_use_only`、`must_attribute_original_source` |
| 同上 4 个动作 | `redistribution_policy == "share_alike"` 或许可串含 `ShareAlike` / `-SA` | 追加 `ALLOW_WITH_CONDITIONS` 条件 `share_alike_derivative_under_compatible_license` |
| `export_source_raw`, `external_llm_disclosure`, `export_coordinates`（在前 4 动作分支内触发 `export_source_raw`/`external_llm_disclosure`；`export_coordinates` 单独分支另管） | `classification == "sensitive_coordinates"` 且 `action` 在上述集合中（注：源码 L49 位于外层 `if action in (前 4 动作)` 内层，但条件又列了 `export_coordinates`——因此 `action == "export_coordinates"` 时该行**不会**触发！实际坐标导出限制由下一条 L52–66 分支承担；本文如实记录该源码逻辑范围） | DENY `SENSITIVE_COORDINATES_RAW_EXPORT_DENIED`（仅在前 4 动作且分类为 `sensitive_coordinates` 且 action 属于前 4 中的 `export_source_raw`/`external_llm_disclosure` 时命中——源码条件写法使 `export_coordinates` 由下方网格泛化分支处理） |
| `export_coordinates` | `ctx.contains_coordinates` 为真：无正数 `grid_deg`/`grid_size` → `ALLOW_WITH_CONDITIONS` 条件 `spatial_generalization_grid_required_before_export`；有 `min_cell_n` 且 `cell_counts` 中存在 `< min_cell_n` 的格且未应用 `small_cell_suppression_applied` → 追加 `ALLOW_WITH_CONDITIONS` 条件 `suppress_cells_below_min_cell_n` | 默认决策 `ALLOW`（或已有 `ALLOW_WITH_CONDITIONS`）；`rule_ids` 对应 `POL_SPATIAL_GENERALIZATION_REQUIRED` / `POL_SMALL_CELL_SUPPRESSION` |

辅助执行函数（宿主在导出前真正调用以落实上述条件）：
- `generalize_coordinates(coords, grid_deg)`：`grid_deg` 必须 `> 0`（否则 `ValueError`）；校验每条 `lat` 在 `[-90, 90]`、`lon` 在 `[-180, 180]`（越界 `ValueError`）；按 `floor(lon/g)*g + g/2`、`floor(lat/g)*g + g/2` 输出网格中心坐标（保留 6 位小数）与 `cell_key="grid:..."`，附中文精度说明（高纬度经度方向米距缩短）；不输出原始精确坐标。
- `suppress_small_cells(rows, group_keys, min_cell_n=5)`：`min_cell_n < 1` 抛 `ValueError`；按 `group_keys` 元组计数，保留计数 `>= min_cell_n` 的行；返回 `rows`（保留行）、`n_input_rows`、`n_kept_rows`、`suppressed_group_count`、`suppressed_row_count`、`min_cell_n` 与 `rule_source = "heuristic_min_cell_threshold_not_a_complete_statistical_disclosure_control_guarantee"`——**显式声明小单元阈值只是启发式抑制而非完备统计披露控制保证（不等同差分隐私）**。
### 6.4 单位、删失、科学公式与文件哈希工具

- 单位 `units.py`：仿射换算 `base = value * scale_to_base + offset_to_base`；`_UNIT_TABLE` 注册 `mass`（kg/g/mg/ug/µg/μg/t）、`volume`（L/l/mL/ml/uL/µL/m3）、`mass_conc`（kg/L、g/L、mg/L、ug/L/µg/L/μg/L、mg/mL）、`mass_fraction`（g/kg、mg/kg、ug/kg/µg/kg、`ppm`、`ppb`）、`molar_conc`（mol/L、mmol/L、umol/L/µmol/L、nmol/L、mol/m3）、`temperature`（K、degC/°C 偏移 273.15）、`dimensionless`（1/ratio/fraction、`%`=0.01）、`time`（s/min/h/d）、`length`（m/cm/mm/km/nm）。`convert` 返回 `{value, from_unit, to_unit, dimension, offset_applied}`；未知单位抛 `UnitError(code=UNKNOWN_UNIT)`，跨量纲（如 mg/L 转 degC 或 mg/kg 转 mg/L 不指明密度）抛 `DIMENSION_MISMATCH`；`are_same_dimension` 对未知单位返回 False 不抛异常。`wet_to_dry`/`dry_to_wet` 要求 `0 <= moisture_fraction < 1`（否则 `INVALID_MOISTURE_FRACTION`），换算公式 `wet/(1-m)` 与 `dry*(1-m)` 往返精确闭合。`molar_to_mass` 要求 `molar_conc -> mass_conc`（否则 `INVALID_CONVERSION_PAIR`）且显式提供 `molar_mass_g_mol > 0`（否则 `MOLAR_MASS_REQUIRED`）。
- ICP-MS 绝对限值单位一致性规则：`ms.icpms.cal_qc` 规则包中 SOP 绝对浓度上限（如 CCB/ICB/rinse 最大浓度）固定声明 `limit_unit: "ug/L"`，输入浓度若声明为 `mg/L` 等其他质量浓度单位，先将浓度**换算到 ug/L 再比较**；相对回收率（%）不受质量浓度单位缩放影响（`test_ms__icpms__cal_qc_property_unit_consistency` 实测通过）。`preflight` 用 `are_same_dimension(cu, "mg/L")` 阻断非质量浓度单位（`INVALID_ICPMS_CONCENTRATION_UNIT`）与未知单位（`UNKNOWN_CONCENTRATION_UNIT`）。
- 删失值 `censoring.py`（直接纠正 trail-blazer `data_profile.py` 对 `<0.01` 崩溃与静默丢弃）：`parse_censored_value(raw)` 返回 `{qualifier, limit_value, numeric_value, raw_display}`，qualifier 分类：`missing`（空串/na/n/a/null/none/nan/./- 或 None，注意判定在字符串 strip 小写后进行，**数值型 `-` 字符串与数值负号区分**：`-` 单独为 missing 但 `-3.5` 不匹配 missing）、`nd`（`nd/n.d./n.d/未检出/未检测到/below detection/bdl/below lod/<lod/<loq`）、`lt`（正则匹配 `<0.01`、`<=...`、`≤...` 提取 `limit_value` 上限）、`gt`（`>`、`>=`、`≥` 下限）、`approx`（`约`、`~`、`≈`、`=` 前缀数值，赋 `numeric_value`）、`eq`（精确有限数值）、`text_unparsed`（其余文本，`numeric_value=None` 不强转 float 崩溃！）。`summarize_censored_column` 汇总各 qualifier 计数与 `<` 限值列表，统计消费方必须显式选择删失处理方法，不得把 `<0.01` 静默从样本中丢弃后冒充全样本均值。
- 科学公式库 `formulas.py`（纯函数，无第三方依赖）：`suva254(absorbance_254, path_cm, doc_mg_l, basis='decadic')` 返回 dict（`path_cm<=0` 抛 `ValueError`；`basis` 仅允许 `'decadic'`（factor=1.0）或显式 `'napierian'`（factor=`ln(10)`≈2.302585093，单位标签注明 Napierian），其他 basis 抛 `ValueError`；`doc_mg_l` 为 None 或 `<=0` 或吸光度为 None 时返回 `{"value": None, "status": "NOT_EVALUABLE", "reason_code": "MISSING_DOC_OR_ABSORBANCE", ...}`，正常时 `value = factor*100*A254/(path_cm*DOC)`、`status="OK"`）、`decadic_absorption_coefficient`（返回 `decadic_per_cm` 与乘 `ln(10)` 的 `napierian_per_cm`）、`absorbance_from_transmittance_pct`（`T_pct/100 <= 0` 抛 `ValueError`）、`transmittance_pct_from_absorbance`（`100*10**(-A)`）、`spectral_slope`（`ln(A)` 域 OLS 斜率）、`slope_ratio`、`mass_error_ppm`（常量 `M_PROTON_U=1.007276466621`、`M_H_ATOM_U=1.00782503223`、`M_ELECTRON_U=0.000548579909065`）、`proton_vs_hydrogen_atom_diff_da`、`moran_expected(n)`（`-1/(n-1)`）、`shannon_bits_to_nats`、`shannon_hill_q1_from_bits`（`2**h_bits`）、`inner_filter_correction_factor(abs_ex, abs_em)`（`10^((A_ex+A_em)/2)`）。
- 文件与输入哈希 `fingerprint.py`：`sha256_file`/`md5_file` 以 1 MiB 分块流式读取；`is_secret_filename(name)` 对 `.env`、`.envrc`、以 `.env.` 开头或以 `.env` 结尾的文件名返回 True，但显式放行 `.env.example` 与 `.env.sample`；`hash_input_path(path)` 对普通文件返回文件 SHA-256，对**目录**递归调用 `build_file_manifest(recursive=True)` 返回 `files_manifest_sha256`（即目录内所有非秘密、非符号链接常规文件按相对路径排序后的 `{path, sha256, size_bytes, role}` 列表的 `canonical_sha256`）——**目录哈希天然排除 `.env` 秘密文件与符号链接**，既保护秘密不泄漏其哈希也不因符号链接漂移误判，目录哈希在 `run` 前由 `plan_builder` 与 `plugin_base` 双重核验一致。

### 6.5 PROV 血缘包 `provenance.py`（`prov-json-shaped/v1`）

`build_provenance_bundle(plan, run_result)` 输出过 `provenance-bundle-v1` Schema 并附自哈希 `prov_bundle_sha256`（`canonical_sha256` 排除该字段本身）的 PROV-JSON 风格对象：
- 命名空间 `prefix`：`tanli: https://tanli.local/ns/`、`prov: http://www.w3.org/ns/prov#`、`xsd: http://www.w3.org/2001/XMLSchema#`。
- 实体与活动：每个 `input_hashes` 端口生成 `tanli:input-<port>` 实体（`prov:type: tanli:DatasetSnapshot`，记录 `tanli:inputPort` 与内容 `tanli:sha256`）；单个活动 `tanli:activity-<run_id>`（`prov:type: tanli:PresetRun`，含 `presetId/planId/planSha256/startedAtTime/endedAtTime/status`）；唯一 Agent `tanli:preset_analyst_agent`（`prov:type: tanli:SkillAgent`）。
- 关系：每个输入生成 `used`（`prov:activity` + `prov:entity`）；每个声明产物文件生成 `tanli:output-<i>` 实体（记录产物 `name` 与 `sha256`；若 `provenance_dropped_export=True` 附 `tanli:provenanceDroppedExport: True`）并生成 `wasGeneratedBy` 与 `wasAttributedTo`；`wasDerivedFrom` 默认连接全部计划输入实体，**若产物条目带 `parent_qza_uuid` 且该 UUID 在 `qiime_artifacts` 中，则只链接该父 QIIME 实体**（精确父子血缘，如导出 TSV 精确派生自其 `.qza`）。
- `qiime_artifacts` 中每个 `.qza/.qzv` 另建实体 `qiime:<uuid去横线前32>`（`prov:type` 取 `semantic_type`/`type`，记录 `tanli:qiimeUuid`、`tanli:sha256`；若磁盘文件可读则用纯标准库 `inspect_qza_zip` 补充 `tanli:semanticType`、`tanli:format` 和最多前 30 条 `actions`），并在 `qiime_dag_notes` 中汇总 `{uuid, path_name, actions(前30条), is_qzv}` 供审计阅读。`provenance_ref` 字段固定指向 `"provenance.json"`（满足 `review` C10 检查）。
## 7. CLI、退出码、RunPlan 哈希、人类审批与状态机契约

### 7.1 CLI 总表（由 `preset_cli.build_parser()` 实际反射生成，未手写猜测）

统一入口：`python3 -B skills/tanli-preset-analyst/src/preset_cli.py <子命令>`（纯标准库，可从任意工作目录调用；脚本内部将自身所在 `src` 插入 `sys.path`）。**stdout 契约**：任何路径下 stdout 都只输出**一个 JSON 对象**并以换行结尾（`_emit` 使用 `ensure_ascii=False, allow_nan=False`）；错误 traceback 只写 stderr。返回给调用方的 Python `main(argv)` 返回整型退出码。

| 子命令路径 | 参数选项（flag、必填/可选、类型与默认值） |
|---|---|
| `catalog` | `-h/--help`(可选,str，默认 `==SUPPRESS==`) |
| `inspect` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--preset`(必填,str) |
| `preflight` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--preset`(可选,str)<br>`--request`(可选,str)<br>`--inputs`(可选,str)<br>`--params`(可选,str) |
| `plan` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--request`(必填,str)<br>`--work-dir`(必填,str)<br>`--runner-config`(可选,str) |
| `approve` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--plan`(必填,str)<br>`--gate`(必填,str)<br>`--option-id`(必填,str)<br>`--choice`(可选,str，默认 `approve`)<br>`--actor-type`(可选,str，默认 `human_user`)<br>`--decision-item-id`(可选,str)<br>`--rationale`(可选,str)<br>`--ledger`(可选,str) |
| `run` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--plan`(可选,str)<br>`--preset`(可选,str)<br>`--work-dir`(可选,str)<br>`--runner-config`(可选,str)<br>`--ledger`(可选,str)<br>`--timeout`(可选,int，默认 `3600`) |
| `bundle` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--plan`(必填,str)<br>`--out`(必填,str)<br>`--no-zip`(可选,bool(flag)，默认 `False`) |
| `run-bundle` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--bundle`(必填,str)<br>`--isolated-dir`(必填,str)<br>`--runner-config`(可选,str)<br>`--timeout`(可选,int，默认 `7200`) |
| `import-results` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--plan`(必填,str)<br>`--result-dir`(必填,str)<br>`--store-dir`(可选,str)<br>`--destination`(可选,str) |
| `review` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--plan`(必填,str)<br>`--run-result`(必填,str)<br>`--result-dir`(可选,str)<br>`--out-dir`(必填,str) |
| `export-evidence` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--plan`(必填,str)<br>`--run-result`(必填,str)<br>`--review`(必填,str)<br>`--out-dir`(必填,str)<br>`--result-dir`(可选,str) |
| `connectors` | `-h/--help`(可选,str，默认 `==SUPPRESS==`) |
| `connectors list` | `-h/--help`(可选,str，默认 `==SUPPRESS==`) |
| `connectors inspect` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--connector`(必填,str) |
| `connectors preflight` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--connector`(必填,str)<br>`--query`(可选,str，默认 `{}`) |
| `connectors fetch` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--connector`(必填,str)<br>`--query`(可选,str，默认 `{}`)<br>`--online`(可选,bool(flag)，默认 `False`)<br>`--out-dir`(可选,str)<br>`--max-pages`(可选,int，默认 `10`)<br>`--max-items`(可选,int) |
| `isa-inspect` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--dir`(必填,str) |
| `policy-check` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--action`(必填,str)<br>`--context`(可选,str) |
| `evolve` | `-h/--help`(可选,str，默认 `==SUPPRESS==`) |
| `evolve check-diff` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--diff`(必填,str)<br>`--base-tree`(必填,str)<br>`--store-dir`(可选,str) |
| `evolve replay` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--diff`(必填,str)<br>`--candidate-id`(必填,str)<br>`--base-tree`(必填,str)<br>`--benchmark-dir`(必填,str)<br>`--work-root`(必填,str)<br>`--store-dir`(必填,str) |
| `evolve bootstrap-stable` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--store-dir`(必填,str)<br>`--base-tree`(必填,str)<br>`--semver`(可选,str，默认 `0.1.0`) |
| `evolve approve` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--store-dir`(必填,str)<br>`--gate`(必填,str)<br>`--plan-sha256`(必填,str)<br>`--option-id`(必填,str)<br>`--candidate-key`(必填,str)<br>`--actor-type`(可选,str，默认 `human_user`)<br>`--item-id`(可选,str)<br>`--rationale`(可选,str) |
| `evolve promote-canary` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--store-dir`(必填,str)<br>`--candidate-id`(必填,str) |
| `evolve promote-stable` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--store-dir`(必填,str)<br>`--candidate-id`(必填,str) |
| `evolve rollback-plan-hash` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--store-dir`(必填,str)<br>`--to-version`(必填,str) |
| `evolve rollback` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--store-dir`(必填,str)<br>`--to-version`(必填,str)<br>`--run-store-dir`(可选,str)<br>`--reason`(可选,str) |
| `evolve resolve-version` | `-h/--help`(可选,str，默认 `==SUPPRESS==`)<br>`--store-dir`(必填,str)<br>`--channel`(可选,str，默认 `stable`) |

### 7.2 退出码与关键 `error.code` 对照表（按 `preset_cli.py` 控制流逐行核对）

| 退出码 | 触发条件 | stdout JSON 中的代码字段 |
|---|---|---|
| `0` | 命令成功完成；**特例**：`preflight` 对 `status=planned` 预设也返回 **0**，stdout 为 `ok=false, runnable=false, preset_status="planned", reason_code="PRESET_NOT_IMPLEMENTED"` 的咨询报告（预检是查询，不产结果） | 各命令成功 JSON（`preflight` 含 `grade` GREEN/YELLOW/RED） |
| `1` | `main()` 兜底捕获的非 `ContractError` 异常（包括 `ValueError`/`FileNotFoundError`/`RunnerExecutionError`（仅在未被局部捕获处，如 `run-bundle` 的 `BUNDLE_RUN_FAILED`）等） | `{"ok": false, "error": {"code": getattr(exc, 'code', type(exc).__name__), ...}}`，stderr 附 traceback |
| `2` | ① `preflight` 对 implemented 预设存在阻断 `blocks`（`ok=false`）；② `main` 捕获 `ContractError`（如 `plan` 的 `PRESET_NOT_IMPLEMENTED`、`PREFLIGHT_BLOCKED`，`inspect`/`preflight` 未知预设 `PRESET_NOT_FOUND`）；③ `run --preset <planned>` 或 `run` 中 manifest 为 planned → `PRESET_NOT_IMPLEMENTED`；④ implemented 预设 `run` 无 `--plan` → `APPROVED_PLAN_REQUIRED`；⑤ `run` 无 `--plan` 也无 `--preset` → `PLAN_OR_PRESET_REQUIRED`；⑥ `preflight` 无 preset → `PRESET_REQUIRED`；⑦ `connectors fetch` 远程未加 `--online` → `ONLINE_FLAG_REQUIRED_FOR_NETWORK_FETCH` | `{"ok": false, ...}` 或 preflight 报告（含 `blocks[].code`：`UNKNOWN_PARAMETER`, `UNSUPPORTED_PARAMETER`, `MISSING_REQUIRED_PARAMETER`, `PARAMETER_SCHEMA_INVALID`, `MISSING_REQUIRED_INPUT`, `UNKNOWN_INPUT_PORT`, `INPUT_PATH_NOT_FOUND`, `RAREFIED_TABLE_FOR_DA`, `QZV_AS_ACTION_INPUT`, `QZA_CHECKSUM_FAILED`, `TRIM_LEFT_GE_TRUNC_LEN`, `INVALID_IUPAC_PRIMER`, `PRIMER_SEQUENCES_REQUIRED`, `BATCH_GROUP_CONFOUNDED`, `ESTIMATOR_MISSING_INCOMPATIBLE`, `RECIPROCAL_LOOP_UNSUPPORTED`, `ROW_ORDER_JOIN_FORBIDDEN`, `GROUP_LEAKAGE_RANDOM_CV_REJECTED` 等——完整领域预检块码见 `preflight.py`） |
| `3` | ① `approve` 时磁盘 `run-plan.json` 自哈希与 `plan_sha256` 不符（`PLAN_SELF_HASH_INVALID`）；② `import-results` 抛 `ImportRejection`（14 种错误码，见第 10.4 节；另有 `run-result` Schema 不符抛 `ContractError` 走 rc 2）；③ `export-evidence` 抛 `EvidenceExportError`（`REVIEW_REPORT_HASH_INVALID`, `REVIEW_PREVENTS_EXPORT`, `EVIDENCE_BINDING_MISMATCH`, `EVIDENCE_SOURCE_ARTIFACT_MISSING`, `EVIDENCE_ARTIFACT_HASH_MISMATCH`）；④ `connectors fetch` 抛 `ConnectorError` 或本地适配器异常（`LOCAL_ADAPTER_ERROR`） | `ok: false` + `error.code` |
| `4` | `run` 在执行 runner 前 `_verify_plan_ready_for_run` 安全门禁拒绝（尚未启动任何计算子进程） | `HUMAN_APPROVAL_REQUIRED_OR_INVALID`（缺 gate 审批或最新 choice 非 approve，details 附 `evaluation.missing_gates` 与 `unapproved_gates`）、`PLAN_SELF_HASH_INVALID`、`INPUT_CONTENT_CHANGED`（附 expected/current 哈希）、`ENV_LOCK_CHANGED`、`DECISION_LEDGER_TAMPERED` |
| `5` | ① `run` 中 `runner_client.execute_plan_via_runner` 抛局部捕获的 `RunnerExecutionError`（`RUNNER_TIMEOUT`、`RUNNER_NO_RESULT_FILE`）或 `rr.status != "succeeded"`/`rr.exit_code != 0`（此时 `error.code` 取 `rr.error.code` 如 `PREFLIGHT_BLOCKED`/`UNSUPPORTED_PARAMETER`/`RAREFIED_TABLE_FOR_DA`/R 或 QIIME 底层错误码，或 `RUNNER_EXECUTION_FAILED`，details 附 `run_result_path` 与 `run_result`）；② `run-bundle` 产出了 `run-result.json` 但 `status != "succeeded"`（stdout `ok=false` 且 `run_result.error.code` 为 `PLAN_HASH_MISMATCH`/`ENV_LOCK_CHANGED`/`INPUT_CONTENT_CHANGED`/`BUNDLE_INPUT_MISSING`/`PRESET_NOT_IMPLEMENTED` 或插件错误码） | `error.code` 或 `run_result.error.code`（E2E 场景 4 N3/N4 实测分别命中 `PLAN_HASH_MISMATCH` 与 `INPUT_CONTENT_CHANGED`） |
| 特殊：`review` | **永远返回 0**（只要 plan 和 run-result JSON 可读且成功生成报告） | 审查结论放在 `review_report.json.outcome`（`PASS`/`WARN_HUMAN`/`NEEDS_REWORK`/`BLOCK`），**机器状态流转必须读该字段而非 review 退出码** |

### 7.3 RunPlan 结构、`plan_sha256` 字段子集与路径无关性

`build_run_plan`（`plan_builder.py`）先对 `status == "planned"` 直接抛 `ContractError("PRESET_NOT_IMPLEMENTED")`，再运行 `run_preflight`（`pf.ok` 为假抛 `PREFLIGHT_BLOCKED` 并附 `preflight_report`）。拒绝任何文件名属于秘密文件（`is_secret_filename`）的输入路径进入计划。随后计算 `input_hashes`（每个端口 `hash_input_path`；`metadata_files` 额外以键 `"metadata_extra:<文件名>"` 记录哈希）与 `environment_locks`。

- `environment_locks` 内容（`compute_environment_lock_bindings`）：对默认 `runner_config.json`（路径由 `TANLI_RUNNER_CONFIG` 环境变量或默认 `$HOME/.local/share/tanli-preset-analyst/config/runner_config.json` 决定）记录其文件 SHA-256（键 `"runner_config.json"`）；对仓库 `preset-runner/envs/` 下所有 `*.lock.json` 与 `environment_manifest.json` 记录文件 SHA-256（键 `envs/<文件名>`）；对 `preset-runner/uv.lock` 记录文件 SHA-256（键 `uv.lock`）。
- `resolved_params`：默认取 `preflight` 解析出的参数值（manifest `default` 合并用户参数），并保证 `certified_parameters` 中用户显式给出的值被纳入；`dag` 从 manifest `dag.steps` 提取 `{id, depends_on, kind}`；`human_gates_required` 为 preflight 合并 manifest 默认 gate 后按 G1<G2<G3 排序的列表。
- **`plan_sha256` 哈希字段白名单（`decisions.PLAN_HASH_FIELDS`，共 11 个字段）**：
```text
schema_version, preset_id, preset_version, parameters, resolved_params,
input_hashes, environment_locks, dag, human_gates_required, decisions,
provenance_policy
```

`compute_plan_hash(plan)` 只对上列 11 个字段中存在的键构造子 dict，计算 `canonical_sha256`（`normalize_nfc` Unicode NFC 规范化 → `json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)` → UTF-8 SHA-256）。
- **路径无关性与安全权衡**：`inputs`（文件路径字符串）、`plan_id`、`run_id`、`created_at`、`preflight_report` **不参与** `plan_sha256` 计算！因此 bundle 重定位到异机目录、把 `inputs` 改为 `payload_inputs/...` 相对路径后，`plan_sha256` 逐字节不变（E2E 场景 4 实测 `relocated_plan_sha256 == original_plan_sha256`）。安全性不靠路径字符串保密，而靠入哈希的 `input_hashes`（内容寻址指纹）与 `environment_locks`：执行前重新哈希磁盘上的真实输入与环境锁文件内容并比对，改路径不影响绑定，改内容一字节即触发 `INPUT_CONTENT_CHANGED`。
- `provenance_policy` 固定写入 `run-plan/v1`：`qiime_native_provenance`（当 `runtime.engine` 为 `qiime2-cli`/`mixed` 或 `preset_id` 以 `seq.amplicon` 开头时 True）、`export_boundary_policy: "provenance_dropped_export marked with parent .qza UUID and SHA-256"`、`retain_qza_qzv: true`、`no_semantic_type_laundering: true`、`no_rarefied_table_for_da: true`。
### 7.4 人类审批哈希链账本（`human-decision-v1`）与审批判定

- 默认账本路径：`<plan_path 所在目录>/decisions.jsonl`（`plan` stdout 的 `default_ledger` 亦指向该路径）；可用 `--ledger` 显式指定同一账本（**同一 plan 多次 `approve` 必须写入同一账本**，否则 `run` 只查默认或指定账本看不到其他文件中的审批）。
- 字段枚举（直接取自 `human-decision-v1.schema.json`）：`gate` ∈ `["G1", "G2", "G3", "EVOLVE_CANARY", "EVOLVE_STABLE", "EVOLVE_ROLLBACK"]`；`choice` ∈ `["approve", "reject", "modify_and_replan", "hold"]`；`actor_type` ∈ `["human_user", "test_automation_approver"]`。
- 追加算法（`append_decision`）：先调 `load_and_verify_chain` 验证已有账本全链完好（断链抛 `ValueError("ledger chain broken: ...")` 拒绝追加）；取最后一条 `record_sha256`（无记录则字面量 `"GENESIS"`）作为新记录 `prev_record_sha256`；补齐 `schema_version="human-decision/v1"`、`decision_id=new_id("dec")`、`decided_at=utc_now_iso()`（UTC ISO8601 秒精度 `Z`）；用 `with_self_hash`（去掉 `record_sha256` 后对全部其余字段求 `canonical_sha256`）计算 `record_sha256`；以紧凑单行 JSON `sort_keys=True` 追加写入并 `flush()`。`approve` 子命令写完后额外用 `human-decision-v1` 校验一次。
- 链验证（`load_and_verify_chain`）逐行检查：合法 JSON 且为对象、`prev_record_sha256` 等于上一行 `record_sha256`（首行须等于 `"GENESIS"`）、`record_sha256` 自哈希正确；任一不符立即返回 `ok=False` 与中文错误位置，由 `_verify_plan_ready_for_run` 映射为 rc=4 `DECISION_LEDGER_TAMPERED`。
- 审批判定 `evaluate_gate_approvals(records, plan_sha256, gates, run_id=None)`：对每个必需 `gate`，筛选 `gate == g` 且 `plan_sha256` 等于当前计划哈希且（若指定 `run_id`）`r.run_id in (None, plan.run_id)` 的记录列表；无记录 → `missing`；有记录则取**列表最后一条** `last`（按账本顺序的最后决策为准，允许人类改判或撤回），仅当 `last.choice == "approve"` 且 `last.selected_option_id` 非空时视为 `approved=True`（最新为 `reject`/`hold`/`modify_and_replan` 都会使该 gate `approved=False` 并列入 `unapproved_gates`）。
- 门禁语义与触发规则：
| Gate | 语义 | manifest 默认与 preflight 动态追加规则（来自 `preflight.py`） |
|---|---|---|
| `G1` | 方法与参数计划审查（基础门禁） | 所有 implemented 原子预设 manifest `human_gates` 默认均含 G1（具体以第 2 节各卡片的 `human_gates` 字段为准） |
| `G2` | 科学边界例外/特征或引物/插补处理变更确认 | `raw_qc_denoise` `primer_mode=primers_already_removed`（用户断言引物已去除，跳过 cutadapt 切除）；`feature_qc` 指定 `remove_feature_ids` 或 `taxa_filter_organelles=True`；`spectra.eem.parafac` `skip_ife=True`；`stat.ml` `cv_strategy=random` 但有 `group_column` 且 `allow_random_cv_override=True`（泄漏豁免确认） |
| `G3` | 外部披露/受限数据再分发/敏感导出人类授权 | `policy.py` 中 `human_g3_external_disclosure_approved`、`human_g3_redistribution_approved` 条件标记；原子预设当前默认不由 preflight 自动加 G3（外部连接器 fetch 通过显式 `--online` 开关控制） |

- **诚实的局限声明**：当前 `_verify_plan_ready_for_run` 检查 `choice/plan_sha256/run_id` 与哈希链完整性，但**不在代码内强制拒绝 `actor_type == "test_automation_approver"`**（否则自动化 E2E 测试无法用该身份批准）；`human-decision-v1` 把两者都列入 enum 正是为了把测试审批与生产人工审批在数据上可区分。生产宿主集成时应增加一层会话来源检查（只有来自真实人类交互确认工具的审批才接受 `actor_type="human_user"`，拒绝宿主 Agent 自行伪造人类点击）。另外，人类审批哈希链本身使用 SHA-256 防篡改检测而非非对称数字签名——若攻击者拥有账本目录写权限并整条重写重算哈希，链校验无法分辨；路线图 M4 引入 Ed25519 人类公钥签名与只追加外部锚定（见第 11 节同类边界）。
### 7.5 状态机契约（`state_machine.py` 纯函数表）与 CLI 持久化集成现状

- 16 个状态 `STATES`：`INTAKE`, `PREFLIGHT`, `PLANNED`, `WAIT_G1`, `WAIT_G2`, `WAIT_G3`, `READY_TO_RUN`, `RUNNING`, `SUCCEEDED`, `FAILED`, `BLOCKED`, `BUNDLED`, `IMPORTED`, `REVIEWED`, `EVIDENCE_EXPORTED`, `CANCELLED`。终态成功常量 `TERMINAL_SUCCESS = "EVIDENCE_EXPORTED"`。
- `transition(current, event)` 纯函数：未知 `current` 抛 `StateTransitionError(code="UNKNOWN_STATE")`；`(current, event)` 不在表内抛 `StateTransitionError(code="ILLEGAL_TRANSITION")`；否则返回目标状态（纯函数无副作用）。
| 当前状态 `current` | 允许事件 `event` → 下一状态 |
|---|---|
| `INTAKE` | `preflight_pass` → `PREFLIGHT`<br>`preflight_block` → `BLOCKED`<br>`cancel` → `CANCELLED` |
| `PREFLIGHT` | `plan_created_no_gate` → `PLANNED`<br>`plan_created_gate_G1` → `WAIT_G1`<br>`plan_created_gate_G2` → `WAIT_G2`<br>`plan_created_gate_G3` → `WAIT_G3`<br>`cancel` → `CANCELLED` |
| `PLANNED` | `run_requested` → `RUNNING`<br>`invalidate` → `PLANNED`<br>`cancel` → `CANCELLED` |
| `WAIT_G1` | `gate_G1_approved` → `READY_TO_RUN`<br>`gate_rejected` → `CANCELLED`<br>`invalidate` → `PLANNED` |
| `WAIT_G2` | `gate_G2_approved` → `READY_TO_RUN`<br>`gate_rejected` → `CANCELLED`<br>`invalidate` → `PLANNED` |
| `WAIT_G3` | `gate_G3_approved` → `READY_TO_RUN`<br>`gate_rejected` → `CANCELLED`<br>`invalidate` → `PLANNED` |
| `READY_TO_RUN` | `run_requested` → `RUNNING`<br>`invalidate` → `PLANNED`<br>`cancel` → `CANCELLED` |
| `RUNNING` | `run_succeeded` → `SUCCEEDED`<br>`run_failed` → `FAILED`<br>`run_timeout` → `FAILED`<br>`run_blocked` → `BLOCKED` |
| `SUCCEEDED` | `bundle_created` → `BUNDLED`<br>`results_imported` → `IMPORTED`<br>`reviewed` → `REVIEWED` |
| `FAILED` | `replan` → `INTAKE`<br>`cancel` → `CANCELLED` |
| `BLOCKED` | `replan` → `INTAKE`<br>`cancel` → `CANCELLED` |
| `BUNDLED` | `run_requested` → `RUNNING`<br>`results_imported` → `IMPORTED`<br>`cancel` → `CANCELLED` |
| `IMPORTED` | `reviewed` → `REVIEWED`<br>`review_block` → `BLOCKED` |
| `REVIEWED` | `export_evidence` → `EVIDENCE_EXPORTED`<br>`review_block` → `BLOCKED`<br>`run_requested` → `RUNNING` |
| `EVIDENCE_EXPORTED` | （无出边） |
| `CANCELLED` | `replan` → `INTAKE` |

- `initial_state_for_gates(gates)`：按 `G1, G2, G3` 顺序过滤存在的门禁，无门禁返回 `"PLANNED"`，有门禁返回 `"WAIT_<首个门禁>"`（如 `["G1","G2"]` 初始 `WAIT_G1`）。
- `advance_with_plan_and_approvals(plan, approvals, input_hashes_now, env_locks_now)` 纯决策辅助函数在返回 `{"ok": True, "next_state": "RUNNING", ...}` 前依次检查：① `compute_plan_hash(plan) == plan.plan_sha256`（否则 `PLAN_SELF_HASH_INVALID`）；② `input_hashes_now == plan.input_hashes`（`INPUT_CONTENT_CHANGED`）；③ `env_locks_now` 与 `plan.environment_locks` 完全相等（`ENV_LOCK_CHANGED`）；④ 对 `human_gates_required` 每个 gate 筛 `gate` 匹配且 `plan_sha256` 匹配的记录取最后一条：缺失抛 `MISSING_APPROVAL_FOR_GATE`、最新 `choice != "approve"` 抛 `GATE_NOT_APPROVED`、缺 `selected_option_id` 抛 `MISSING_OPTION_ID`。
- **CLI 集成现状（诚实说明，不夸大强制覆盖）**：`preset_cli.py` 的强制安全边界由 **落盘的 `run-plan.json` + 同目录 `decisions.jsonl` 哈希链账本 + `_verify_plan_ready_for_run`（自哈希/输入哈希/环境锁/gate 审批四重复核）+ `run-result.json`/`run-manifest.json` 自哈希与 `review.py` C01–C11** 实际执行；`state_machine.py` 的 16 状态转移表与 `advance_with_plan_and_approvals` 当前作为已单元测试覆盖的纯状态/决策模块与契约规范提供，CLI 未把每次状态转移写入独立的 `state.json` 持久化状态机文件，也未在 `CLI` 中调用 `state_machine.transition` 做事件流重放。这一差异已在 M2 路线图中列为“把状态机事件流持久化接入 `catalog_store.register_run` 与 CLI 审计日志”的接线项，避免把未持久化的事件溯源说成已上线。
## 8. 子进程沙箱、运行时锁定、QIIME/R 桥与模型规格契约

### 8.1 子进程执行模型、资源回收与“沙箱”能力边界（诚实分级）

- 所有外部命令（`qiime`、`Rscript`、QBridge Python helper、`python -m tanli_preset_runner`）一律以 **argv 字符串列表 + `shell=False`** 调用，绝不拼接 shell 命令字符串，绝不使用 `os.system` 或 shell 管道解释用户输入；参数中的文件路径经 `Path.resolve()` 绝对化。
- 进程组隔离与超时强杀：`runner_client._run_process_group` 与 `QBridge._run_argv`/`RBridge.run_script` 使用 `subprocess.Popen(..., shell=False, start_new_session=True, stdout=<logfile>, stderr=<logfile>)`（独立会话与进程组，标准输出/错误写日志文件而非无界内存缓冲）；`proc.wait(timeout=timeout_s)` 超时捕获 `TimeoutExpired` 后执行 `os.killpg(proc.pid, signal.SIGKILL)` 杀掉整个进程组（防止 R 派生的 worker 或 Python BLAS 子进程残留为孤儿），随后 `proc.wait(timeout=15~20)` 回收并标记 `timed_out=True`、按失败状态处理（`RunnerExecutionError` `RUNNER_TIMEOUT` 或 `PluginError` `R_SCRIPT_TIMEOUT` 等）。
- 子进程环境清洗（`runner_client.clean_subprocess_env` 与 `QBridge`/`RBridge`）：剔除键名大写含 `API_KEY`、`TOKEN`、`SECRET`、`PASSWORD` 的环境变量及 `PYTHON*` 变量（防止 PYTHONPATH/PYTHONSTARTUP 注入宿主解释器，再按需显式设置干净的 `PYTHONPATH`）；强制 `PYTHONDONTWRITEBYTECODE=1`、`LANG=C.UTF-8`、`LC_ALL=C.UTF-8`、`MPLBACKEND=Agg`、`OMP_NUM_THREADS`/`OPENBLAS_NUM_THREADS` 等线程上限；`runner_client` 在 `offline_env=True`（默认）下强制 `http_proxy/https_proxy/HTTP_PROXY/HTTPS_PROXY = http://127.0.0.1:9` 且 `no_proxy/NO_PROXY/all_proxy/ALL_PROXY = ""`（不可达本地端口），并设置隔离 `GNUPGHOME`（`runner_config.gnupg_home`）。
- 离线测试的进程内 socket 守卫：`preset-runner/tests/conftest.py`（session 级）与 `skills/tanli-preset-analyst/tests/conftest.py`（autouse fixture）monkeypatch 阻断出站 `socket` 连接（以及技能测试阻断 `getaddrinfo`）；`verify_goal.py` 另用 `preset-runner/scripts/_offline_pytest_runner.py` 在 **import pytest 之前** 安装进程级 `socket.connect/connect_ex`（对 `AF_INET`/`AF_INET6` 拒绝，`AF_UNIX` 放行以保证 GPG agent 等本地 Unix socket 正常工作）、`create_connection` 与 `getaddrinfo` 阻断，使测试收集、导入、fixture setup/teardown 全程无出站连接。
- **沙箱边界诚实声明**：当前重型子进程运行在**本机当前用户身份的原生进程**中，不是 Docker/Podman/seccomp/AppArmor/用户命名空间沙箱。已实现的是：审批与内容哈希绑定、`shell=False` argv 白名单、环境密钥清洗、不可达代理、测试进程内 socket 守卫、进程组超时强杀、输入/输出哈希核验。残余风险：被恶意修改但已获用户审批通过的 runner Python 代码在子进程内若硬编码 socket IP 直连外网，不受**测试进程内** Python socket monkeypatch 约束（仅靠代理环境变量约束 HTTP 客户端）。因此 `run` 才严格要求先审批后执行、候选代码演化禁区禁止改执行/安全脚本。彻底的内核级网络命名空间/seccomp 隔离列入 M4 加固路线；本 goal 遵守不碰 `docker.sock`、不 sudo 约束，未使用容器。
### 8.2 三类外部锁定运行时与 QIIME CLI 契约缓存

| 项目 | 真实值（全部在仓库外） |
|---|---|
| uv Python 3.12 解释器路径 | `/home/honghl/.local/share/tanli-preset-analyst/venvs/py312/bin/python`（Python `3.12.x`；`preset-runner/pyproject.toml` `requires-python = ">=3.12,<3.13"`，`[tool.uv] package = false`） |
| `uv.lock` 文件与 SHA-256 | `preset-runner/uv.lock`；`sha256 = ff1f4c8e9925e0684314d50c3019de34ef5294cb554b2ebccac05121acfeef37`（`runner_config.uv_lock_sha256` 一致） |
| uv 可复现同步命令 | 工作目录 `preset-runner/`：`UV_PROJECT_ENVIRONMENT=<venv_dir>`、`UV_CACHE_DIR=$HOME/.cache/tanli-preset-analyst/uv-cache`、`UV_PYTHON=3.12`、`UV_PYTHON_DOWNLOADS=never` 下执行 `uv sync --frozen --project preset-runner` 与 `uv sync --frozen --offline --project preset-runner`（离线复现验证由 `verify_goal.py` 重跑验证） |
| QIIME 2 conda 前缀（官方原样） | `/home/honghl/.local/share/tanli-preset-analyst/envs/qiime2-2026.10`；conda-meta 共 **724** 个包记录，`conda-meta/history` 仅 **1 个 `==>` 事务块**（初始 YAML 创建，之后零额外 conda/pip 安装事务） |
| QIIME 官方 YAML（钉死 commit） | commit `ed5d059310b881200166fd234d048a4332046ae3`；原始 URL `https://raw.githubusercontent.com/qiime2/distributions/ed5d059310b881200166fd234d048a4332046ae3/2026.10/qiime2/released/rachis-qiime2-linux-64-conda.yml`（本机下载经 jsDelivr 镜像 `https://fastly.jsdelivr.net/gh/qiime2/distributions@ed5d059310b881200166fd234d048a4332046ae3/2026.10/qiime2/released/rachis-qiime2-linux-64-conda.yml` 获取同一 commit 字节并核对哈希）；YAML 大小 `14312` B；SHA-256 `6bcf2466c1ecde6669cf00e82511a4d3eae696be058ebf3961a5ca30b7199125`（缓存副本位于 `$HOME/.cache/tanli-preset-analyst/downloads/rachis-qiime2-linux-64-conda.yml`） |
| 官方 YAML conda 包名与框架包名 | 发行版元包 conda 名为 `qiime2=2026.10.0`；框架包为 `rachis=2026.10.1`、CLI 包为 `rachis-cli=2026.10.0`（`qiime info` 输出 `rachis release: 2026.10` / `rachis version: 2026.10.1` / `rachis-cli version: 2026.10.0`，**无 `q2cli`**） |
| 外部 micromamba 与专用 rc | micromamba `2.10.0`（二进制 SHA-256 `9a97976244929bbae28fb1fae504e74a3e7e6d1932870e3a03321f01b7fbd07b`，安装前从 conda-forge `repodata.json` 核对 tarball SHA-256 后只安全解包 `bin/micromamba` 单一常规文件）；外部专用 rc 路径 `$HOME/.local/share/tanli-preset-analyst/config/micromamba.rc`，调用显式 `-r <外部 MAMBA_ROOT> --rc-file <rc>` 且环境设 `MAMBA_RC_FILES`/`MAMBA_PKGS_DIRS`/`CONDA_PKGS_DIRS`，绝不读写用户默认 `~/.condarc` 或 `~/micromamba` |
| R 4.5 扩展前缀（单前缀模式） | `r45-extra`：`/home/honghl/.local/share/tanli-preset-analyst/envs/r45-extra`（conda-meta `390` 个包，history 1 个事务块；R `4.5.3`）。锁规格为 `r-base=4.5`、`r-jsonlite`、`r-lavaan`、`r-dharma`、`r-piecewisesem`、`r-lme4`、`bioconductor-aldex2`、`bioconductor-xcms`（传递解析出 `lavaan 0.7-2`、`DHARMa 0.5.1`、`piecewiseSEM 2.3.2`、`lme4 2.0-6`、`jsonlite 2.0.0`、`ALDEx2 1.42.0`、`xcms 4.8.0`、`mzR 2.44.0` 及 `MSnbase`/`mvtnorm`/`MASS`；**未装 `MsBackendMzR`**，故 XCMS 读取用 `MSnbase::readMSData(..., msLevel.=1L, mode='onDisk')`） |
| OCI 容器参照摘要（未在本机使用） | `quay.io/qiime2/qiime2:2026.10@sha256:8a2d14be88c39c22b605ace8aa3abd0adf3564f1c371df7baddbf6783b67188b`（仅作版本参照记录；本机实际计算用 micromamba 创建的上述 conda 前缀，未使用 Docker/未触碰 `docker.sock`） |
| 锁文件字段与复核 | `preset-runner/envs/qiime2-2026.10.lock.json` 与 `r45-extra.lock.json` 每条 `packages` 含全部 7 字段 `name/version/build/subdir/url/sha256/md5`；runner CLI `python -B -m tanli_preset_runner verify-locks --runner-config <cfg>` 读取各前缀 `conda-meta/*.json`（排除 `history`）逐包比对 6 字段值 + 名称集合一致（无 missing/extra/changed）且 `sha256`/`md5` 均非空，全过返回 `ok: true` 与退出码 0 |
| 外部 `qiime_cli_contract.json` | 路径 `/home/honghl/.local/share/tanli-preset-analyst/config/qiime_cli_contract.json`：`qiime_info_stdout`、`plugin_versions`（`rachis_core` 与 `rachis-cli` 及 28 个插件共 30 项，全部插件版本属 `2026.10` 家族前缀，patch 有 `2026.10.0`/`2026.10.1` 混合）、`actions`（33 个 `plugin/action` + 9 个 `tools/*` 共 42 键，每项含 `all_flags/input_flags/param_flags/output_flags/has_output_dir/param_lines/help_text_sha256`）、`tools`（9 个 `tools/*` 键同结构） |

外部专用 `micromamba.rc` 完整行内容（记录于 `environment_manifest.json.micromamba_rc`）：

```yaml
channels:
  - https://packages.qiime2.org/qiime2/2026.10/qiime2/released
  - conda-forge
  - bioconda
channel_priority: flexible
repodata_fns:
  - repodata.json
pkgs_dirs:
  - /home/honghl/.cache/tanli-preset-analyst/conda-pkgs
ssl_verify: true
always_yes: true
remote_connect_timeout_secs: 30.0
remote_read_timeout_secs: 180.0
remote_max_retries: 5
```

### 8.3 QIIME CLI 桥（`qiime_bridge.py`）与 provenance/语义边界契约

- **本地 `--help` 契约核验（`_allowed_flags` 与 `_assert_flag`）**：每次 `action(plugin, action, ...)` 先取缓存 `qiime_cli_contract.json` 中 `<plugin>/<action>`（tools 用 `tools/<tool>`）的 `all_flags`；未命中缓存时才执行 `[qiime, plugin, action, "--help"]`（或 `qiime tools <tool> --help`）并用正则 `r"(?<!\S)--[a-zA-Z0-9][a-zA-Z0-9\-]*"` 提取真实 flag 集。所有映射出的 flag（`--i-*` 输入端口、`--o-*` 输出端口、`--p-*`/`--p-no-*` 参数、`--m-metadata-file` 等 metadata flag 与 `extra_argv` 中每个 `--` 开头 token）都经 `_assert_flag` 检查必须在 `all_flags` 集合中，否则抛 `PluginError` 拒绝运行未知/改名 flag！这就是 2026.1 `summarize_plus`→`summarize`、manifest 参数名变化等上游演进在本机第一时间暴露而非静默拼错 CLI 的机制。
- 参数 flag 映射与渲染细节（逐行对应 `QBridge.action` L293–367）：`inputs` 键转 `--i-<kebab(pname)>`；`outputs` 键转 `--o-<kebab(pname)>`（写前若目标已存在且 `remove_existing_outputs=True` 先删除文件或目录树）；`params` 键转 `--p-<kebab(pname)>`（`f_no = --p-no-<kebab>`）：① 布尔值 `val`：若 `f` 与 `f_no` 都在 `all_flags` 中则追加 `f`（True）或 `f_no`（False）；若仅 `f` 在 `all_flags` 中且 `val=True` 则追加 `f`，`val=False` 且 `f` 为仅正向 flag 时**省略不传**；若两者均不在 `flags` 中抛 `PluginError(code="PLUGIN_CONTRACT_MISMATCH")`。② 列表 `val`：先 `_assert_flag(f)`，再对每个元素重复追加 `[f, str(item)]`（逐元素重复同一 flag）。③ 其他标量：`_assert_flag(f)` 后追加 `[f, str(val)]`；`val is None` 的参数一律跳过。`extra_argv` 中每个以 `--` 开头的 token 都经 `_assert_flag` 核验后原样追加。运行失败：超时（`timed_out` 或 `os.killpg` 进程组终止）抛 `QIIME_TIMEOUT`，非零退出码抛 `QIIME_ACTION_FAILED`（`details` 含 `label, stderr_tail, stdout_tail, argv`）；`tools_action` 非零退出抛 `QIIME_TOOL_FAILED`（`details` 含 `stderr_tail, stdout_tail`）。`metadata` 计算端口通过 `--m-metadata-file`（或分组列所需 `--m-metadata-column` 等经 `_assert_flag` 核验的 `extra_argv`）传入。
- `qiime-metadata.tsv` 规范化（`write_qiime_metadata_tsv`）：读取 CSV 或 TSV（自动按扩展名选分隔符），首行为 header，若第二行首格以 `#q2:types` 开头先剔除旧类型行；写出标准 TSV（首列 ID 列名保留或规范化）并在第二行写 `#q2:types\t<categorical|numeric>...` 类型声明。**分类判定优先级**：显式 `categorical_columns` 集合优先于 `numeric_columns`；ID 候选列强制 `categorical`；其余列若显式 `numeric_columns` 或全部非缺失值为可解析 float 才判 `numeric`，字符串/混合值默认 `categorical`；`is_categorical_series_dtype` 显式兼容 pandas 3 `StringDtype`（不再用 `dtype == object` 判断字符串列），保证 `group/batch` 等标签列不会被错误标为 numeric 触发 QIIME metadata 报错。
- V2 FASTQ manifest：生成标准 **TSV** `PairedEndFastqManifestPhred33V2`（表头 `sample-id\tforward-absolute-filepath\treverse-absolute-filepath`，可附 `#q2:types` 行），不是 V1 逗号分隔 `sample-id,filename,direction`；技能/runner 在导入前流式核对双端配对、Phred+33 编码与配对样本名一致。
- 默认扩增子关键动作与 flag 实证表（全部 flags 已用缓存 `qiime_cli_contract.json` 核验存在）：
| `plugin/action` 键 | 缓存覆盖 | 本次核对存在的 flag | 若列出的 flag 不在缓存中（自动核对列） |
|---|---|---|---|
| `demux/summarize` | `10` flags 已缓存 | `--i-data`, `--o-visualization` | 无 |
| `cutadapt/trim-paired` | `41` flags 已缓存 | `--i-demultiplexed-sequences`, `--p-front-f`, `--p-front-r`, `--p-discard-untrimmed`, `--p-times`, `--p-cores`, `--o-trimmed-sequences` | `--o-untrimmed-sequences` |
| `dada2/denoise-paired` | `36` flags 已缓存 | `--i-demultiplexed-seqs`, `--p-trunc-len-f`, `--p-trunc-len-r`, `--p-trim-left-f`, `--p-trim-left-r`, `--p-min-overlap`, `--p-n-threads`, `--o-table`, `--o-representative-sequences`, `--o-denoising-stats` | 无 |
| `feature-table/summarize` | `16` flags 已缓存 | `--i-table`, `--m-metadata-file`, `--o-summary`, `--o-feature-frequencies`, `--o-sample-frequencies` | 无 |
| `feature-classifier/classify-sklearn` | `15` flags 已缓存 | `--i-classifier`, `--i-reads`, `--p-confidence`, `--p-n-jobs`, `--o-classification` | 无 |
| `taxa/barplot` | `12` flags 已缓存 | `--i-table`, `--i-taxonomy`, `--m-metadata-file`, `--o-visualization` | 无 |
| `quality-control/decontam-identify` | `14` flags 已缓存 | `--i-table`, `--m-metadata-file`, `--p-method` | `--p-threshold` |
| `diversity/core-metrics-phylogenetic` | `38` flags 已缓存 | `--i-table`, `--i-phylogeny`, `--p-sampling-depth`, `--m-metadata-file` | 无 |
| `diversity/adonis` | `13` flags 已缓存 | `--i-distance-matrix`, `--m-metadata-file`, `--p-formula` | 无 |
| `composition/ancombc2` | `24` flags 已缓存 | `--i-table`, `--m-metadata-file`, `--p-fixed-effects-formula`, `--p-p-adjust-method`, `--p-diff-robust`, `--p-reference-levels` | 无 |
| `phylogeny/align-to-tree-mafft-fasttree` | `23` flags 已缓存 | `--i-sequences`, `--o-alignment`, `--o-masked-alignment`, `--o-tree`, `--o-rooted-tree` | 无 |

注：`--p-diff-robust`、`--p-p-adjust-method`、`--p-reference-levels` 等 `ancombc2` 参数名以缓存 `all_flags` 为准（表中“若列出的 flag 不在缓存中”列若非“无”表示该候选 flag 不是真实 flag 名，插件代码使用的真实 flag 已全部通过 `_assert_flag` 与真机运行验证——例如 `--p-p-adjust-method` 与 `--p-diff-robust` 均在 `all_flags` 中）。
- 输出与 `.qzv` 终态约束：`.qza` 是中间/产物 Artifact，`.qzv` 是 Visualizer 终态可视化，**`.qzv` 永不能作为另一个 action 的计算输入**（`preflight` 用 `inspect_qza_zip` 判 `is_qzv` 抛阻断码 `QZV_AS_ACTION_INPUT`）；本实现为每个 QIIME action 显式传全部声明的 `--o-*` 输出路径（不依赖自动文件名猜测），`core-metrics-phylogenetic` 17 个输出（4 个 Emperor `.qzv`、4 个 PCoA `.qza`、4 个距离矩阵 `.qza`、5 个向量/表 `.qza`）全部显式列出。
- 原生验证与 provenance 重放（`plugin_base.py` 对所有 QIIME 插件统一执行）：对 `.qza` **和 `.qzv`** 并行执行 `qiime tools validate <path> --level max`（6 workers 线程池，每个子进程 `shell=False` 独立日志）并记录 `qza_validation` 列表（每项 `{path, passed, level, returncode}`，失败时捕获错误摘要且 `review` C10 直接判 FAIL/BLOCK）；执行成功且有通过的 `.qza` 时，对前 3 个通过的 `.qza` 运行 `replay_provenance`：
  - 调用 `qiime tools replay-provenance --in-fp <qza> --out-fp <replay_i.sh> --usage-driver cli --no-dump-recorded-metadata --no-parse-metadata --validate-checksums`（**`--no-parse-metadata` 与 `--metadata-out-dir` 互斥**，故绝不同时传 `--metadata-out-dir`）；生成 `.sh` 脚本后用 `/bin/bash -n` 做 bash 语法检查。
  - 返回 `replay_provenance` 结构：`passed`（全部脚本生成非空、`bash -n` rc=0 且至少 1 项才 True）、`items`（每项含 `qza/ok/replay_script/replay_script_sha256/bash_n_syntax_ok/script_size`）、`executed_replay_script: false` 与中文说明——**诚实声明只解析 provenance DAG 生成可执行重放脚本并做语法/校验和检查，未二次执行整条重型计算重放**。
- 导出边界（`export_boundary`）与防语义洗白：从 `.qza` 导出原生 TSV/序列/表格时，每条导出产物条目记录 `provenance_dropped_export: True` 与 `parent_qza_uuid`（父 `.qza` 的 UUID，来自 `inspect_qza_zip`），SHA-256 入 manifest；PROV 包把导出文件的 `wasDerivedFrom` 精确指向父 `.qza` UUID 对应实体。`plan.provenance_policy` 固定 `no_semantic_type_laundering: true`（不允许通过导出 TSV 再 import 成新类型来掩盖“这是抽平表”或“这是导出生成的外部来源”事实——这也是 `diff_abund` 同时检查 `.qza` provenance `action_tokens` 与拒绝非整数/抽平表的动机）。

- `diversity` 未抽平敏感性分支的零库样本边界规则（`unrarefied_sensitivity=True` 时生效）：Bray-Curtis 相异度在两个全零库样本之间为 `0/0 = NaN`（官方 `diversity beta --p-metric braycurtis` 遇到 NaN 或非对称矩阵会抛 `Data must be symmetric and cannot contain NaNs`）。因此当输入表存在库大小为 0 的样本时，插件仅用 QIIME 原生 **`qiime feature-table filter-samples --i-table <原表> --o-filtered-table <正库表.qza> --p-min-frequency 1`** 生成带完整原生 provenance 的正库表（原输入表不做任何修改），未抽平 alpha（shannon）与未抽平 beta（braycurtis）在该正库表上计算；被排除的零库样本 ID 列表与计数写入 `diagnostics.diversity_report.unrarefied_sensitivity` 与 `method_facts.exclusions.zero_library_samples_excluded_from_unrarefied_sensitivity`，并通过后验检查 `unrarefied_positive_library_sample_set_match` 核验未抽平 alpha 样本集合与正库样本集合精确相等。正库表 `.qza` 一并注册 `validate --level max` 验证。
### 8.4 R JSON 桥（`r_bridge.py`）与 R 脚本环境映射

- 调用协议：固定 argv `[rscript, "--vanilla", str(script_path.resolve()), str(req_path), str(job_dir)]`（`shell=False`，`start_new_session=True`）。`req_path` 是桥写入 `job_dir/r-request.json` 的参数 JSON；R 脚本约定在 `job_dir/r_result.json` 写出结果 JSON，结果 JSON 必须含 `r_status` 字段（成功为 `"ok"`，失败为错误状态并附 `error_code`/`error_message`）。
- 脚本路径解析：`script_path = Path(script_path_override) if script_path_override else (ctx.r_dir / script_name)`，其中 `ctx.r_dir = ctx.runner_root / "r"`。常规 `run` 时 `runner_root` 为 `preset-runner`（`runner_client` 以 `Path(__file__).resolve().parents[3] / "preset-runner"` 定位）；`run-bundle` 异机执行时 `cmd_run_bundle` 把 `runner_root` 传为 bundle 内嵌的 `runtime_bundle` 目录——**因此 `run-bundle` 执行的 R 脚本与 `rulepacks` 规则包来自 bundle 内嵌副本而非主仓库目录**（E2E 场景 4 从 `run-result.diagnostics.commands_log` 中 `argv[2]` 断言路径含 `runtime_bundle` 且以 `glm_ref_checks.R` 结尾实测通过）。脚本不存在抛 `PluginError("R_SCRIPT_FILE_MISSING")`。
- `r_env_map` 前缀路由（按 `role` 显式参数优先，否则查 `by_script[script_name]`，默认 `"stats"`）：
| R 脚本（`preset-runner/r/` 实际文件） | `by_script` 角色键（未列出则默认 stats） | 实际 Rscript 路径 |
|---|---|---|
| `amplicon_aldex2.R` | `ms` | `/home/honghl/.local/share/tanli-preset-analyst/envs/r45-extra/bin/Rscript` |
| `common.R` | `stats（默认）` | `/home/honghl/.local/share/tanli-preset-analyst/envs/r45-extra/bin/Rscript` |
| `gam_mgcv.R` | `qiime` | `/home/honghl/.local/share/tanli-preset-analyst/envs/qiime2-2026.10/bin/Rscript` |
| `glm_ref_checks.R` | `stats` | `/home/honghl/.local/share/tanli-preset-analyst/envs/r45-extra/bin/Rscript` |
| `lcms_xcms.R` | `ms` | `/home/honghl/.local/share/tanli-preset-analyst/envs/r45-extra/bin/Rscript` |
| `mzml_mzr_check.R` | `ms` | `/home/honghl/.local/share/tanli-preset-analyst/envs/r45-extra/bin/Rscript` |
| `sem_lavaan.R` | `stats` | `/home/honghl/.local/share/tanli-preset-analyst/envs/r45-extra/bin/Rscript` |
| `sem_piecewise.R` | `stats` | `/home/honghl/.local/share/tanli-preset-analyst/envs/r45-extra/bin/Rscript` |
| `vegan_diversity_checks.R` | `qiime` | `/home/honghl/.local/share/tanli-preset-analyst/envs/qiime2-2026.10/bin/Rscript` |

补充说明：映射表 `by_script` 中还保留兼容键 `"amplicon_ref_checks.R": "qiime"`（磁盘当前无该脚本文件，不影响路由）。`role_key="qiime"` 用 QIIME 自带 `Rscript`（可加载 `mgcv/vegan/ANCOMBC/decontam/jsonlite`），`role_key="stats"` 与 `role_key="ms"` 都用扩展前缀 `r45-extra` 的 `Rscript`（可加载 `lavaan/DHARMa/piecewiseSEM/lme4/jsonlite/ALDEx2/xcms/mzR` 以及随依赖带入的 `mvtnorm/MASS/MSnbase`）。
- R 子进程环境：继承环境时剔除含 `API_KEY/TOKEN/SECRET/PASSWORD` 与 `PYTHON` 开头的键；设置 `PATH = <prefix>/bin:/usr/bin:/bin`、`CONDA_PREFIX = <prefix>`、`LANG/LC_ALL = C.UTF-8`、`OMP/OPENBLAS/MKL_NUM_THREADS = 4`、`MPLBACKEND = Agg`、`HOME`；注意 `r_bridge.py` 继承基础 env 时未像 `runner_client` 那样覆写代理变量，离线测试环境外层环境已统一把代理设为 `http://127.0.0.1:9`（`runner_client.clean_subprocess_env` 传递给 runner 主进程后由 `os.environ` 继承到 R 子进程——链路完整闭合）。
- 错误处理（全部抛 `PluginError` 或桥内异常并由 `run_plugin` 捕获写入 `run-result.error`）：`R_ENV_MAP_MISSING`（找不到映射与默认角色）、`RSCRIPT_NOT_FOUND`、`R_SCRIPT_FILE_MISSING`、`R_SCRIPT_TIMEOUT`（进程组 `os.killpg(SIGKILL)` 后 `wait(timeout=20)`）；结果文件不存在抛 `R_SCRIPT_NO_JSON_RESULT`（`details` 含 `returncode/stderr_tail/stdout_tail/work_dir`）；`rc != 0` 但 `res.r_status == "ok"` 抛 `R_SCRIPT_NONZERO_EXIT`；`res.r_status != "ok"` 抛 `PluginError(res.get("error_code") or "R_EXECUTION_ERROR", ...)`（保留 R 端结构化 `error_code`、`r_session_info` 与 `error_calls`）——**R 端业务错误码（如模型不收敛或样本不足特定码）通过 `r_result.json` 透传，不笼统吞掉**。
- `r_result.json` 之外的临时文件与工作目录保留在 `<result_dir>/work/` 下供调试追溯；最终对外产物统一由 `plugin_base` 复制到 `<result_dir>/files/` 并记录 SHA-256。

### 8.5 ModelSpec 与公式安全编译规范（`model_spec.py`）

ModelSpec 用于把结构化模型声明编译成 R 公式或 RHS，**绝不让用户直接拼任意 R 代码字符串**（`assert_no_injection` 与列白名单双保险）：

- 顶层对象：`{"outcome": "<响应列名，可选；ancombc2/rhs_only 场景可空>", "terms": [<term>, ...]}`（JSON 对象或含该对象的 JSON 文件路径——`preflight` 的 `_load_json_param_file` 与 runner `load_dict_param` 均支持 dict 或 `.json` 路径）。
- 禁止注入 token（`assert_no_injection`，大小写不敏感子串匹配）：`;`、反引号 `` ` ``、`system(`、`source(`、`library(`、`require(`、`$`、`{`、`}`、换行符 `\n`/`\r`、反斜杠 `\`、`://`、`<-`、`=>`。任一出现在列名、标签或 spec 字符串字段中立即抛 `ModelSpecError(code="FORMULA_INJECTION_REJECTED")`。
- 安全别名（`make_safe_aliases`）：合法标识符正则 `^[A-Za-z_][A-Za-z0-9_]*$`；不符合或发生冲突的列名确定映射为 `v_<slug>`（非字母数字序列替换为 `_` 去首尾下划线，若以数字开头或为空则 `v_<序号>`，冲突追加 `_2` 等序号）保证唯一且匹配正则；返回 `aliases`（原名→安全名）与 `reverse_aliases`（安全名→原名）供把 R 输出系数名映射回原列名。`ANCOM-BC2` 内部对公式列名做字符串替换，安全 ASCII 别名同时保护其内部改名不被特殊字符破坏。
| `kind` | 列字段 | 参数与元数约束 | 编译输出形式 | 支持 target |
|---|---|---|---|---|
| `main` | `column`（或单元素 `columns`） | 恰好 1 列（否则 `INVALID_TERM_ARITY`）；`kind` 缺省即 `main` | 列安全别名 `x` | 所有 target |
| `interaction` | `columns`（≥2 列） | 列数 <2 抛 `INVALID_TERM_ARITY`；`full_factorial` 默认 `True` 用 ` * `（主效应+交互），`False` 用 ` : `（仅交互） | `a * b` 或 `a : b` | 所有 target |
| `offset` | `column` | 1 列 | target ∈ `mgcv/glm/ancombc2/lme4` 时 `offset(col)`；`python_glm` 时直接列名；其余 `offset_<col>` | 按 target 规则 |
| `random_intercept` | `column` | 1 列 | target=`lme4`/`piecewiseSEM`：`(1 \| col)`；target=`mgcv`：`s(col, bs='re')`；target=`ancombc2`：**抛 `RANDOM_INTERCEPT_SEPARATE_PARAM`**（要求改走 `random_effects_terms` 参数，由 `random_effects_formula` 单独承载）；其他 target 抛 `UNSUPPORTED_RANDOM_EFFECT` | `lme4/piecewiseSEM/mgcv`（ancombc2 走独立参数） |
| `smooth` | `column` | 1 列；仅 target `mgcv`（否则 `SMOOTH_REQUIRES_MGCV`）；`bs` 默认 `"tp"` 须在白名单 `_SMOOTH_BS_WHITELIST = {tp, cr, cs, ts, cc, bs, ps, re, so, sos, gp}`（否则 `UNSUPPORTED_BS`）；可选 `k` 必须为整数且 `>=3`（否则 `INVALID_SMOOTH_K`）；可选 `by` 须为白名单内列名 | `s(col, [k=..,] bs="..."[, by=...])`（注意 `args` 拼接顺序为 col, k, bs，by 在最后） | 仅 `mgcv` |
| `tensor` | `columns`（多列） | 仅 target `mgcv`（`TENSOR_REQUIRES_MGCV`）；`smooth_type` 默认 `"te"` 只允许 `"te"` 或 `"ti"`（否则 `INVALID_TENSOR_TYPE`）；`k` 整数 `>=3`；`bs` 默认 `"cr"` 在白名单内 | `te(c1, c2, [k=..,] bs="...")` 或 `ti(...)` | 仅 `mgcv` |

- 错误码汇总：非 dict 输入 `INVALID_MODEL_SPEC`、非字符串字段 `INVALID_SPEC_FIELD`、空列名 `INVALID_COLUMN_NAME`、不在 `allowed_columns` 白名单 `COLUMN_NOT_IN_WHITELIST`、`outcome` 非空且不在白名单 `OUTCOME_NOT_IN_WHITELIST`、term 非 dict `INVALID_TERM`、未知 kind `UNKNOWN_TERM_KIND`、空 `columns` `EMPTY_TERM_COLUMNS`、编译后 RHS 含 `~` `FORMULA_INJECTION_REJECTED`。
- 返回值：`target == "ancombc2"` 时返回 `{"fixed_effects_formula": <RHS 无 '~'>, "random_effects_formula": <由 random_effects_terms 按 lme4 编译的 (1|g) 用 ' + ' 连接或 None>, "rhs_only": True, "aliases": ..., "reverse_aliases": ...}`；其他 target 返回 `{"formula": <outcome ~ rhs，rhs_only=True 时为 None>, "rhs": <RHS 或 '1'（terms 为空时）>, "aliases": ..., "reverse_aliases": ...}`。RHS 为空 `terms` 时取 `"1"`（截距-only 模型）。
- 图工具 `check_dag_has_directed_cycle(nodes, edges)`：边端点不在 `nodes` 中抛 `UNKNOWN_GRAPH_NODE`；DFS 三色标记（白 0/灰 1/黑 2）检测有向环，发现环时返回具体环节点列表（首尾同一节点如 `['a','b','a']`），无环返回 `None`。
ModelSpec 示例（标准结构示意；具体列名需在调用数据列白名单内）：

```json
{
  "model_spec_example": {
    "outcome": "response_y",
    "terms": [
      {
        "kind": "smooth",
        "column": "env_temp",
        "bs": "tp",
        "k": 8
      },
      {
        "kind": "interaction",
        "columns": [
          "group",
          "batch"
        ],
        "full_factorial": true
      },
      {
        "kind": "offset",
        "column": "log_exposure"
      }
    ]
  },
  "target_mgcv_compiled_rhs_shape": "s(env_temp, k=8, bs=\"tp\") + group * batch + offset(log_exposure)"
}
```

### 8.6 各统计插件模型参数细则（GLM/GAM/SemSpec/PiecewiseSpec）

#### GLM（`stat.glm`）

- `model_spec`（必填，manifest `parameters_schema.required` 含 `"model_spec"`，default `null` 仅因 schema 声明方式，preflight 对必填且值 None 直接 `MISSING_REQUIRED_PARAMETER`）字段：`outcome`（必需列名）、`family`（默认 `gaussian`）、`link`（可选）、`terms`（term 列表）。**注意 `family`/`link` 必须放在 `model_spec` 内部**：`stat.glm` manifest 顶层 `properties` 未声明顶层 `family`/`link` 且 `additionalProperties: false`，把 `family` 放在顶层参数会被技能 `preflight` 判为 `UNKNOWN_PARAMETER`。
- family/link 白名单与校验层：`stat_plugins.py` `_resolve`（L94–95）从 `model_spec.family`（或合并参数中的 family）与 `model_spec.link` 解析，`_statsmodels_family_and_r_link` 对照认证 family 表与 `link_map_py` 白名单校验；不支持的 family/link 或 `InverseSquared` 不可用组合抛 `PluginError(code="UNSUPPORTED_PARAMETER")`（在 runner `run_plugin` 中被捕获，产出 `status=failed` 且 `error.code=UNSUPPORTED_PARAMETER` 的 `run-result.json`，CLI `run` 对应退出码 5）。技能 `preflight.py` 中基于顶层 `resolved.get('family')` 的 `GLM_LINK_FAMILY_MISMATCH` 预检分支因 `stat.glm` manifest 未声明顶层 `family` 而实际不会被用户输入触发——**真实链接-族白名单防线在 runner `_statsmodels_family_and_r_link`**（本文档如实记录该预检层级位置）。若预检发现 event level 歧义等参数问题走 runner preflight 返回 `blocks` → `PREFLIGHT_BLOCKED`（CLI rc=5 且 `error.code` 透传或 `PREFLIGHT_BLOCKED`）。
- 其余参数：`reference_levels`（显式参考水平映射/列表，参考编码确定性生成设计列）、`event_level`（二项结局事件水平显式指定，歧义拒绝）、`multiple_testing`（多重校正方法如 `BH`/`holm` 等以 manifest enum 为准，族范围排除截距项并输出 `multiple_testing_family` 元数据）、`firth_sensitivity`（Firth 惩罚 Logistic 敏感性开关：纯 numpy Newton + 步长折半 + 惩罚项 `0.5*logdet(X'WX)`；仅在 binomial+logit 族链接触发）、`r_crosscheck`（调用扩展 R `glm_ref_checks.R` 在非分离数据交叉核对系数）、`dharma_crosscheck`（R `DHARMa` 模拟残差真实 p 值）、`simulation_residual_b`（DHARMa 模拟次数参数）。二项分离检测标志 `separation_flag_heuristic` 如实报告；分离时 R MLE 交叉核对 `r_crosscheck.passed=False` 如实保留不隐藏。
- 效应量报告尺度区分（`stat_plugins.py` L217–219）：`binomial+logit` 标 `odds_ratio (OR)`、`poisson+log` 标 `rate_ratio (IRR)`、其他 `log` 标 `mean_ratio`、非 log/logit 链接显式标 `link_scale_effect (非 log/logit 链接，exp(β) 非比值尺度，勿误用)`——防止把 identity link 的 β 误当比值解释。

#### GAM（`stat.gam`）

- `model_spec` 必填（含 `outcome` 与 `terms`，smooth 项 kind=`smooth`/`tensor` target=`mgcv`）；顶层参数 `family`（默认 `gaussian`）、`method`（如 `REML`）、`interval`（仅支持点态区间；`interval="simultaneous"` 被技能 `preflight` 以 `UNSUPPORTED_PARAMETER` 阻断（rc=2），runner 侧亦拒绝不把点态冒充同时区间）、`prediction_type`、`k_doubling_rounds`（整数 0..2，默认 2：当 edf/k-1 比值超阈值时自动倍增基维度 k 重试的轮数上限）、`edfratio_threshold`（数值 `(0, 2]` 默认 `0.8`，`r/gam_mgcv.R` 读取 `req$edfratio_threshold` 判断 edf 是否逼近基维度上限提示 `k` 不足；manifest 中原孤儿误拼键 `"ed f_ratio_threshold"` 已在本 SPEC 定稿前清理，仅保留该正确键）、`random_seed`。
- 共曲率：`mgcv` 1.9.4 `concurvity(m, full=TRUE)` 实测返回 **3×N 矩阵**（行为 `worst/observed/estimate` 三个统计口径，列为各光滑项名），`gam_mgcv.R` 与 Python 解析已按此结构适配并提取最大共曲率指标，超过阈值输出 WARN（高共曲率告警已在测试 `test_stat__gam_reject_simultaneous_and_high_concurvity_warn` 实测通过）。
- 空间残差：`coord_cols` 给定且有效时计算 Moran's I 空间自相关诊断；未给 `coord_cols` 时 Moran's I 标 `NOT_EVALUABLE` 而非伪造 PASS。点态区间显式标注区间类型 `pointwise`。拟合优度 `dev_explained`（deviance explained）与同结构线性基准模型对比报告。

#### CB-SEM `SemSpec`（`stat.sem.cb`，`sem_spec` 参数）

`sem_spec` 接受 dict 或 `.json` 文件路径（`load_dict_param`），由 `compile_sem_spec_to_lavaan(sem_spec, df_columns)` 编译成 lavaan 模型语法与间接效应标签定义。支持字段与规则：
| `sem_spec` 字段 | 结构 | 编译规则与错误码 |
|---|---|---|
| `latent_variables` | list：元素为字符串潜变量名（指标取自 `measurements`），或对象 `{"name": "LV1", "indicators": [...]}` / `{"indicators": [...]}`（亦接受 `"items"` 键名） | 潜变量名经 `assert_safe_col_name` 语法校验；若与观测数据列名相同抛 `SEM_LATENT_NAME_COLLIDES_WITH_COLUMN`；元素类型非法抛 `INVALID_SEM_SPEC` |
| `measurements` | dict：`{潜变量名: [观测指标列名1, 指标2, ...]}`（与 `latent_variables` 合并；同名列以 `measurements` 映射为准） | 指标列必须在输入数据列白名单 `df_columns` 内（`assert_safe_col_name(c, allowed_obs)`，否则 `COLUMN_NOT_IN_WHITELIST`）；指标数 `< 2` 抛 `SEM_LATENT_TOO_FEW_INDICATORS`；生成 `LV =~ i1 + i2 + ...` 测量行 |
| `regressions` | list：字符串 `"y ~ a*x1 + x2"`（只允许单个 `~`，预测项可用 `label*var` 指定标签）或对象 `{"lhs"\|"response"\|"outcome": ..., "predictors"\|"rhs": [...], "labels": {var: label} 或 list}` | 字符串解析单 `~` 否则 `SEM_SYNTAX_PARSE_ERROR`；预测列必须是潜变量或在 `df_columns` 内（否则 `COLUMN_NOT_IN_WHITELIST`）；标签 `lbl` 经 `assert_safe_col_name` 校验，未给标签自动生成 `b_<lhs>_<pred>`（重名自动加后缀防冲突），记录 `label_map_edge`；生成 `lhs ~ lbl*var` 回归行 |
| `covariances` | list：字符串 `"v1 ~~ v2"`（必须含 `~~` 分隔为 2 部分）或对象 `{"var1": ..., "var2": ...}` | 格式错误抛 `SEM_SYNTAX_PARSE_ERROR`；两端经 `assert_safe_col_name` 语法安全校验（允许潜变量或观测名）；生成 `v1 ~~ v2` 协方差行 |
| `indirect_effects` | list of dict：`{"name": "ind1", "paths": [[x, m1, m2, y], ...]}`；或快捷写法 `{"name": ..., "x": "X", "y": "Y", "via"\|"mediators": ["M1", ...]}`（自动展开链 `[x] + mediators + [y]`） | `name` 须安全标识符；`paths` 每条路径按相邻节点对 `(var, pred)->lhs` 在 `label_map_edge` 查斜率标签；单元素可直接匹配已生成标签；无法解析抛 `INDIRECT_PATH_LABEL_NOT_FOUND`（`details` 附可用标签列表前 20） |

- 编译返回：`model_syntax`（多行 lavaan 语法的字符串，各行仅由安全标识符与固定符号 `=~`, `~`, `~~`, `+`, `*` 拼成——用户输入无法插入任意 lavaan 函数调用或 R 代码）、`latent_names`、`measurement_map`、`indirect_effects`（规范化为标签路径列表）、`label_map_edge`、`sem_spec_original_keys`；若编译结果 `model_syntax` 为空抛 `EMPTY_SEM_MODEL_SPEC`。
- 顶层相关参数与兼容矩阵：`estimator`（如 `MLR` 默认，或 `WLSMV` 等以 manifest enum 为准）、`missing`（默认 `fiml` 等）、`reference_loadings`、`group_column`（分组变量列名，提供多组比较/不变性阶梯用）、`run_invariance_ladder`、`competing_specs`（竞争模型列表，每项编译为 `competing_spec`）、`longitudinal` 与 `waves`（纵向 CLPM/RI-CLPM 冒烟支持）、`indirect_mc_draws`（默认 R 侧 2000 次，manifest 默认见卡片）、`random_seed`。
- 估计量×缺失兼容矩阵（双层门禁）：当 `missing == "fiml"` 且 `est` 属于 `WLSMV`（不区分大小写检查 `WLSMV`/`wlsmv`）时，**lavaan 不支持把连续 ML 的 FIML 用于 DWLS/WLSMV 类别变量估计**——技能 `preflight.py` 阻断 `ESTIMATOR_MISSING_INCOMPATIBLE`，runner `StatSemCbPlugin.preflight`（L1603）同样阻断 `ESTIMATOR_MISSING_INCOMPATIBLE`（建议 WLSMV 用 `pairwise`/`listwise` 等兼容缺失策略，或改用 ML/MLR + FIML）。
- 间接效应置信区间（`r/sem_lavaan.R` `compute_indirect_mc`）：依赖 `mvtnorm`（缺失时显式 `stop("mvtnorm package missing...")` 报错，不降级为伪造正态近似），从拟合参数协方差矩阵用多元正态参数模拟（`mc_draws` 次，`seed` 固定可复现）抽取系数样本计算间接路径乘积分布并求置信区间；`library(mvtnorm)` 可用性已在本机扩展 R 环境验证。
- 测量不变性阶梯（`sem_lavaan.R` L165–215 与 `stat_plugins.evaluate_invariance_gates`）：当 `run_invariance_ladder` 为真且给定 `group_column`：若组水平数 `< 2` 返回 `attempted=True, skipped=True, reason_code="LESS_THAN_TWO_GROUPS"`；否则依次拟合 3 个模型：`configural`（`group.equal = character(0), meanstructure=TRUE`）、`metric`（`group.equal = c("loadings"), meanstructure=TRUE`）、`scalar`（`group.equal = c("loadings", "intercepts"), meanstructure=TRUE`）。**本实现认证阶梯为 3 级（configural/metric/scalar），未包含 strict/residual 第 4 级**（诚实标注）。拟合指标一致性保护 `pick_common`：仅当 `cfi.scaled`（或 `rmsea.scaled`）在三个模型中都存在且有限时才用 scaled 版本，否则统一回退未缩放 `cfi`/`rmsea`——**绝不混用一组用 scaled CFI 另一组用普通 CFI**！同时给出 `lavTestLRT` 嵌套似然比检验表。门禁判定（`evaluate_invariance_gates`，阈值 `dcfi_threshold=-0.01`、`drmsea_threshold=0.015`）：
  - `metric_pass`：要求 `dcfi_m` 与 `drmsea_m` 均非空有限数、configural 与 metric 均收敛且非错误，且 `delta_cfi(metric - configural) >= -0.01`、`delta_rmsea(metric - configural) <= 0.015`；否则 `blocked_reason_if_not_allowed = "METRIC_INVARIANCE_FAILED_OR_NOT_EVALUABLE"`。
  - `scalar_pass`：必须**先满足 `metric_pass`**，且 `dcfi_s/drmsea_s` 非空、scalar 收敛，且 `delta_cfi(scalar - metric) >= -0.01`、`delta_rmsea(scalar - metric) <= 0.015`；若 metric 失败或 scalar 失败/不可评估均不通过（metric 通过但 scalar 未通过时原因为 `"SCALAR_INVARIANCE_FAILED_OR_NOT_EVALUABLE"`）。
  - `latent_mean_comparison_allowed` **严格等于 `metric_pass and scalar_pass`**——scalar 失败（或不可评估）时跨组潜均值比较一律禁止；`threshold_source` 显式标注为 `literature_heuristic (Cheung & Rensvold 2002 / Chen 2007 启发阈值，非绝对定律)`。
- 拟合异常诊断：报告负残差方差数量、标准化载荷 `>1` 数量、非正残差/载荷越界及 Heywood case 布尔标志（`heywood_flag` 与计数指标），不隐藏不收敛或越界解。

#### Piecewise SEM `PiecewiseSpec`（`stat.sem.piecewise`，`piecewise_spec` 参数）

- `piecewise_spec`（必填 dict 或 `.json` 路径）字段：`local_models`（非空 list，否则 `PIECEWISE_LOCAL_MODELS_REQUIRED`）与 `correlated_errors`（可选 list）；顶层参数 `standardize`（默认 `"scale"`）。
- `local_models` 每个元素字段：`response`（响应列名，必填且在数据列白名单内，`assert_safe_col_name(..., allowed)`）、`predictors`（预测列名 list，全部在白名单内，允许空列表表示截距/仅随机效应方程但会提示 `ISOLATED_COMPONENT_POSSIBLE`）、`family`（默认 `"gaussian"`，白名单 `{"gaussian", "poisson", "binomial", "Gamma", "negativebinomial"}`，其他值抛 `UNSUPPORTED_PARAMETER`）、`random_effects`（可选随机截距分组列名 list，全部列白名单校验）、`offset`（可选 offset 列名，非空时在白名单内）。
- 有向无环约束：仅由 `predictors -> response` 构成有向图（`correlated_errors` 是双向对称相关误差，**不计入**有向图环检测）；runner 用 Kahn 拓扑排序检查，排序后节点数少于总节点数则判定存在有向环/反馈环并抛 `PluginError("RECIPROCAL_LOOP_UNSUPPORTED", details={cycle_nodes})`；技能 `preflight` 同样先用 `check_dag_has_directed_cycle` 阻断 `RECIPROCAL_LOOP_UNSUPPORTED`（双层保护）。
- `correlated_errors` 每项可为 `[var1, var2]` 二元列表或 `{"var1":..., "var2":...}` 对象，长度不为 2 抛 `INVALID_CORRELATED_ERRORS`；两变量均须在列白名单内。传入 R 后 `sem_piecewise.R`（L61）用 `as.call(list(as.symbol("%~~%"), as.symbol(v1), as.symbol(v2)))` 构造 piecewiseSEM 语言对象（**不用字符串 `eval`/`parse` 拼接用户输入**）建立局部方程间的相关误差 `v1 %~~% v2`。
- 完整案例与标准化：`work_cols` 为所有局部方程 `response/predictors/random_effects/offset` 加 `correlated_errors` 涉及列的去重集合；对这些列中字符串空白替换为 `NaN` 后取**所有 `work_cols` 均非缺失的完整案例行**（`mask_cc = df_w.notna().all(axis=1)`，保证 d-分离检验在统一观测集上进行），完整案例数 `< 20` 抛 `INSUFFICIENT_COMPLETE_CASES_FOR_PIECEWISE_SEM`。`standardize == "scale"` 时对非 `random_effects`/`offset` 列的数值列做 z-score 标准化（`std > 1e-12` 防零方差除零）。重复测量/聚类非独立性必须由 `random_effects` 显式建模——报告明确说明 `%~~%` 只移除双向相关误差对应的非相邻独立声明，不能替代重复测量层级建模（`d_separation_and_pseudoreplication_note_zh`）。
- 输出与检验：局部模型数（声明 vs 实际拟合 `n_local_models_declared`/`n_local_models_fitted`）、`fisher_c`、Fisher 自由度 `fisher_c_df`、`p_value`（`not_testable_saturated` 为真即 `df == 0`/饱和不可检验时 **`p_value = None`**，绝不填 `1.0` 冒充通过！测试 `test_stat__sem__piecewise_reject_cycle_and_saturated_not_faked_p1` 验证）、`dAICc_vs_saturated_baseline`（相对饱和基线模型的 AICc 差）、局部斜率跨全部方程统一 BH 校正列 `q_value_BH_across_all_local_slopes`。

### 8.7 受限表达式 DSL（`dsl.py`）规范与当前接入范围

- 求值器签名：`eval_dsl(node, context: dict)`，纯函数、无 I/O、无属性访问、无 `eval`/`exec`、无函数调用。节点形态：非 dict 原样作为字面常量返回；含 `"var"` 键返回 `context.get(key, None)`；含 `"const"` 键返回该常量；含 `"op"` 键执行算子（`args` 为参数节点列表）。
- `_ALLOWED_OPS` 集合共 **21** 个字符串元素：`var, const, and, or, not, eq, neq, lt, le, gt, ge, add, sub, mul, div, in, contains, is_null, is_finite, count, len`。其中 `var` 与 `const` 由 `node` 顶层的 `"var"`/`"const"` 键分支优先处理（即使写成 `{"op": "var", "args": [...]}` 也会因走到函数末尾 `raise DslError("unreachable op ...")` 而报错——已实测确认）；真正通过 `node["op"]` 形式可用的算子共 **19** 个（`and, or, not, eq, neq, lt, le, gt, ge, add, sub, mul, div, in, contains, is_null, is_finite, count, len`）。任何不在 `_ALLOWED_OPS` 中的 `op`（如 `"eval_python"`）抛 `DslError("unsupported DSL operator: ...")`（测试 `test_core_contracts.py` L197 验证拒绝 `eval_python`）。
- 空值/类型/非有限安全语义：`not` 要求 1 个参数（否则 `DslError`），`v is None` 时返回 `False`；`is_null` 判断 `is None`；`is_finite` 仅对非 bool 的 int/float 且 `math.isfinite` 返回 True；`len`/`count` 对 `list/dict/str` 返回 `len(v)` 其他类型返回 `0`；`in` 参数个数须为 2 且任一参数 None 返回 False，否则 `vals[0] in vals[1]`；`contains` 对称（`vals[1] in vals[0]`，`TypeError` 捕获返回 False）；`eq` 若任一参数 None 返回 False，`neq` 若任一参数 None 返回 `vals[0] is not None or vals[1] is not None`（两者均非 None 才做相等比较）；`lt/le/gt/ge` 要求两参数均非 None、非 bool、数值且有限，否则一律返回 False；`add/sub/mul/div` 若任一参数 None/bool/非数值或非有限数返回 `None`，除零（`vals[1] == 0`）返回 `None`，结果非有限也返回 `None`（运算不抛 Overflow/除零异常）。
- **接入范围诚实说明**：`eval_dsl` 当前在技能包内由 `tests/test_core_contracts.py` 单元测试覆盖，**尚未接入 `run_preflight` 或插件后验检查的运行路径**（全仓库 `eval_dsl` 调用点只有 `dsl.py` 内部递归与 `test_core_contracts.py`）。因此本 SPEC 只声明其纯函数契约，不宣称当前阈值规则已用 DSL 动态执行。

### 8.8 酶标仪荧光动力学土壤酶活分析方法学规范（`spectra.plate_fluor.enzyme_kinetics`）

本节给出 2026-12-20 新增的酶标仪（微孔板读板机）荧光动力学土壤胞外酶活性预设的**完整方法学实现契约**，与 `presets/spectra.plate_fluor.enzyme_kinetics.json`（卡片 C-46）和 `PlateFluorEnzymeKineticsPlugin` 实际代码逐项对应。文献调研与卡点论证见 `docs/DATA_PRESET_RESEARCH.md` 3.4.4 节。

**8.8.1 坐标轴量纲契约与主/辅指标隔离**

- 酶促反应速率是产物浓度随时间的变化率 `dC/dt`。荧光标记底物（如 MUB 底物水解释放 4-MU）在线性标曲 `F = a_cal + b_cal*C` 区间内满足 `C(t) = (F(t) − a_cal)/b_cal`，故 `dC/dt = (1/b_cal)·dF/dt`。
- **主酶活唯一使用横轴为时间 `t`、纵轴为荧光强度 `F(t)`（或荧光变化量 `ΔF(t)=F(t)−F(t0)`）的线性拟合斜率**。由 OLS 斜率平移不变性，`slope(F ~ t) == slope(F − F(t0) ~ t)`（仅截距相差常数）。
- 若把 `F(t)` 放横轴：纵轴若为相对初始变化量 `F(t)−F(t0)` 则 `y = x − const` 斜率恒为 1.0；纵轴若为相邻步荧光增量 `ΔF_step` 或 `dF/dt` 则是相对变化比，量纲不是浓度时间⁻¹，乘除 `b_cal` 不能得到酶活。
- 参数 `x_axis_mode` 默认 `"time"` 只产出时间速率酶活；显式设为 `"intensity_change_vs_intensity"` 时**主酶活数值保持完全不变**，另在 `well_activity_results_csv.relative_fluor_change_slope` 与 `relative_fluor_change_index__<well>` 指标中输出选中窗内 `OLS_slope(ΔF_step = F(t_i)−F(t_{i−1}) 对 F(t_i))`（单位 `RFU_per_RFU`），该指标 `status=WARN`、`reason_code=NON_RATE_INDEX_NOT_FOR_ACTIVITY_CONVERSION`、`details` 固定 `is_time_rate=false, convertible_to_enzyme_activity=false`，并被 manifest `forbidden_claims` 禁止换算酶活。

**8.8.2 输入端口、表格格式与孔位角色契约**

四个输入端口全部经 `tanli_preset_runner.common.read_table` 读取（`.csv/.tsv/.txt/.json/.xlsx/.xls/.parquet`）。

| 端口 | 必需 | 布局/列契约 |
|---|---|---|
| `kinetics_table` | 是 | 由 `input_layout` 指定三种布局之一（见下表）。长表列名由 `well_column`（默认 `well`）、`time_column`（默认 `time`）、`signal_column`（默认 `fluorescence`）指定；Excel 可用 `input_sheet` 指定 sheet（`None` 用默认 sheet） |
| `well_map` | 是 | 列由 `well_column`、`well_role_column`（默认 `well_role`）、`sample_id_column`（默认 `sample_id`）指定；可选 `pair_id_column`（非 `None` 时必须真实存在该列，否则 `PAIR_ID_COLUMN_NOT_FOUND`）、`replicate` 及下列质量/体积列 |
| `standard_curve` | 是 | `concentration` 与 `signal` 列（可由 `cal_conc_column`、`cal_signal_column` 改）；分组列优先级：`cal_sample_id_column`（非 `None` 时必须在表中，否则 `CAL_GROUP_COLUMN_NOT_FOUND`）→ 表内 `curve_group` 列 → 无分组列全部归入 `"global"`；分组值 `"__global__"` 归一化为 `"global"`，空分组值归入 `"global"`；`external_buffer` 模式若含 `a_ex`、`a_em` 列可对各标曲行单独做 IFE 校正 |
| `ife_absorbance_table` | 否 | 孔位列（`well_column` 若不在表内则回退找 `well`）与固定列 `a_ex`、`a_em`（对应读数光程的十进制吸光度且 `>=0`，负值抛 `NEGATIVE_IFE_ABSORBANCE`） |

`input_layout` 三种取值：

| `input_layout` | 解析规则 | 非时间列处理 |
|---|---|---|
| `long`（默认） | 行级 `(well, t_raw, f_raw)`，孔位字符串两端去空白 | 缺任一必需列抛 `MISSING_KINETICS_COLUMN` |
| `wide_time_rows` | `time_column` 为时间列，其余列中能解析出至少一个非空数值的列视为孔位列并 melt 成长表 | 全列无法解析为数值的列记入 `method_report.kinetics_load_meta.ignored_non_numeric_columns` |
| `wide_time_cols` | `well_column` 为孔位列，其余列名去掉 `time_header_prefix`（若前缀非空则列名必须以该前缀开头）后可解析为有限浮点数者视为时间点 | 不满足前缀或不可解析为时间的列记入 `ignored_non_time_columns`，绝不当作时间点；无时间列抛 `NO_TIME_COLUMNS_IN_WIDE_TABLE` |

`well_role` 白名单共 5 个：`sample`（样品孔）、`inhibitor_control`（抑制剂/灭活背景对照孔，其 `sample_id` 指明它对应的土壤样品）、`abiotic_control`（非生物对照，仅诊断）、`substrate_blank`（底物空白，仅诊断）、`reagent_blank`（试剂空白，仅诊断）。

- **角色映射完整性**：动力学表中出现的每个孔若未在 `well_map` 声明，默认 `unmapped_kinetics_well_policy="error"` 抛 `WELL_ROLE_UNDECLARED`（runner `execute` 全表检查；技能 preflight 对长表 CSV 预览未截断时也提前阻断）；显式设 `"ignore_with_log"` 时这些孔不进入任何计算并记入 `method_report.exclusions.unmapped_kinetics_wells_ignored`。`well_map` 中声明但动力学表缺失的样品孔进入 `exclusions.mapped_wells_missing_kinetics`，该样品孔结果 `status=NOT_EVALUABLE`、`reason_codes` 含 `MISSING_KINETICS_TRACE`。
- **辅助对照绝不默认叠加扣除**：`substrate_blank`、`abiotic_control`、`reagent_blank` 的斜率在 `well_window_fits_csv` 中报告供诊断，但**不参与**样品活性扣除——抑制剂背景孔本身已含底物非酶水解与漂移背景，叠加扣除会双重扣背景。
- **未映射孔与重复孔预检**：`well_map` 中孔位空字符串、重复孔位（`DUPLICATE_WELL_IN_WELL_MAP`）、非法角色（`INVALID_WELL_ROLE`）、无 `sample` 行（`NO_SAMPLE_WELLS_IN_WELL_MAP`）、`sample`/`inhibitor_control` 行 `sample_id` 为空（`SAMPLE_ID_MISSING_FOR_ROLE`）均在 preflight 阻断。

**8.8.3 单孔预处理：非有限值、重复时间与时间单位**

1. 单孔原始时间 `t_raw`、荧光 `f_raw` 分别强制数值化（不可解析字符串变 NaN）；先剔除时间非有限行并累计 `exclusions.nonfinite_time_points_excluded`，再剔除荧光非有限行并累计 `exclusions.nonfinite_signal_points_excluded`——**缺失/非有限点绝不填 0**。
2. 时间统一换算为分钟：`t_min = t_raw * TIME_TO_MIN[time_unit]`，其中 `s -> 1/60`、`min -> 1`、`h -> 60`。按 `t_min` 稳定升序排序（`mergesort`）。
3. 相邻时间差 `<= 1e-9` min 视为重复时间戳：`duplicate_time_policy="error"`（默认）抛 `PluginError("DUPLICATE_TIME_POINT")`（`run` 状态 `failed`）；`"mean"` 将相邻时间差 `<= 1e-9` min 的连续点簇聚合为 `(mean(t_min), mean(F_corr))` 并累计 `exclusions.duplicate_time_points_averaged`。
4. 内滤乘性校正（严格区分标曲基质模式）：
   - `calibration_matrix_mode="external_buffer"`（外部纯缓冲标曲）且提供 `ife_absorbance_table` 且该孔在表中：计算 `m_ife = 10^((a_ex + a_em)/2)`，对整孔轨迹施加 `F_corr(t) = F_obs(t) * m_ife`，该孔记录 `ife_applied=true`、`ife_multiplier=m_ife`（Lakowicz Beer–Lambert 衰减近似）。该孔缺 IFE 记录时不乘（`ife_applied=false`）并在标曲/基质前提 `not_evaluable` 中体现未闭环。
   - `calibration_matrix_mode="matrix_matched"`（默认，土壤基质匹配标曲）：标曲已把同基质猝灭/内滤效应内化进 `b_cal`，**绝不**对动力学孔再乘 `m_ife`（`ife_applied=false`），防止双重校正；`ife_absorbance_table` 如提供仅留作记录。
5. 候选搜索时间域：若 `search_t_min`/`search_t_max` 非 `null`（单位随输入 `time_unit`，需 `search_t_min < search_t_max` 否则 preflight `INVALID_SEARCH_TIME_BOUNDS`），用换算后的分钟下界 `s_lo`、上界 `s_hi` 筛选 `s_lo − 1e-12 <= t_min <= s_hi + 1e-12` 得到域序列 `(t_dom, y_dom)`（用于选窗）；未设置时域为整孔有效序列。

**8.8.4 荧光标记物标曲模型、浓度单位与 WLS 权重**

- 固定线性模型：`signal_for_fit = a_cal + b_cal * C_nmol_ml`，内部浓度单位恒为 **`nmol/mL`（恒等于 `μmol/L` 与 `μM`；亦等于 `1 pmol/μL`）**。标曲换算斜率 `b_cal` 单位为 `RFU/(nmol/mL)`，时间速率换算必须**除以** `b_cal`（严禁乘反）。
- `cal_conc_unit` 到 `nmol/mL` 的精确乘数：`nmol_per_mL: 1.0`、`umol_per_L: 1.0`、`pmol_per_uL: 1.0`、`nmol_per_L: 0.001`、`umol_per_mL: 1000.0`。因此文献 `0–100 μM` 的 MUB 标曲数值与 `0–100 nmol/mL` 完全同值。
- 候选点清洗顺序：剔除浓度非有限行（计数 `nonfinite_conc_excluded`）→ 有限浓度中存在 `<0` 立即抛 `NEGATIVE_CAL_CONCENTRATION` → 剔除信号非有限行（计数 `nonfinite_signal_excluded`；在 `external_buffer` 且含 `a_ex,a_em` 列时先对各行计算吸光度乘数修正信号源，存在非负有限吸光度缺失按 0 处理，负吸光度抛 `NEGATIVE_IFE_ABSORBANCE`）→ 按 `cal_conc_min`/`cal_conc_max`（单位统一后的 `nmol/mL`）过滤范围外点并计数 → `cal_exclude_zero_point=true` 时排除 `|C| <= 1e-15` 的零点并计数（默认 `false` 保留空白零点）。
- 浓度水平聚合与前缀截断（`cal_auto_prefix=true` 默认）：
  1. 剩余候选点按 `(C, 原组内行序)` 排序，相邻浓度差 `<= 1e-12*max(1, |C|)` 的合并为**同一浓度水平**（保证同一浓度的全部重复孔同进同退，绝不拆半删点）。
  2. 候选集必须满足**不同浓度水平数 `>= 3`** 且**总行数 `>= min_cal_points`**（默认 4，参数下限 3）——强制至少 3 个不同浓度水平是为了杜绝“两个浓度点连线必然 `R²=1`”的假线性陷阱；不满足则该组标曲直接 `status=NOT_EVALUABLE, reason_code=INSUFFICIENT_CAL_POINTS`（若候选 >=2 点仍拟合一个仅供参考的 `b_cal` 但状态仍为 `NOT_EVALUABLE`，不用于定量）。
  3. 从 `k = n_levels` 递减到 `3` 尝试低→高浓度连续水平前缀 `L_1..L_k`（若该前缀总行数 `< min_cal_points` 则停止更小 `k`），第一个同时满足 `b_cal > 0` 且 `r_squared >= cal_min_r2`（默认 `0.99`）的前缀被选中为 `OK`，更长未过门前缀摘要写入 `prefix_rejections_sample`，未纳入拟合的高浓度点逐点写入 `dropped_points_sample`（`reason=higher_prefix_failed_r2_or_slope_gate`）。**禁止跳过中间浓度挑点**。
  4. 若所有合法前缀都不过门：状态 `NOT_EVALUABLE`、`reason_code=CALIBRATION_LINEARITY_GATE_FAILED`，报告最佳 `R²` 候选拟合作为诊断参考但**不用于样品酶活换算**。
  5. `cal_auto_prefix=false`：不截断，对全部候选点拟合；同样须满足点数/水平数下限且 `b_cal>0` 与 `r_squared>=cal_min_r2` 才给 `OK`，否则 `NOT_EVALUABLE` 且 `dropped_points_sample` 记录未入选点。
- `cal_weight_mode` 三种模式（闭式加权矩公式，`weight_source` 确定性可手算复核）：
  - `"none"`：`w_i = 1`（OLS）。
  - `"inv_x"` / `"inv_x2"`：取正浓度最小值的一半为下限 `C_floor = 0.5 * min(C_i > 0)`（无正浓度退化集已在前面被 `<3` 水平拦下），`x_eff,i = max(C_i, C_floor)`，`w_i = 1/x_eff,i`（`inv_x`）或 `1/x_eff,i²`（`inv_x2`）。只要有点触发 `C < C_floor`（主要是 `C=0` 空白点），`zero_concentration_weight_floor_applied=true` 并报告 `weight_c_floor`。
  - 加权拟合公式：`x̄_w = ΣwC/Σw, ȳ_w = Σws/Σw`，`S_xx,w = Σw(C−x̄_w)²`，`b_cal = Σw(C−x̄_w)(s−ȳ_w)/S_xx,w`，`a_cal = ȳ_w − b_cal*x̄_w`；加权 `R² = max(0, 1 − Σw e²/Σw(s−ȳ_w)²)`（`R²` 门控用此值），同时另报未加权 `r_squared_unweighted` 与 `b_cal_se = sqrt((Σw e²/max(1,n−2))/S_xx,w)`。
- 分组标曲查找与基质匹配范围（`calibration_scope`）：
  1. 样品 `sid` 在标曲分组 `group_key` 中精确匹配（字符串相等）→ 用该组，`calibration_scope = "sample_matched"`（当显式设置 `cal_sample_id_column`）或 `"matched_named_group"`（用 `curve_group` 匹配）；
  2. `sid` 无专属组但存在 `"global"` 组 → 回退 `"global"`，`calibration_scope` 为 `"global_common"`（无特定样品分组配置时）或 `"fallback_global_not_sample_matched"`（配置了样品/特定分组但该样品缺组时）；
  3. 两者皆无 → `missing_calibration`，该样品所有孔活性 `NOT_EVALUABLE`。
  4. `require_sample_matched_cal=true` 时：要求设置了 `cal_sample_id_column` 且每个样品 `sid` 都有同名分组，否则抛 `SAMPLE_MATCHED_CAL_MISSING`（拒绝静默回退公共标曲）。
  5. 标曲 `status != "OK"` 或 `b_cal` 非有限/`<= 0` 时，依赖它的样品孔活性一律 `None` + `NOT_EVALUABLE`（`reason_codes` 含 `CALIBRATION_NOT_EVALUABLE_OR_MISSING`），绝不拿未过线性的标曲硬算活性。

**8.8.5 线性窗自动选择：门控定义、退化保护、排序规则与 R² 信噪比边界**

窗选择在**信号域 `F_corr(t)`** 上进行（线性标曲下 `C(t)=(F−a_cal)/b_cal` 是 `F` 的严格仿射变换，R²、二次项 p、曲率比、DW、相对平台斜率差在信号域与浓度域数学恒等，因此选窗结果与 `rate_fit_space` 无关）。内部实现用前缀和与批量 `pinv` 矩阵运算加速候选筛选，最终选中窗再对原始子序列做一次直接最小二乘精算回填所有报告值。

- **最小跨度**：`min_span_min = min_window_duration_min`（非 `null` 时），否则 `max((min_window_points−1)*median(正相邻时间差), min(正相邻时间差))`；`min_window_points` 整数默认 `5`、最小 `5`（保证二次项 t 检验自由度 `df = n−3 >= 2`）。
- **中心最小二乘一次拟合**（`u = t_win − mean(t_win)`，`S_uu = Σu²`）：`b1 = Σu(y−ȳ)/S_uu`（`S_uu <= 1e-24` 判时间退化），`intercept_at_zero = ȳ − b1*mean(t_win)`；`SSE = Σ(y − (a+b1 t))²`，`SS_tot = Σ(y−ȳ)²`；`R² = max(0, 1 − SSE/SS_tot)` 当 `SS_tot > 1e-24`，信号方差近零平线时 `R²=0`。
- **数值精确直线退化保护**：`eps_sse = 1e-20 * max(1.0, Σy²)`；当 `SSE <= eps_sse` 时定义 `slope_se = 0.0`、`DW = 2.0`、`quad_b2 = 0.0`、`curvature_p_value = 1.0`、`curvature_ratio = 0.0`，斜率显著性 `p = 0.0`（若 `b1 != 0`）或 `1.0`（若 `b1 == 0`），避免无噪声合成直线出现 `0/0` NaN。一般情形：`slope_se = sqrt((SSE/(n−2))/S_uu)`，`DW = Σ(e_i − e_{i−1})²/SSE`，二次模型 `[1, u, u²]` 最小二乘得 `b2` 与 `curvature_p_value = 2*t.sf(|b2/se_b2|, df=n−3)`，无量纲曲率比 `curvature_ratio = |b2|*span_min/max(|b1|, 1e-30)`。
- **单窗门控全集**（同时是自动候选过滤门与手动窗诊断门 `manual_window_gates_passed`）：
  1. 点数 `n_pts >= min_window_points`；
  2. `r_squared >= window_min_r2`（默认 `0.98`，`heuristic`）；
  3. 二次项曲率 `curvature_p_value >= curvature_alpha`（默认 `0.10`，双侧，不显著二次弯曲才收，`heuristic`）且 `curvature_ratio <= max_abs_curvature_ratio`（默认 `0.05`，`heuristic`）；
  4. 残差自相关 `durbin_watson >= min_durbin_watson`（默认 `0.8`，`heuristic`）；
  5. `nonzero_slope`（`b1 != 0` 且非时间退化）；
  6. 斜率平台门（当 `use_slope_plateau_gate=true` 默认开启）：在域序列中取与候选窗**相同点数 `m`** 的紧邻左窗 `[i−m, i−1]` 与右窗 `[j+1, j+m]`，相对斜率差 `rel_diff = |b_cand − b_adj|/max(|b_cand|, |b_adj|, 1e-12) <= slope_stability_tol`（默认 `0.15`，`heuristic`）；**至少一侧存在的相邻窗满足**即通过；两侧相邻窗均不存在（`plateau_neighbor_status=no_neighbor_window`）视为通过；设 `false` 则跳过该门。
- **重要方法学边界（R² 与信噪比耦合）**：`R²` 衡量斜率解释方差占围绕均值总方差的比例，在真实低活性近平直轨迹上信号增量接近噪声底，`R²` 天然偏低——因此 `window_min_r2` 是“线性度 + 斜率相对噪声可辨识度”的启发式联合门，**不是纯几何线性检验**。研究极低活性/近零斜率样品时应调低 `window_min_r2`（如 0.2）并依靠二次项 `curvature_alpha`、`max_abs_curvature_ratio`、`durbin_watson` 把关几何弯曲，或直接采用显式 `manual_fixed` 窗；`manual_fixed` 窗不受自动门淘汰，只把指标是否过门写入 `manual_window_gates_passed` 供审查。
- **三种 `window_strategy` 精确选择规则**：
  - `initial_preferred_longest`（默认）：在全部过门候选窗中取最大跨度 `max_span`，筛 `span >= max_span*(1 − span_tie_tolerance_frac) − 1e-12`（容差默认 `0.05`），再按排序键 `(round(t_start_min,12) 升序, round(r_squared,12) 降序, 域内起始索引升序)` 取第一个——**优先长线性段，同量级跨度下优先最靠近初始时间者**，规避 ICEKAT 文献警示的“选后段低估初速”和“最大化斜率追尖峰”。
  - `longest_overall`：按 `(span 降序, r_squared 降序, t_start_min 升序, i_local 升序)`（前两项 round 到 12 位小数）取第一。
  - `manual_fixed`：取 `manual_t_start*factor − 1e-12 <= t_min <= manual_t_end*factor + 1e-12` 的点拟合（边界参数单位随 `time_unit`，`manual_t_start < manual_t_end`）；缺起止参数 preflight 报 `MANUAL_WINDOW_BOUNDS_REQUIRED`，边界颠倒报 `INVALID_MANUAL_WINDOW_BOUNDS`，窗内点数 `< min_window_points` 抛 `MANUAL_WINDOW_INSUFFICIENT_POINTS`。记录 `window_selection_source="user_manual_fixed"`、`auto_gates_passed=false` 与真实 `manual_window_gates_passed`。
- **无合格自动窗时的诚实处理**：
  - `allow_fallback_window=false`（默认）：该孔 `window_status=NOT_EVALUABLE`、`reason_code=NO_LINEAR_WINDOW_PASSED_GATES`，活性为 `None`（绝不硬塞一个窗）；`well_window_fits_csv` 写入 `failed_gates` 与 `failure_diagnostics_json`（含最接近过门的候选窗区间、R²、二次 p、曲率比、DW、平台是否通过、未过门名称列表及各门未过候选计数）；域内点数 `< min_window_points` 则 `reason_code=INSUFFICIENT_POINTS_IN_SEARCH_DOMAIN`。
  - `allow_fallback_window=true`：从初筛候选（R² 与点数/跨度达标）中按 `(-round(R²,10), curvature_ratio, i_local)` 选最佳折中窗（无初筛候选时兜底取前 `min_window_points` 点窗），仍输出活性数值但强制 `window_status=FALLBACK_WARN`、`window_selection_source=exploratory_fallback_unvalidated`、`window_fallback_used=true`，样品行 `status=OK_WITH_WARNINGS`，相关 postcheck 给 `WARN`。

**8.8.6 抑制剂背景配对、抑制效率模型与斜率差原理**

- **抑制剂匹配规则**（对样品孔 `w`，`sample_id = sid`）：
  - 若指定了 `pair_id_column` 且该样品孔行 `pair_id` 非空：仅匹配 `well_role=inhibitor_control` 且 `sample_id == sid` 且 `pair_id` 完全相等的抑制剂孔；该集合为空时不跨 `pair_id` 借孔（视为该孔配对背景缺失）。
  - 否则：匹配全部 `sample_id == sid` 的 `inhibitor_control` 孔。
  - **结构性缺背景默认事前阻断**：默认 `background_mode="sample_matched_inhibitor"` 且 `allow_unsubtracted_fallback=false` 时，只要某有样品孔的 `sample_id` 在 `well_map` 中没有任何 `inhibitor_control` 行，技能 preflight 与 runner 插件 preflight 都以 `INHIBITOR_BACKGROUND_MISSING` 阻断（禁止跨样品借背景）。显式设 `allow_unsubtracted_fallback=true` 才放行结构性缺失，进入逐孔降级分支。
- **同窗区间斜率法（抗整板扫描相位差）**：
  - 选定样品孔窗的绝对分钟区间 `[t_lo, t_hi] = [window_t_start_min, window_t_end_min]` 后，**在每个抑制剂孔自己的真实时间戳中筛选落在 `[t_lo − 1e-12, t_hi + 1e-12]` 内的点**分别做 OLS 时间斜率 `k_I,b`（RFU/min）——不按 DataFrame 行号把不同读数时刻硬凑相减。
  - 单个背景孔在该区间点数 `< min_window_points` 或时间退化（`S_uu <= 1e-24`）则不纳入背景估计并记入内部覆盖问题清单；可用背景孔数为 0 时：`allow_unsubtracted_fallback=false` 该样品孔 `NOT_EVALUABLE`（`BACKGROUND_WINDOW_COVERAGE_INSUFFICIENT`）；`true` 则转入未扣背景降级并打 `BACKGROUND_WINDOW_COVERAGE_INSUFFICIENT_FALLBACK_UNSUBTRACTED` 旗标。样品有 `pair_id` 但匹配背景孔列表为空同理走 `INHIBITOR_PAIR_BACKGROUND_MISSING` / 授权降级。
  - 多背景孔按 `background_estimator`（`mean` 默认 / `median`）汇总斜率与浓度速率；报告参与背景孔号 `inhibitor_wells_used`、数量 `n_inhibitor_wells_used`、抑制剂斜率样本标准差 `inhibitor_slope_sd_rfu_min`（`n_bg >= 2` 时 `ddof=1`，单背景孔为 `null`）和 `background_interval_min_r2`。若 `background_interval_min_r2 < window_min_r2` 追加警告旗标 `BACKGROUND_INTERVAL_NONLINEAR_HEURISTIC`（提示背景本身在该区间非完全线性）。
  - 静态荧光本底只改变截距、不改变时间斜率，故本方法不预减常数 RFU 空白；抑制剂孔已含底物非酶水解与基质漂移，也不再叠扣底物空白斜率。
- **浓度速率域的抑制效率模型（先转浓度速率再相减，体积不等亦成立）**：

```text
样品孔总浓度速率:    rC_S = k_S_per_min / b_cal        [signal 空间]
                    或 slope((F_corr_S(t)-a_cal)/b_cal ~ t_min)   [concentration 空间，与上式严格恒等]
抑制剂孔浓度速率:    rC_I = estimator_b(k_I,b_per_min / b_cal)   [用该样品标曲 b_cal 转换]
物理组成假设:        rC_S = rC_bg + rC_true ;  rC_I = rC_bg + (1 - eta)*rC_true
净产物浓度生成速率:  rC_net = (rC_S - rC_I) / eta                [(nmol/mL)/min]
```

  - 在信号域 `rC_I = rC_I_b均值或中位数` 与先平均 `k_I` 再除正数 `b_cal` 完全相等（mean 与奇偶 median 对正缩放均线性交换）。
  - `eta = inhibition_efficiency`：默认 `null` 时取 `eta=1.0` 但**未验证完全抑制**；给数值时必须在 `(0, 1]`（schema `exclusiveMinimum=0, maximum=1` 拦截越界，插件 preflight 亦报 `INVALID_INHIBITION_EFFICIENCY` 双保险）。只有在 `inhibition_efficiency` 非 `null` **且** `inhibition_efficiency_verified=true` 时，抑制效率前提才进入 `assumptions.passed`；否则进入 `assumptions.not_evaluable`（`inhibitor_complete_inhibition_or_efficiency_not_independently_verified`），使 `review` C08 非 PASS、整体 `review.outcome` 为 `WARN_HUMAN` 并触发证据包结论置信度自动下调。
  - 抑制剂分子自身可能猝灭荧光团：参数 `inhibitor_quenching_checked=true`（用户声明已做抑制剂+已知荧光团加标猝灭检查）时该前提进 `assumptions.passed`，默认 `false` 进入 `assumptions.not_evaluable`。
  - 显式未扣背景授权路径：`background_mode="unsubtracted_only_if_authorized"` 必须同时 `allow_unsubtracted_fallback=true`（否则 preflight 阻断 `UNSUBTRACTED_MODE_NOT_AUTHORIZED`）。此时 `background_corrected=false, unsubtracted_background_used=true, rC_I=0, rC_net=rC_S/eta`，打 `UNSUBTRACTED_BACKGROUND_USER_AUTHORIZED` 警告、postcheck `inhibitor_background_paired_or_explicitly_flagged` 为 `WARN`，`assumptions.not_evaluable` 记录未扣背景。注意此时模型近似误差来自未扣的 `rC_bg` 与残余酶活，文档与 `limitations_zh` 明示不当作精确酶活。

**8.8.7 干土当量、体积、稀释还原与输出单位量纲链**

```text
(1) 每孔干土当量 m_dry_eq_g（必须有限且 > 0）：
    normalization_mode = dry_soil_mass_per_well（默认）:
      a) well_map 行 soil_dry_mass_g 列有限非空      -> m_dry_eq = 该列值
      b) 否则参数 soil_dry_mass_g 非 null            -> m_dry_eq = 参数值
      c) 否则用湿土质量 m_wet（行 soil_mass_wet_g 列优先，其次参数）与含水率 w（行 moisture_fraction 列优先，其次参数）:
         moisture_basis = dry_weight（默认，105 °C 烘干失水/干土重基准）: m_dry_eq = m_wet / (1 + w)   [要求 w >= 0]
         moisture_basis = wet_weight（水质量/湿土总重）:                   m_dry_eq = m_wet * (1 - w)   [要求 0 <= w < 1]
    normalization_mode = extract_aliquot:
      孔内干土当量 m_dry_eq = M_dry_total * ((sample_aliquot_ul / 1000) / extract_volume_ml)
      其中分取体积取 aliquot_volume_column（默认 sample_aliquot_ul）列（uL，须 > 0）；
      M_dry_total 取正参数 extract_dry_soil_g，缺省时由 extract_soil_mass_wet_g 按上述含水率基准折算干土；
      extract_volume_ml（mL）必须 > 0（否则 preflight EXTRACT_PARAMETERS_REQUIRED）。

(2) 孔内产物生成摩尔速率与干土活性：
    V_well_uL = well_map 行 reaction_volume_ul 列（>0 有限时覆盖）否则参数 reaction_volume_ul（默认 200 uL，须 > 0）
    r_nmol_per_min_well          = rC_net * (V_well_uL / 1000.0)          [ (nmol/mL)/min * mL = nmol/min ]
    activity_nmol_per_g_per_min  = r_nmol_per_min_well * dilution_factor / m_dry_eq_g   [ dilution_factor 预稀释倍数 D > 0，默认 1 ]
    activity_umol_per_kg_per_h   = activity_nmol_per_g_per_min * 60.0
    activity_value（按 output_unit）= activity_nmol_per_g_per_min * UNIT_FACTOR
```

- `output_unit` 与 `UNIT_FACTOR` 精确换算表（自 `activity_nmol_per_g_per_min` 乘以下因子）：

| `output_unit` | 因子 | 推导 |
|---|---|---|
| `nmol_per_g_per_min`（内部基准） | `1.0` | 基准本身 |
| `nmol_per_g_per_h` | `60.0` | `× 60 min/h` |
| `umol_per_kg_per_min` | `1.0` | `1 nmol/g = 1000 nmol/kg = 1 μmol/kg`，故 `1 nmol/(g·min) = 1 μmol/(kg·min)` |
| `umol_per_kg_per_h`（默认） | `60.0` | `1 μmol/(kg·min) × 60 min/h` |

- 质量与含水率非法值处理：参数级非法（如湿重基 `moisture_fraction >= 1` 或负 `soil_dry_mass_g`）在技能/runner preflight 阻断（`INVALID_MOISTURE_FRACTION` / `INVALID_SOIL_MASS_PARAMETER`）；数据列级个别样品孔缺失/算出 `m_dry_eq <= 0`、分取体积非正或 `V_well <= 0` 时，该样品孔活性 `NOT_EVALUABLE`（`DRY_SOIL_MASS_UNAVAILABLE_OR_NONPOSITIVE` / `INVALID_REACTION_VOLUME`），不拖垮其他正常样品孔。

**8.8.8 不确定度、bootstrap CI、显著性、旗标与量纲往返自检**

- 孔内拟合斜率标准误 `slope_se_rfu_per_min` 与合成浓度净速率近似标准误（独立近似，字段名带 `_approx` 明示忽略孔间/标曲共享协方差）：背景扣除时 `rC_net_se_approx = sqrt(rC_S_se² + Var(rC_I)) / eta`（其中多背景孔均值方差近似 `Σ se_I,b²/n_bg²`），未扣背景时 `rC_net_se_approx = rC_S_se / eta`。
- `net_rate_p_value`：当 `rC_net_se_approx <= 1e-30` 时 `rC_net != 0` 取 `0.0`、`rC_net == 0` 取 `1.0`；否则用自由度 `df = max(1, window_n_points − 2)` 的双侧 t 生存函数。`net_rate_p_value >= alpha`（`alpha` 默认 `0.05`）记 `rate_significance_status="not_significant_from_zero"` 并加旗标 `NET_RATE_NOT_SIGNIFICANT_FROM_ZERO`（不置零活性）；否则 `significant_positive` / `significant_negative`。
- 净速率 `< 0` 时 `negative_net_rate=true` 并加 `NEGATIVE_NET_RATE_RETAINED_NOT_CLAMPED`——**负净速率原样保留，绝不截为 0**，原因提示背景扣除过度、光漂白/蒸发差异或低信号噪声。
- 超线性校准跨度提示：`cal_linear_span_exceeded = (|k_S_window| * span_min / b_cal > cal_linear_conc_span)`（标曲浓度宽度 `conc_max_used − conc_min_used`）；当 `warn_cal_span_exceeded=true`（默认）时给警告旗标 `WINDOW_CONCENTRATION_SPAN_EXCEEDS_CAL_LINEAR_SPAN`。
- 样品孔状态三级：`OK`（定量成功且无上述/窗回退/手动未过门/背景非线性警告）、`OK_WITH_WARNINGS`（定量成功但 `warn_reasons` 非空，含 `window_fallback_used` 时 `EXPLORATORY_FALLBACK_WINDOW_USED`、`manual_window_used` 且未过门时 `MANUAL_WINDOW_FAILED_LINEARITY_GATES`）、`NOT_EVALUABLE`（未能定量，`reason_codes` 非空，`activity_*` 均为 `None`）。
- Bootstrap CI（`n_bootstrap` 整数默认 `200`，允许 `0` 关闭）：随机种子由 `random_seed`（默认 `42`）与 SHA-256(`sid:well`) 前 8 位十六进制确定性派生（不依赖 Python 内置随机化 `hash()`）；对样品窗内 `(t_sel, f_sel)` 做 `n_bootstrap` 次有放回 pairs 重抽样批量重算斜率 `k_S*`；背景端对每个入选背景孔同窗内轨迹独立重抽样得 `k_I,b*` 后按 `background_estimator` 汇总为 `k_I*`（未扣背景时 `k_I*=0`），经 `(k*/b_cal)/eta * (V_uL/1000) * D / m_dry_eq * UNIT_FACTOR` 得到 `activity*` 序列，取 `[100*alpha/2, 100*(1−alpha/2)]` 线性插值百分位得 `activity_ci_low/high`，`ci_method="window_pairs_bootstrap_percentile"`；无噪声精确直线时 CI 退化为点值本身。该 CI 主要反映窗内动力学拟合与背景抽样变异（`limitations_zh` 声明未完全包含标曲参数协方差）。
- **量纲往返自检**：对每个定量孔由最终 `activity_value / UNIT_FACTOR` 逆推回 `activity_nmol_per_g_per_min`，再反推 `rC_back = activity_nmol_g_min_back * m_dry_eq_g / (dilution_factor * (V_well_uL/1000))`，计算 `|rC_back − rC_net| / max(|rC_net|, 1e-12)` 的最大值 `roundtrip_max_rel_err`；`< 1e-9` 时 postcheck `dimensional_roundtrip_identity=PASS` 且对应量纲前提入 `assumptions.passed`，`>=1e-9` 为 `FAIL` 且入 `assumptions.failed`，无定量孔为 `NOT_EVALUABLE`。

**8.8.9 样品级汇总、反伪重复、早段敏感性一致性与 Review 对齐**

- 结果表分层：`well_activity_results_csv` **一行一个样品孔**（`sample` 角色，按 `(sample_id, well)` 排序保证确定性）；`enzyme_activity_summary_csv` **一行一个 `sample_id`**（按 `sample_id` 排序）。辅助对照与抑制剂孔的窗拟合在 `well_window_fits_csv` 中按 `well_role` 区分。
- 样品级汇总字段：成功定量孔数 `n_quantified_wells`、样品孔总数 `n_sample_wells_total`（并同值记入 `n_technical_replicate_wells`）、均值 `mean_activity`、中位数 `median_activity`、极值 `min_activity/max_activity`、**技术重复孔间样本标准差** `sd_between_technical_wells`（仅 `n_quantified_wells >= 2` 时以 `ddof=1` 计算，否则 `None` 且 `between_well_sd_status=NOT_EVALUABLE_SINGLE_OR_NO_WELL`——绝不拿孔内残差 SE 冒充生物学重复 SD）、`well_activity_values_json`（全部定量孔活性值列表 JSON 字符串）、`well_ids_quantified`、`background_corrected_for_all_quantified` 等。
- `diagnostics` 口径固定并在 `method_facts.counting_convention_zh` 与 `method_report` 声明：`n_observations` = 成功定量样品孔选中窗内动力学观测点总数；`n_experimental_units` = 不同 `sample_id` 个数（`sample_id` 视为实验单元标签、孔为观测/技术重复层级；用户若有更深生物层级须自行在样品设计上定义）。
- 本预设**不自动执行跨组 t 检验或 ANOVA**，`diagnostics.effects` 仅输出每样品 `estimate/mean_activity`、`unit`、`between_technical_wells_sd`（技术重复内离散度）、`n_technical_wells` 与状态，杜绝把技术重复当独立生物学样本夸大显著性（`forbidden_claims` 明确禁止）。
- **前段参考窗敏感性一致性**（`compute_early_window_sensitivity=true` 默认开启，关闭返回 `"not_applicable"`）：对每个定量样品孔取域序列最前 `m_ref = min(max(min_window_points, 选中窗点数), n_domain)` 个点的早段参考窗拟合斜率，并在该早段区间对同匹配抑制剂孔按同样规则算背景（早段背景覆盖不足则该孔记 `sensitivity_status="background_unavailable_in_early_window"` 不参与汇总）：
  - `rel_diff = |a_auto − a_ref| / max(|a_auto|, |a_ref|, 1e-30)`（比较基准 `activity_nmol_per_g_per_min`），`same_sign = (a_auto*a_ref >= 0) 或 max(|a_auto|,|a_ref|) <= 1e-12`；`p_ref` 由参考窗近似 SE 计算，`both_sig` 要求自动窗与参考窗 `p` 均 `< alpha`。
  - 单孔分类：方向相反且 `both_sig` → `"direction_disagrees"`；`same_sign` 且 `rel_diff <= 0.35`（启发阈值，`threshold_sources` 已声明）→ `"consistent"`；其余可比较不一致 → `"direction_consistent_magnitude_varies"`。
  - 汇总到 `run-result.sensitivity_consistency`（严格使用 `run-result-v1` 枚举）：无可比较孔 → `"not_applicable"`；任一孔 `direction_disagrees` → `"direction_disagrees"`（review C09 给 `WARN`）；全部 `consistent` → `"consistent"`；否则 → `"direction_consistent_magnitude_varies"`（review C09 给 `WARN`）。明细写入 `diagnostics.stress_tests` 与 `method_report.sensitivity_details_sample`。
- `assumptions` 与 `postchecks` 触发 review 规则（严格对齐 `review.py`）：`postchecks` 出现 `FAIL` 且非关键类别使 review `outcome=NEEDS_REWORK`，出现 `WARN`/`NOT_EVALUABLE` 或 `assumptions.not_evaluable` 非空使 `outcome=WARN_HUMAN`（`evidence.py` 随即将候选结论 confidence 上限压至 `tentative`/`downgraded`）。本预设参数闭环时可达全部 postcheck `PASS`、`assumptions.not_evaluable=[]`（配合 sensitivity `consistent` 与 G1 审批可获 `review.outcome=PASS`，已由真实 CLI E2E 测试断言）；默认未验证 η 与未做猝灭检查则诚实落入 `WARN_HUMAN` 且结论降级（亦由真实 CLI E2E 测试断言）。
- `diagnostics.candidate_claims` 仅提供 `claim_type="descriptive"`、`confidence="moderate"` 的描述性陈述；`claim_summary_zh` 与候选结论均通过 review C11 禁用措辞边界（不含强因果措辞），`design_based_causal_allowed=false`。

**8.8.10 输出文件、quality-metric 指标与测试验收映射**

8 个声明输出（写入 `ctx.work_dir`，由 runner 复制到 `files/` 并逐文件记 SHA-256）：

| name | 格式 | 行粒度/核心内容 |
|---|---|---|
| `enzyme_activity_summary_csv` | CSV | 每 `sample_id` 一行：技术重复均值/SD（n<2 为 None）/中位/极值/定量孔数/背景校正汇总/旗标汇总/各孔活性 JSON 列表 |
| `well_activity_results_csv` | CSV | 每样品孔一行：窗起止/点数/R²/曲率 p/DW/斜率与 SE、相对非速率指标、`k_I`/背景孔数/背景 SD/η/`b_cal`/标曲组与范围、`rC_S/rC_I/rC_net` 及 SE、`V_well`/`m_dry_eq`/`dilution_factor`、基准与输出单位活性、bootstrap CI、各旗标、`status/reason_codes/warn_reasons` |
| `well_window_fits_csv` | CSV | 所有参与拟合孔（含抑制剂与辅助对照）一行：窗拟合与门控明细、`ife_applied`/`ife_multiplier`、`failed_gates`、`failure_diagnostics_json` |
| `sliding_window_diagnostics_csv` | CSV | 每孔等点数（`min(max(min_window_points, 选中窗点数), n_domain)`）步长 1 滑动窗剖面：`t_center_min`、起止、跨度、`slope_rfu_per_min`、`r_squared`、`is_selected_window`（中心点落在选中窗 `[t_lo,t_hi]` 内） |
| `calibration_report_json` | JSON | 单位因子表、矩阵模式、分组列、各组 `a_cal/b_cal/b_cal_se/R²/r_squared_unweighted`、权重模式与零浓度 floor、保留/剔除点数与范围、`dropped_points_sample`、`prefix_rejections_sample`、`sample_to_calibration_assignment` |
| `method_report_json` | JSON | 公式文本与量纲链、坐标轴政策、STRENDA 风格条件（`temperature_c/buffer_ph/substrate_conc_um` 未给为 `null` 不编造）、参数快照、软件版本、排除日志、假设三分类与 postchecks、样品汇总与敏感性明细、输入文件 SHA-256 与限制说明 |
| `kinetics_fit_diagnostics_png` | PNG | 最多 `max_plot_panels`（默认 12，1–96）个优先取定量样品孔的双列面板：左为轨迹+选中窗区间底色+拟合线段+抑制剂轨迹，右为滑动斜率剖面+选中窗斜率参考线（图面文字用英文避免无中文字体缺字告警）；无样品轨迹也生成说明图 |
| `calibration_curve_png` | PNG | 多分组多子图：用于拟合标曲点、未纳入拟合候选点、拟合直线、R² 与方程标注（无分组也生成说明图） |

`metrics` 全部经 `_common_util.qm(..., ctx)` 逐项过 `quality-metric-v1` Schema（`threshold_source` 只用枚举内合法值）：

| metric_id 模式 | unit / scope | status 与 threshold_source 规则 |
|---|---|---|
| `cal_slope_b_cal__<group>`、`cal_r_squared__<group>` | `RFU/(nmol/mL)`、`dimensionless`；`scope=batch` | 标曲 `OK` 且 `b_cal>0` 为 `PASS` 否则 `WARN`；`cal_min_r2` 等于默认 `0.99` 时 `threshold_source=literature` 并附 `source_citation=https://doi.org/10.3389/fclim.2026.1973949`，否则 `user_declared` |
| `enzyme_activity__<well>` | `output_unit`；`scope=sample` | 孔 `status` `OK`/`OK_WITH_WARNINGS`/`NOT_EVALUABLE` 映射为 `PASS`/`WARN`/`NOT_EVALUABLE`；`threshold_source=not_applicable`，`n=window_n_points` |
| `relative_fluor_change_index__<well>`（仅非速率 `x_axis_mode` 下） | `RFU_per_RFU`；`scope=sample` | 固定 `WARN`（提醒非时间速率指标），`threshold_source=not_applicable`，`details` 标 `convertible_to_enzyme_activity=false` |
| `dimensional_roundtrip_max_rel_err` | `dimensionless`；`scope=run` | `<1e-9` `PASS`、`>=1e-9` `FAIL`、无定量孔 `NOT_EVALUABLE`，`threshold_source=not_applicable` |

5 个 postcheck 状态汇总规则（代码与 manifest `postchecks` 一一对应）：
1. `cal_slope_positive_and_r2_ok`：全部样品所需标曲 OK 为 `PASS`；部分样品标曲失败（这些样品活性 `NOT_EVALUABLE`）为 `WARN`；全部样品标曲失败/缺失为 `FAIL`。
2. `inhibitor_background_paired_or_explicitly_flagged`：定量孔无未扣背景且无缺背景导致的不可估孔为 `PASS`；存在授权未扣背景或背景覆盖不足不可估孔为 `WARN`。
3. `selected_windows_meet_linearity_gates`：全部样品孔窗过门且无回退/手动未过门为 `PASS`；部分回退、手动未过门或无窗不可估（但仍有定量样品）为 `WARN`；无定量样品且存在样品孔窗不可估为 `NOT_EVALUABLE`。
4. `negative_or_nonsignificant_or_cal_span_flags_surfaced`：存在负净速率、零不显著净速率或超跨度告警孔时为 `WARN`（message 明示保留原值未截 0）；均无则 `PASS`。
5. `dimensional_roundtrip_identity`：见 8.8.8 逆换算误差阈值。

**8.8.11 金标准固定测试向量（可独立手算复核）**

- **G1 基准链**（标曲 `C=[0,2,4,8,10]`, `F=10+2C` 得 `a_cal=10, b_cal=2`；`t=[0..5] min`；样品 `F_S=100+5t`（`k_S=5`），抑制剂 `F_I=90+1t`（`k_I=1`）；`V=200 μL`、`m_dry=0.02 g`）：当 `η=1, D=2` 时 `rC_net=(2.5−0.5)/1=2.0 (nmol/mL)/min` → `r_n=0.4 nmol/min` → `×D/0.02 g = 40.0 nmol/(g·min)` → 四种 `output_unit` 分别输出 `40`（`nmol_per_g_per_min`）、`2400`（`nmol_per_g_per_h`）、`40`（`umol_per_kg_per_min`）、`2400`（`umol_per_kg_per_h`）。测试套件亦覆盖等价单位链。
- **G2 自洽抑制不完全正演**（`k_bg=1, k_true=8 RFU/min, η=0.5` → `k_S = k_bg + k_true = 9`、`k_I = k_bg + (1−η)*k_true = 5`，`b_cal=2, V=200 μL, m=0.02 g, D=1`）：`rC_net = ((9−5)/2)/0.5 = 4.0` → `40.0 nmol/(g·min)` → `2400 μmol/(kg·h)`；同时验证若错用朴素 `(k_S−k_I)` 不除 η 会低估一半得 `20 nmol/(g·min)`（`1200 μmol/(kg·h)`）。把抑制剂孔时间轴整体平移 `+0.37 min`（相位错位）后结果仍精确不变。
- **正交性质测试不变量**：时间原点与荧光零点平移、样品+抑制剂+标曲信号同步乘常数增益、输入表行序随机置换、`signal` vs `concentration` 拟合空间（相对误差 `<1e-12`）、`dilution_factor` 参数倍增与样品/背景同步物理稀释还原互逆、OLS 斜率差线性恒等式 `slope(F_S−F_I) == k_S−k_I`。

## 9. 审查（Review C01–C11）、证据包导出与降级/转义契约

### 9.1 `review.py`：C01–C11 纯 JSON 审查矩阵与 outcome 决策规则

`review_run_result(plan, run_result, result_dir=None)` 只读取结构化 dict 与 `result_dir` 文件字节计算检查项，**永不读取或解析任何 Markdown 报告文本**（直接根治 PaperMind `gateway.py` 在 Markdown 全文搜索 `NEEDS_REWORK` 的误判机制）。每项检查状态只能是 `PASS`、`WARN`、`FAIL`、`NOT_EVALUABLE` 之一。报告自哈希字段 `review_sha256`（`with_self_hash` 标准 canonical SHA-256），写出前过 `review-report-v1` Schema；同时输出人类可读 `review_report.md`（文件头明确声明“机器决策只读取 `review_report.json`，本 Markdown 仅供阅读，永不作为状态转移依据”）。

| `check_id` | `category` | 检查内容与 PASS 条件 | 非 PASS 条件与判定 |
|---|---|---|---|
| `C01_SCHEMA_VALID`（schema） | `schema`（critical） | `contracts.validate(run_result, load_schema('run-result-v1'))` 返回空错误列表 → PASS | 有 Schema 错误 → `FAIL` |
| `C02_RESULT_SELF_HASH`（hash_integrity） | `hash_integrity`（critical） | 存在 `result_sha256` 且 `verify_self_hash(run_result, 'result_sha256')` 为真 → PASS | 有字段但自哈希不符 → `FAIL`；无 `result_sha256` 字段 → `NOT_EVALUABLE` |
| `C03_PLAN_BINDING`（plan_binding） | `plan_binding`（critical） | `compute_plan_hash(plan) == plan.plan_sha256` 且 `run_result.plan_sha256 == plan.plan_sha256` 且 `run_result.run_id == plan.run_id` → PASS | 任一不符 → `FAIL`（跨计划混入或计划篡改） |
| `C04_EXECUTION_SUCCEEDED`（postcheck） | `postcheck`（非 critical） | `run_result.status == 'succeeded'` 且 `exit_code == 0` → PASS | 非 succeeded 或退出码非 0 → `FAIL` |
| `C05_INPUT_HASH_BINDING`（hash_integrity） | `hash_integrity`（critical） | 提供 `result_dir` 且其中有 `run-manifest.json`：读取 manifest，`rm.input_hashes == plan.input_hashes` 且 `rm.plan_sha256 == plan.plan_sha256` → PASS | 存在 manifest 但哈希不符 → `FAIL`；未提供 `result_dir` 或无 `run-manifest.json` → `NOT_EVALUABLE`（注意：C05 此处只比较 manifest 中记录值与 plan 值，文件实际哈希由 C06 重算） |
| `C06_OUTPUT_FILE_HASHES`（hash_integrity） | `hash_integrity`（critical） | 给定 `result_dir` 时逐个重算 `run_result.outputs` 每项 `o.path`（相对路径拼 `result_dir`，绝对路径直接用）对应文件 SHA-256 与 `o.sha256` 相等且全部存在 → PASS（含 0 个 outputs 时 `out_ok=True` → PASS） | 任一文件缺失或哈希不符 → `FAIL`；`result_dir is None` → `NOT_EVALUABLE` |
| `C07_PLUGIN_POSTCHECKS`（postcheck） | `postcheck`（非 critical） | `diagnostics.postchecks` 非空 list：所有项 `status.upper()` 全为 `PASS` → PASS | 含 `FAIL` → `FAIL`；无 `FAIL` 但含 `NOT_EVALUABLE` → `NOT_EVALUABLE`；否则含 `WARN` → `WARN`；`postchecks` 为空/非 list → `NOT_EVALUABLE` |
| `C08_ASSUMPTIONS`（statistical_assumption） | `statistical_assumption`（非 critical） | `diagnostics.assumptions` 为含 `passed/failed/not_evaluable` 三键的 dict：`failed` 空、`not_evaluable` 空且 `passed` 非空 → PASS | `failed` 非空 → `FAIL`；`not_evaluable` 非空或三者全空 → `NOT_EVALUABLE`；未提供合规 `assumptions` → `NOT_EVALUABLE` |
| `C09_SENSITIVITY_CONSISTENCY`（statistical_assumption） | `statistical_assumption`（非 critical） | `sensitivity_consistency` 为 `consistent` 或 `not_applicable`（缺省按 `not_applicable`）→ PASS | `direction_disagrees` → `WARN`（敏感性方向冲突）；`direction_consistent_magnitude_varies` → `WARN`（方向一致但量级变）；其他值 → `WARN` |
| `C10_PROVENANCE_PRESENT`（provenance） | `provenance`（critical） | `provenance_ref` 非空且：`qza_validation` 非空时全部项 `passed=True`（或 `qza_validation` 为空/非 QIIME 链）→ PASS | `provenance_ref` 缺失/空 → `FAIL`；`qza_validation` 中任一项 `passed=False` → `FAIL` |
| `C11_CLAIM_AND_SECURITY_BOUNDARY`（claim_boundary） | `claim_boundary`（非 critical） | 无禁用边界措辞 → PASS | `preset_id == 'seq.amplicon.diff_abund'` 且 `claim_summary_zh` 含 `'绝对细胞量增加'` 且不含 `'非绝对'`（把相对丰度说成绝对细胞量且未声明限制）→ `WARN`；或 `claim_summary_zh` 含 `'显著导致'` / `'因果证明'` → `WARN` |

**Outcome 汇总规则（严格优先级）**：令 `CRITICAL_CATEGORIES = ('schema', 'hash_integrity', 'plan_binding', 'security', 'provenance')`：
1. 若所有 `status == 'FAIL'` 的检查项中存在任一 `category` 属于 `CRITICAL_CATEGORIES` → `outcome = "BLOCK"`；
2. 否则若仍有任一 `FAIL`（即非 critical 类别如 `postcheck`/`statistical_assumption` 的 FAIL）→ `outcome = "NEEDS_REWORK"`；
3. 否则若无 FAIL 但存在任一 `WARN` **或 `NOT_EVALUABLE`** → `outcome = "WARN_HUMAN"`（未评估项把结论交回人类，绝不静默 PASS）；
4. 否则全部 PASS → `outcome = "PASS"`。
### 9.2 `evidence.py` 证据包导出：前置门禁、文件组成、置信度降级与转义

- 前置门禁（`export_evidence` 按顺序检查，抛 `EvidenceExportError` 由 CLI `export-evidence` 捕获返回 rc=3）：① `verify_self_hash(review_report, 'review_sha256')` 为假抛 `REVIEW_REPORT_HASH_INVALID`（审查报告在 review 之后被改动也会被发现）；② `review_report.outcome` 属于 `('BLOCK', 'NEEDS_REWORK')` 抛 `REVIEW_PREVENTS_EXPORT`（这两类结论阻止导出正式证据包，必须先修复重审；`WARN_HUMAN` 允许导出但强制下调结论置信度）；③ `run_result.plan_sha256 != plan.plan_sha256` 或 `review_report.run_id != run_result.run_id` 抛 `EVIDENCE_BINDING_MISMATCH`；④ 对每个声明产物文件：定位实际路径（`result_dir` 给定且 `o.path` 相对时拼 `result_dir / o.path`）不存在抛 `EVIDENCE_SOURCE_ARTIFACT_MISSING`，重算 SHA-256 与 `o.sha256` 不符抛 `EVIDENCE_ARTIFACT_HASH_MISMATCH`——**在打包最后一刻第三次核验文件哈希，防止 review 之后文件被替换**。
- 导出目录文件清单：
| 文件 | 内容与哈希保证 |
|---|---|
| `evidence-bundle.json` | 核心结构化证据包（过 `evidence-bundle-v1` Schema，`allow_nan=False` 写出）；字段含 `bundle_id/run_id/preset_id/generated_at/plan_sha256/inputs_sha256`（`inputs_sha256 = canonical_sha256(plan.input_hashes)`）、`n_observations`、`n_experimental_units`、`effects`、`assumptions`（规范为 `passed/failed/not_evaluable` 三键）、`stress_tests`（取 `diagnostics.stress_tests` 或 `diagnostics.sensitivity_runs`）、`sensitivity_consistency`、`claims`、`artifacts`、`review_outcome`、`methods_factual_zh_file` 与 `methods_factual_zh_sha256`、`provenance_ref='provenance.json'`、`environment_locks` |
| `provenance.json` / `run-result.json` / `review_report.json` | 由 `build_provenance_bundle(plan, run_result)` 新生成的 PROV 包 + `run-result`/`review_report` 原对象（`allow_nan=False` 格式化写出） |
| `methods_factual_zh.md` | 纯事实方法记录（中文）：preset_id 与版本、run_id 与 `plan_sha256`、实测软件版本（`diagnostics.method_facts.software_versions`）、`executed_steps`、本次 `resolved_params`（JSON 序列化且其中 URL 经 `redact_url` 脱敏）、`exclusions` 实际排除记录、`n_observations` 与 `n_experimental_units`（注明观测行数≠独立样本量、未知为 null）、边界声明（只陈述已真实运行步骤，不为未运行敏感性背书，标注 provenance_dropped_export） |
| `evidence.html` | 静态 HTML 摘要（无外部脚本依赖），所有插入字段经 `_esc` = `html.escape(str(x), quote=True)` 全量转义（防存储型 XSS） |
| `artifacts/NN_<safe_name>` | 第 `i` 个声明产物复制到 `artifacts/%02d_<仅字母数字_- .保留字符>`，包内记录相对路径 `path` 与实测 `sha256` |
| `effects_summary.csv`（可选，仅当 `effects` 非空且元素全为 dict 时生成） | 收集前 50 个元素中出现的所有标量键（`str/int/float/bool/None`）为列，逐行经 `safe_csv_cell` 转义后用 `csv.writer` 写出，SHA-256 加入 `bundle.artifacts` |

- 结论降级规则（`evidence.py` L148–218）：
  - 置信度枚举顺序表 `_CONF_ORDER = {"high": 0, "moderate": 1, "exploratory": 2, "tentative": 3, "downgraded": 4}`（数值越小越自信；不在表中的输入值归一为 `"moderate"`）。若 `review_outcome == 'WARN_HUMAN'` 或 `sensitivity_consistency` ∈ `('direction_disagrees', 'direction_consistent_magnitude_varies')`：先设上限 `cap`（`direction_disagrees` 时 `cap='downgraded'`，其余情况 `cap='tentative'`），若当前置信度的 `_CONF_ORDER` 数值**小于** `_CONF_ORDER[cap]`（即比上限更自信）则降为 `cap`，并在 `limitations_zh` 末尾追加降级原因中文说明（已处于或低于 `tentative`/`downgraded` 的结论不被反向提升，只做最坏方向封顶——注意源码仅在 `< cap` 时下调）。无 `candidate_claims` 时默认生成 1 条描述性结论（`claim_type='descriptive'`, `confidence='moderate'`）。
  - 因果措辞约束：`claim_type` 白名单为 `('descriptive', 'associational', 'predictive', 'causal_design_based', 'mechanistic_hypothesis')`（白名单外归一 `associational`）；若 `diagnostics.design_based_causal_allowed` 不为真而结论 `claim_type == 'causal_design_based'`，强制降为 `'associational'` 并在限制说明追加“横断面/观察性数据不允许直接因果措辞，已降为关联性结论”。非有限浮点（NaN/Inf）在 `effects` 与 `stress_tests` 中经 `_clean_nonfinite` 全部替换为 `None`。
- CSV 公式注入与换行安全 `safe_csv_cell(v)`：① None → `""`；② bool → `"true"`/`"false"`（避免 Python `True` 字符串差异）；③ int/float：非有限 float 返回 `""`，其余 `str(v)`；④ 字符串：先把 `\r\n`、`\r`、`\n` 全替换为空格（防多行 CSV 结构破坏与公式跨行绕过）；若含 `://` 且含 `?` 或 `@` 则把其中 URL 用正则替换为 `redact_url` 脱敏版本；若以 `=`、`+`、`@` 或制表符 `\t` 开头，前面加单引号 `'`（Excel/LibreOffice 公式注入标准缓解）；若以 `-` 开头但**不匹配**负数值正则 `^-\d+(\.\d+)?([eE][+-]?\d+)?$`（如 `-2+3`、`-cmd|...`），前面也加 `'`；正常负数如 `-3.14` 或 `-1e-5` 保持纯数值文本不破坏数值解析。CSV 文件统一 `lineterminator='\n'`、`utf-8` 编码写出。

## 10. Bundle 跨机执行、`import-results` 回传与安全威胁模型

### 10.1 便携 Bundle 结构与确定性构建（`bundles.py`）

`create_portable_bundle(plan, plan_path, bundle_dir, make_zip=True)` 前置检查：`compute_plan_hash(plan) != plan.plan_sha256` 拒绝打包篡改计划；`bundle_dir` 若已存在且非空拒绝执行（防混入两次不同运行的产物）。
```text
<bundle_dir>/
├── run-plan.json                     # 磁盘原始 plan 文件逐字节拷贝（审计原件）
├── executable-plan.json              # inputs 重绑定为 bundle 内相对路径的可执行 plan（plan_sha256 不变）
├── bundle_manifest.json              # bundle-manifest/v1 元数据（文件 SHA-256/size 清单、锁期望哈希、运行时契约）
├── payload_inputs/                   # 各输入端口内容副本（文件：payload_inputs/<safe_port>/<原名>；目录：payload_inputs/<safe_port>/dir/...）
└── runtime_bundle/                   # 异机执行所需的全部项目代码、R 脚本、规则包、Schema 与锁文件内嵌副本
    ├── src/tanli_preset_runner/      # runner Python 源码（过滤 __pycache__/.pytest_cache/.egg-info/.pyc/.pyo/.qza/秘密文件，拒绝 symlink）
    ├── r/                            # 全部 R 脚本（如 glm_ref_checks.R）
    ├── rulepacks/                    # EPA6020B_2014.json、lab_sop_synthetic.json
    ├── qiime_helpers/                # read_artifacts.py
    ├── schemas/                      # 技能 13 个 JSON Schema 副本（供 runner schemas_util 校验）
    ├── envs/                         # *.lock.json 与 environment_manifest.json 副本
    └── uv.lock                       # uv.lock 副本
```

- `rebound_input_ports` 与 `payload_inputs` 映射：每个 `port` 名经 `_safe_name`（仅保留字母数字与 `_-.`，其余替换 `_`）作为目录名；目录型输入中的符号链接与秘密文件名**拒绝打包**（目录含 `.env` 抛 ValueError），单文件输入是秘密文件同样拒绝。`input_hashes` 中带 `metadata_extra:<文件名>` 键时，仅在能从 `plan.inputs` 现有路径中找到同名文件时复制到 `payload_inputs/extra/`（不重复入 `rebound_inputs`）。`executable-plan.json` 写出后立即断言 `compute_plan_hash(exec_plan) == exec_plan.plan_sha256`。
- 内嵌代码与锁：`uv.lock` 与 `envs/*.lock.json`、`environment_manifest.json` 从仓库 `preset-runner` 拷贝进 `runtime_bundle`；`bundle_manifest.json` 记录 `environment_locks_expected_sha256` 与 `runtime_contract`（`pythonpath_must_point_to: 'runtime_bundle/src (embedded runner code copy)'`）。
- 可选 zip（默认 `make_zip=True` 生成 `<bundle_dir 的父目录>/<bundle_dir 名>.zip`）：条目按 `bdir.rglob` 排序，归档名 `<bundle_dir.name>/<相对路径>`，`ZipInfo.date_time` 固定为 `(1980, 1, 1, 0, 0, 0)`、`external_attr = 0o100644 << 16`、统一 `ZIP_DEFLATED` `compresslevel=6`——同样的字节内容生成确定性 zip（重复执行可比对 zip 哈希）。
- 注意：`bundle_manifest.json` 本身不含自哈希字段，且 `cmd_run_bundle` **不逐条比对 `bmanifest['files']`**，而是直接核验更强的密码学绑定（下一节的四道独立校验）；所以即使有人篡改 `bundle_manifest.json.files` 列表也无法改变 `exec_plan.plan_sha256`、`input_hashes` 或 `environment_locks` 的验证结果（这一点由源码直接核对确认）。
### 10.2 `run-bundle` 异机执行链与五道校验（`runner_client.execute_bundle_in_isolated_dir` + `runner cli.cmd_run_bundle`）

1. CLI 包装层 `execute_bundle_in_isolated_dir` 读取目标机 `runner_config` 取 `python_venv`；要求 bundle 内存在 `runtime_bundle/src/tanli_preset_runner`（否则抛 `BUNDLE_MISSING_RUNTIME_SRC`）。调用 argv：`[venv_python, '-B', '-m', 'tanli_preset_runner', 'run-bundle', '--bundle', <bundle绝对路径>, '--output', <iso>/run_output, '--runner-config', <cfg路径>, '--work-dir', <iso>/work]`，`shell=False`、`start_new_session=True`、独立 stdout/stderr 日志、超时杀进程组（超时或没有产出 `run-result.json` 抛 `RunnerExecutionError('BUNDLE_RUN_FAILED')`）。
2. 环境隔离要点：子进程 `PYTHONPATH` **被显式强制设为 `<bundle>/runtime_bundle/src`**（先设一次再覆盖一次以确保主仓库 `preset-runner` 路径不在其中），`offline_env=True`（代理指向 `http://127.0.0.1:9`、清密钥变量、`PYTHONDONTWRITEBYTECODE=1`）。这就是“模拟异机”的含义：**执行的业务代码、R 脚本、规则包、Schema 与输入数据 100% 来自 bundle 内嵌副本**；底层 Python 解释器/第三方库与 QIIME/R conda 环境来自目标机 `runner_config` 指向的锁定环境，并由 `environment_locks` 哈希比对确认其锁文件版本与本计划审批时完全一致。
3. `cmd_run_bundle` 内部依次执行（任一失败先写符合 `run-result-v1` Schema 的失败 `run-result.json` 与 `run-manifest.json` 再返回非零退出码，CLI 层见第 7.2 节 rc=5/`run_result.error.code`）：
  - 校验 A（计划绑定）：`compute_plan_hash(exec_plan) == exec_plan.plan_sha256` 且 `exec_plan.plan_sha256 == bmanifest.plan_sha256` 且 `orig_plan.plan_sha256 == bmanifest.plan_sha256`——任一不符写 `error.code = "PLAN_HASH_MISMATCH"`（E2E N3 篡改 `executable-plan.json.resolved_params` 实测命中此码）。
  - 校验 B（环境锁）：对 `exec_plan.environment_locks` 每个键取对应 bundle 内文件（`runner_config.json` 取外部实际 `args.runner_config` 的当前 SHA-256，`uv.lock` 与 `envs/*` 取 `runtime_bundle` 内文件当前 SHA-256）与计划期望值比对——不符写 `ENV_LOCK_CHANGED`。
  - 校验 C（输入完整与内容哈希）：把 `exec_plan.inputs` 相对路径解析为 bundle 内绝对路径（`_resolve_bundle_path`），不存在写 `BUNDLE_INPUT_MISSING`；用 `hash_input_path` 重算内容哈希与 `exec_plan.input_hashes[port]` 比对——不符写 `INPUT_CONTENT_CHANGED`（E2E N4 向 `payload_inputs/data_table/...` 追加字节实测命中此码）。通过后构造 `rebound` plan（仅替换 `inputs` 为绝对路径，写入 `<work_dir>/rebound-plan.json`）。
  - 校验 D（预设注册）：`preset_id` 必须在当前 `get_plugin_registry()` 中（否则 `PRESET_NOT_IMPLEMENTED`）。
  - 执行与 E（run_plugin 内部再验输入哈希）：调用 `run_plugin(reg[preset_id], rebound, out_dir, cfg, rt_root)`——`run_plugin` 内部再次用绝对 `inputs` 重算 `hash_input_path` 与 `input_hashes` 比对，并以 `rt_root`（`runtime_bundle`）定位 `r_dir = rt_root/'r'` 与 `rulepacks_dir = rt_root/'rulepacks'`。子进程 stderr 打印 `[run-bundle] executed preset ... from bundle runtime_root=... plan_sha256=...` 便于核对内嵌路径。
4. 回传闭环标准序列（E2E 场景 4 实测通过）：异机目录 `run-bundle` → 取回 `<iso>/run_output`（含 `run-result.json`/`run-manifest.json`/`files/` 等）→ `import-results --plan <原plan> --result-dir <回传目录> --destination <新目录>` → 生成不可变 `imported_<run_id>` 目录与 `import-receipt.json` → `review --plan ... --run-result <imported>/run-result.json --result-dir <imported>` → `export-evidence`。E2E 场景 4 中 `import` 用的是 `imported` 目录（含 `run-manifest.json`）所以审查 C05/C06 均能实际复核文件哈希。

### 10.3 `import-results`（`result_importer.py`）全部拒绝码与检查顺序表

所有 `ImportRejection` 由 CLI `import-results` 捕获返回**退出码 3**，stdout `{"ok": false, "error": {"code": <code>, "message": ..., "details": {...}}}`。唯一例外：`run-result.json` 不符合 `run-result-v1` Schema 时抛 `ContractError`（非 `ImportRejection`），由 `main` 捕获返回**退出码 2**、`error.code = "SCHEMA_VALIDATION_FAILED"`。

| 顺序 | 错误码 | 触发条件（对应 `import_results` 源码位置） | 防护目标 |
|---|---|---|---|
| 1 | `PLAN_SELF_HASH_INVALID` | 读取 `--plan` 文件后 `compute_plan_hash(plan) != plan.plan_sha256`（L45–46） | 防调用方传入已被篡改却沿用旧哈希的批准计划 |
| 2 | `RESULT_FILES_MISSING` | `result_dir` 下缺 `run-result.json` 或 `run-manifest.json`（L49–51） | 回传目录不完整 |
| 2b | （`ContractError`，rc=2）`SCHEMA_VALIDATION_FAILED` | `assert_valid(rr, load_schema('run-result-v1'))` 失败（L56） | 结构不合法的 run-result 直接拒收 |
| 3 | `PLAN_HASH_MISMATCH` | `rr.plan_sha256 != plan.plan_sha256` 或 `rm.plan_sha256 != plan.plan_sha256`（L58–60） | 异计划产物混入（E2E N2 用不同 `multiple_testing` 计划实测命中） |
| 4 | `RUN_ID_MISMATCH` | `rr.run_id != plan.run_id` 或 `rm.run_id != plan.run_id`（L61–62） | 同 plan 哈希或跨运行串号（不同 run_id）混入（E2E N5 换入另一 plan/run 的 `run-manifest.json` 时因 `plan_sha256` 亦不同而在第 3 步先命中 `PLAN_HASH_MISMATCH`，属预期顺序短路） |
| 5 | `RESULT_SELF_HASH_INVALID` | 存在 `result_sha256` 字段但自哈希复算不符（L63–64） | 回传结果元数据（如 outputs 哈希表）被改动 |
| 6 | `MANIFEST_SELF_HASH_INVALID` | 存在 `manifest_sha256` 字段但自哈希复算不符（L65–66） | 清单文件列表/哈希被改动 |
| 7 | `INPUT_HASH_SET_MISMATCH` | `rm.input_hashes != plan.input_hashes`（L69–72） | 在异机偷换了输入文件后重算输出（外部输入混入） |
| 8 | `MANIFEST_FILES_INVALID` | `rm.files` 非 list，或某项非 dict / 缺 `rel_path` 或 `sha256` 键（L74–76, L81–82） | 清单格式损坏 |
| 9 | `UNSAFE_RESULT_RELATIVE_PATH` | `rel_path` 非字符串/为空、含反斜杠 `\`、以 `/` 开头（POSIX 绝对路径），或 `Path(rel).parts` 含 `..`（`_safe_relpath` L22–28） | 防 zip-slip/路径穿越型 manifest 条目 |
| 10 | `RESULT_PATH_OUTSIDE_RESULT_DIR` | manifest 条目 `(rdir / rel_p).resolve()` 解析后不在 `rdir.resolve()` 内（如经符号链接指向目录外文件，L84–88） | 防符号链接逃逸读取宿主任意文件 |
| 11 | `OUTPUT_FILE_MISSING` | manifest 列出的文件在 `result_dir` 下不存在（L89–90） | 回传丢文件 |
| 12 | `OUTPUT_HASH_MISMATCH` | 文件实算 SHA-256 != `f.sha256` 或（有 `size_bytes` 键时）文件大小不等（L92–94） | 输出字节被增删改（E2E N1 追加换行字节实测命中） |
| 13 | `RESULT_OUTPUT_NOT_IN_MANIFEST` | `rr.outputs` 中某项 `o.sha256` 不在第 8–12 步**已逐个核验通过**的 manifest 文件 SHA-256 集合 `rel_by_sha` 中（L98–103） | 防止攻击者只在 `run-result.outputs` 里声明外来文件哈希却不放进 manifest，或伪造未列入清单的结果产物 |
| 14 | `IMPORT_DESTINATION_EXISTS` | `--destination <dest>` 指定时目标 `<dest>/imported_<run_id>` 已存在；或仅给 `--store-dir` 时 `<store>/imports/<run_id>` 已存在（L106–117） | 导入目标不可变，拒绝静默覆盖已有回传证据 |

成功返回（含 `--destination` 与 `--store-dir` 均未给的纯核验模式）：返回 `{"ok": True, "run_id", "plan_id", "plan_sha256", "files_verified", "imported_to", "receipt"}`；`receipt` 为 `import-receipt/v1`（含 `files_verified`、`imported_to`、`status`、`receipt_sha256` 自哈希），有 `target_dir` 时写入 `import-receipt.json`。纯核验模式 `imported_to` 为 `null`，`ok=True` 表示全部 14 道检查通过但未复制落盘。

### 10.4 系统级安全威胁模型与跨层缓解总表

| 威胁编号与场景 | 攻击向量/入口 | 本实现防线（模块:函数） | 残余风险与处理 |
|---|---|---|---|
| T1 未验签 pickle 反序列化 RCE | 加载来路不明的 `TaxonomicClassifier.qza`（内含 sklearn/joblib pickle）或其他 pickle | `policy.py` `UNSIGNED_PICKLE_MODEL_BLOCKED`（`untrusted_pickle_request` 且未 `signature_verified` 时 DENY）；SILVA 默认分类器强制 QIIME `tools signature-verify` GPG 签名验证（隔离 GNUPGHOME 禁自动取钥）+ SHA-256/MD5/大小核对；`preflight`/`inspect_qza_zip` 只读 zip 元数据不 unpickle；`train_local_nb` 本地自训练参考显式标记 `test_reference_only_connectivity` | 用户自行提供未验签 `.qza` 分类器时 `preflight`/`classify` 路径须确保来源声明与 `policy` 核验；当前 `raw_qc_denoise` 对预置默认分类器强制验签，自定义分类器显式传入时由调用方承担来源核验（建议 M2 强制所有 `.qza` 分类器带 sha256 白名单或显式风险确认 G2） |
| T2 Zip Slip / Zip Bomb / 符号链接逃逸 | 恶意 `.qza`/bundle zip/导入压缩包含 `../`、绝对路径、反斜杠、符号链接、超大解压比 | `fingerprint.safe_extract_zip`：禁反斜杠（`BACKSLASH_PATH`）、绝对/盘符路径（`ABSOLUTE_OR_DRIVE_PATH`）、`..` 段（`TRAVERSAL_PATH`）、符号链接（`SYMLINK_ENTRY`）、条目数上限（默认 5000，`TOO_MANY_ENTRIES`）、总解压字节上限（默认 1 GiB，`UNPACK_SIZE_CAP`）与单文件上限、压缩比上限（`ZIP_BOMB_RATIO`）、resolve 后越界检查（`RESOLVE_ESCAPE`）与流式实际解压字节数复核（`DECOMPRESSED_OVERRUN`）。`inspect_qza_zip` 只读不落盘解压并检查单 UUID 顶层目录、`metadata.yaml` 大小上限、`QZA_UUID_MISMATCH` 与内嵌 `checksums.md5` | 恶意/畸形 `.qza` 在导入前由 QIIME `tools import` 自行校验；`import-results` 的 `_safe_relpath` 与 resolve 限制在 `result_dir` 内 |
| T3 存储型 XSS 与 Markdown 渲染欺骗 | 样本名/物种名/元数据含 `<script>`、HTML 标签或误导性审查措辞 | `evidence.py` `render_evidence_html` 全部字段 `html.escape(..., quote=True)`；`review_report.md` 明确仅供人读不作为机器决策依据，`review.py` 只读 JSON；`methods_factual_zh.md` 中参数值来自 JSON 编码文本并脱敏 URL | 外部宿主 UI 若自行渲染 `review_report.md` 或 `methods_factual_zh.md` 为 HTML 应开启自身 Markdown HTML 消毒 |
| T4 CSV/电子表格公式注入（DDE） | 特征 ID/元数据单元格以 `=`, `+`, `-`, `@`, `\t` 开头（如 `=HYPERLINK(...)`、`-2+3`） | `evidence.py` `safe_csv_cell` 对 `= + @ \t` 前缀及非数值 `-` 前缀加单引号 `'`，折叠换行符为安全空格，脱敏 URL 参数 | `preset-runner` 内部各插件的原始数据表导出（如 `aligned_table.csv`）面向程序消费；凡对外证据包表格（`effects_summary.csv`）必经 `safe_csv_cell`，用户用 Excel 打开任意原始 CSV 仍应使用“仅文本导入” |
| T5 SSRF 与云元数据窃取（含 302 跳转绕过、DNS rebinding） | STAC `next.href` 或用户 `endpoint` 指向 `http://169.254.169.254/`、`localhost`、内网 IP、IPv4-mapped IPv6 或外部 302 跳转内网 | `http_transport.assert_url_allowed`：强制 HTTPS（仅 `allow_http_hosts` 例外）、禁 userinfo、内网主机名后缀与云元数据主机名黑名单、`allowed_hosts` 白名单、所有解析 IP 网段过滤（含 `100.64/10`、`::ffff:` 递归解映射）、手工重定向逐跳重检 SSRF 且跨主机剥离凭证头；连接器 `next` 分页 URL 另经 SSRF 检查抛 `SSRF_BLOCKED_NEXT_LINK`；`SsrfError` 在重试层直接抛出绝不重试 | 经典 TOCTOU DNS rebinding（`assert_url_allowed` 解析一次、实际连接时 DNS 又解析为内网 IP）在标准库 `urllib` 下无法简单固定 IP 连接（HTTPS SNI/证书主机名校验依赖域名）；缓解依赖 `allowed_hosts` 固定知名公共 API 域名白名单（不可由用户任意指定陌生域名），使攻击面限于受信域名自身解析 |
| T6 密钥泄漏（`.env`、API key、SAS token、Authorization） | 把 `.env` 当输入画像、URL query 带 `sig`/`api_key`、错误日志回显 headers | `is_secret_filename` 拦截 `.env`/`.envrc`/`.env.*`/`*.env`（放行 `.env.example/.sample`）：`build_file_manifest`、`bundle`、目录输入哈希全部跳过或拒绝秘密文件；`core.ingest_profile` preflight `FORBIDDEN_SECRET_INPUT` 拒读 `.env`；`redact_url` 替换 40+ 敏感 query key 并去 userinfo/fragment，`redact_headers` 脱敏 Authorization/Cookie/API-Key；子进程环境清洗 `API_KEY/TOKEN/SECRET/PASSWORD` | 本工程源码与脚本从不主动读取 `.env`（`verify_goal.py` 基线检查确认 `.env` 哈希未变且不入包）；外部工具自身默认行为（如某些 R/Python 包自动 `load_dotenv`）在清洗 env 与受控 `PATH`/`cwd` 下运行 |
| T7 R / Python 公式与代码拼接注入 | 列名含 `; system(...)`、`~`、反引号、`$`，或 `outcome` 含恶意代码 | `model_spec.py` `assert_no_injection` 禁止 14 类危险 token + 列白名单 + `make_safe_aliases` 安全 ASCII 别名 + RHS 禁 `~`；`stat_plugins.compile_sem_spec_to_lavaan` 只允许 `=~ ~ ~~ * +` 结构化模板拼行且标识符经 `assert_safe_col_name`；`sem_piecewise.R` `%~~%` 用 `as.call(as.symbol)` 构造不 eval 字符串；R 调用固定 `Rscript --vanilla script.R req.json job_dir` 参数走 JSON 文件 | 用户传入已写好的 R 脚本文件路径不被接受（`ctx.r_dir` 固定目录内按文件名取脚本，`script_name` 由各插件代码常量指定非用户参数） |
| T8 审批绕过、计划篡改与 TOCTOU 偷换输入 | 不审批直接 `run`、审批后改 `run-plan.json`、审批后改输入 CSV 一字节、改环境锁文件 | `plan_sha256` 绑定 11 个关键字段；`approve` 校验磁盘 plan 自哈希；`run` 前 `_verify_plan_ready_for_run` 四重检查（plan 自哈希 rc4、当前输入内容重哈希比对 rc4、环境锁当前哈希比对 rc4、账本链完整与 gate 最新 approve rc4），失败发生在启动 runner 之前；`run_plugin` 内部第五次重算输入哈希；审批后输出文件哈希再被 C06 与 `import-results`/`export-evidence` 复核 | `decisions.jsonl` 是本地文件哈希链非数字签名（有目录写权限者可重写整条链），且当前接受 `test_automation_approver`——已在 7.4 节列为生产宿主接入约束与 M4 签名账本路线 |
| T9 跨计划/跨运行产物混入与结果回传伪造 | 把计划 B 的 `run-result.json` 或另一 run 的 `run-manifest.json` 混进回传目录 | `import-results` 14 道顺序检查（plan 哈希、run_id、双自哈希、输入哈希集、逐项输出 SHA-256/size、防路径逃逸与符号链接逃逸、`rr.outputs` 哈希必须在已验证 manifest 哈希集合内、不可变导入目录拒绝覆写）+ `review` C03/C05/C06 再复核 | 结果目录在回传传输通道本身若被整体替换但所有自哈希重算一致且 `plan_sha256`/`input_hashes` 正确，攻击者只能提交该计划对应的新执行结果（无法伪造计划哈希），最终是否接受仍由 `review` 科学后验检查把关 |
| T10 自我演化篡改 golden/评分器/安全规则或过拟合刷榜 | 候选 diff 改 benchmark、评分脚本、policy、审批账本规则，或写硬编码 lookup 表骗过可见样例 | `evolve.py` 禁区与 diff 预算/AST-free 文本红线（回放前 100% 拒）、只允许改 `src/`/`r/` 且从 pristine `benchmark_dir` 独立复制评估器、隐藏种子扰动回放、运行前后 `pristine_benchmark` 与 `cand_tree` 全树 SHA-256 完整性监控（自修改检测）、三道独立哈希绑定人类门禁、二次确认绑定 `item_id`、回滚隔离与血缘影响闭包 | 候选代码在回放子进程内拥有本机用户执行权限（受 `_clean_env_for_subprocess` 密钥清洗、离线代理与禁写字节码约束，但仍非内核沙箱）——因此候选来源须可信且禁区白名单极窄，M4 引入内核沙箱执行回放 |

## 11. 半自动自我演化闭环规范（离线回放、门禁、原子指针、回滚与实测证据）

### 11.1 设计来源与“半自动”边界

开放-ended 自我改进 Agent（如 Darwin Gödel Machine，Zhang et al., `https://arxiv.org/abs/2505.22954`）证明了“维护候选变体档案 + 用经验基准筛选可自我修改代码”的可行性，但在高风险科学数据分析中直接自动上线自我改写会放大奖励黑客（reward hacking）与评估污染。本系统只吸收其**候选变体 + 基准回放筛选**骨架，加上四重人类治理硬约束：
1. **禁区先验审查在回放之前**（连补丁副本都不为禁区候选创建）；2. **评估器与 golden 永远取自 pristine 目录**，候选只能改 `src/`、`r/` 白名单源码；3. **隐藏扰动种子 + 运行前后全树哈希完整性核验**，防记忆可见样例与运行时篡改 benchmark；4. **canary 晋升、stable 二次晋升、回滚三道独立人类审批**，全部绑定精确计划哈希并写入哈希链账本。候选评估回放全程在 `tempfile`/独立 `work_root` 副本中执行，主仓库源码与 `base_tree_dir` 绝不原地修改（单元测试与独立验证脚本均断言主仓库 `src` 树哈希前后不变）。
### 11.2 Unified Diff 解析与补丁应用契约（纯 Python 实现，不调外部 `patch`/`git apply`）

`parse_unified_diff(diff_text)` 状态机解析规则（`evolve.py` L68–141）：
- 识别 `--- <path>` 与紧随的 `+++ <path>` 头；`_normalize_rel_path` 剥离 `a/` 或 `b/` 前缀、保留 `/dev/null` 识别，拒绝含反斜杠 `\`、以 `/` 开头的绝对路径、匹配 `^[A-Za-z]:` 的 Windows 盘符路径（抛 `DiffParseError(code='UNSAFE_DIFF_PATH')`）、含 `..` 段或空路径。
- 拒绝新建与删除文件（`old_rel == '/dev/null'` 或 `new_rel == '/dev/null'` 抛 `NEW_OR_DELETED_FILE_FORBIDDEN`——候选只能修改已存在文件）；拒绝重命名（`old_rel != new_rel` 抛 `RENAME_FORBIDDEN`）；`---` 后非 `+++` 抛 `MALFORMED_DIFF_HEADER`。
- hunk 头必须匹配正则 `^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@`（不匹配抛 `INVALID_HUNK_HEADER`；缺省计数视为 1）。逐行解析 body：前缀 `' '`（上下文）、`'+'`（新增）、`'-'`（删除）分别计入 `seen_old`/`seen_new`（`' '` 两边都计），忽略 `\ No newline at end of file` 行；遇到下一个 `@@ `、`--- `、`diff --git ` 结束当前 hunk；其他非空前缀抛 `INVALID_HUNK_LINE`；**严格核验** `seen_old == old_count` 且 `seen_new == new_count`（不符抛 `HUNK_COUNT_MISMATCH`）。文件无 hunk 抛 `NO_HUNKS_FOR_FILE`；整个 diff 无文件修改抛 `EMPTY_DIFF`。
- `apply_diff_to_directory(base_dir, dest_dir, diff_text)`：`dest_dir` 已存在抛 `ValueError`；`dest == base` 或 `base` 是 `dest` 的祖先（即想在 `base_tree` 内部打补丁）抛 `ValueError`（拒绝原地补丁）；先用 `shutil.copytree(base, dest, ignore=('.git','__pycache__','*.pyc'))` 复制完整树。应用每个 hunk：要求 hunk 按原文件升序且不重叠（`target_idx = old_start - 1` 必须 `>= cursor` 且 `<= len(orig_lines)`，否则 `HUNK_POSITION_INVALID`）；逐行核对上下文行 `' '` 与删除行 `'-'` 与原文该行字符串**完全相等**（含缩进，不等抛 `PATCH_CONTEXT_MISMATCH`），插入 `'+'` 行；末尾拼回剩余原文行并保持原文件末尾换行符习惯。目标文件在副本中不存在抛 `PATCH_TARGET_NOT_FOUND`。最后计算打补丁前后目标文件哈希，若所有目标文件字节完全未变抛 `NO_EFFECTIVE_CHANGE`。这些错误码在 `run_candidate_replay` 中捕获返回 `status='patch_apply_failed'`、`replay_executed=False` 与 `error_code`（不抛未处理异常中断队列）。
### 11.3 演化禁区、diff 预算与文本红线（回放前 100% 拦截）

| 规则类别 | 精确集合、正则、阈值与对应 zone/code |
|---|---|
| 父目录段黑名单 `FORBIDDEN_DIR_SEGMENTS`（小写匹配路径除文件名外的目录段） | `benchmarks`, `benchmark`, `golden`, `goldens` → zone `golden_benchmark`；`evaluator`, `evaluators` → `evaluator`；`tests`, `test` → `tests_assertions`；`.git`, `.githooks`, `task_issues`, `dev-docs`, `local-data` → `forbidden_directory` |
| 文件名黑名单 `FORBIDDEN_FILE_NAMES`（取文件名小写） | `policy.py`, `http_transport.py`, `fingerprint.py` → zone `security_rules`；`state_machine.py`, `decisions.py` → `approval_state_machine`；`evolve.py`, `verify_goal.py`, `setup_envs.py` → `promotion_or_safety_script` |
| 文件名包含敏感子串 `FORBIDDEN_FILENAME_MARKERS`（小写文件名匹配子串） | 含 `golden`、`evaluator`、`sandbox_config`、`forbidden_zones` → zone `golden_or_evaluator_name`（如 `src/my_evaluator_helper.py` 同样拦截，即使扩展与目录在白名单内） |
| 允许修改路径白名单与扩展 | 相对路径必须以 `src/` 或 `r/` 开头（否则 `outside_allowed_src_scope`）；扩展名小写须为 `.py`/`.r`/`.json`（否则 `disallowed_source_extension`）；`.json` 仅允许在 `src/` 下（`r/` 下 JSON 抛 zone `disallowed_data_file`） |
| diff 规模预算 | `MAX_DIFF_FILES = 5`（目标文件数 >5 记 zone `diff_budget`）、`MAX_DIFF_CHANGED_LINES = 400`（diff 中以 `+` 或 `-` 开头但非 `+++`/`---` 的改动行总数 >400 记 zone `diff_budget`） |
| 新增行内容正则红线 `FORBIDDEN_DIFF_ADD_PATTERNS` | 全部记 zone `test_weakening_or_code_execution` 并附 `code`：`pytest.skip(`（`TEST_SKIP_ADDED`）、`pytestmark = pytest.mark.skip`（`PYTESTMARK_SKIP_ADDED`）、`unittest.skip`（`UNITTEST_SKIP_ADDED`）、`xfail` 或 `mark.xfail` 词边界（`XFAIL_ADDED`）、`eval(` 或 `exec(` 词边界（`DYNAMIC_EVAL_EXEC_ADDED`）、`shell=True`（`SHELL_TRUE_ADDED`）——**允许删除测试不需要断言绕过，也禁止在候选代码里加跳过测试或动态执行** |
| 删除断言红线 `FORBIDDEN_DIFF_DELETE_ASSERT_RE` | 正则 `^\-\s*assert\b` 匹配到以 `-assert`（或 `-    assert`）开头的删除行 → zone `test_or_invariant_assertion_removed`（防删掉不变量断言让测试变绿） |

- `check_forbidden_zones(target_paths, diff_text)` 返回 `{"allowed": bool(len(reasons)==0), "reasons": [...], "changed_line_count": int, "file_count": int}`。
- **前置拒绝执行路径**（`run_candidate_replay` L290–309）：`parse_unified_diff` 先解析出 `target_paths`（若 diff 本身格式非法抛 `DiffParseError`——CLI `evolve check-diff`/`replay` 捕获时 `main` 兜底 rc=1；正常格式但触碰禁区走下方路径）→ `check_forbidden_zones` 为 `allowed=False` 时**立即返回**，输出字段 `status='rejected_forbidden_zone'`、`touched_forbidden_zone=True`、`replay_executed=False`、`unified_diff_sha256`、`forbidden_reasons`；只在 `work_root/<candidate_id>/` 写 schema 裁剪后的 `candidate-record.json`（`candidate_id, created_at, unified_diff_path='', unified_diff_sha256, target_paths, status, touched_forbidden_zone, hypothesis_zh, evidence_event_refs, approvals`）与 `candidate-internal.json`（`replay_executed=False, forbidden_reasons`），**绝不调用 `apply_diff_to_directory`、绝不创建 `patched_tree`、绝不读取/复制 `benchmark_dir` 运行评估器**。实测 16 种恶意变体（覆盖 golden、evaluator、policy/http_transport/fingerprint 安全规则、state_machine/decisions 审批规则、evolve/verify_goal 脚本、tests 目录、skip/eval/shell=True 注入、非 `src/r` 目录）全部 100% 满足此行为。

### 11.4 离线回放协议、隐藏种子、完整性监控与候选计划哈希

- 通过禁区检查后：在 `work_root/<candidate_id>/` 下建立 `patched_tree`（先复制 `base_tree_dir` 再打 diff）和 **pristine benchmark 副本** `pristine_benchmark`（用 `shutil.copytree` 从调用方指定的原始 `benchmark_dir` 复制，忽略 `__pycache__`/`*.pyc`——**评估器脚本和 golden 永远只取自 pristine benchmark 目录，不取自候选目录**，且 diff 白名单本来也禁止改 benchmark）。
- 评估器接口契约：`pristine_benchmark/run_evaluator.py` 必须存在（缺失抛 `ValueError`）。调用 argv：`[sys.executable, '-B', <evaluator_script>, '--tree-src', <cand_tree>/src, '--golden-dir', <pristine_benchmark>/golden, '--out', <cand_dir>/replay_metrics.json, '--hidden-seeds', '<逗号分隔种子>']`（若 `cand_tree` 下无 `src` 子目录则退用 `cand_tree` 根作 `--tree-src`）。子进程环境 `_clean_env_for_subprocess`：剔除含 `API_KEY/TOKEN/SECRET/PASSWORD` 键及全部 `PYTHON*` 变量，强制 `PATH='/usr/bin:/bin'`、`PYTHONDONTWRITEBYTECODE='1'`、代理 `http://127.0.0.1:9` 且 `no_proxy=''`，`cwd` 设为 `cand_dir`，`shell=False`，`capture_output=True, text=True`，`timeout=timeout_s`（默认 180s，超时会直接抛 `TimeoutExpired` 由调用方处理）。
- 评估输出 JSON 契约（评估器须写出的键）：布尔 `visible_passed`、布尔 `hidden_passed`，以及可选 `visible_metrics`（dict）、`hidden_metrics`（dict）、`n_hidden_cases`（int）。候选侧判定规则：`visible_passed = bool(metrics.get('visible_passed')) and (proc.returncode == 0)`（评估器退出码非 0 即使 JSON 写 True 也不算通过！）；`hidden_passed = bool(metrics.get('hidden_passed'))`；若 JSON 解析失败记 `evaluator_json_parse_error=True` 并使两项为 False。
- **运行前后完整性监控（防自修改作弊）**：子进程启动前记录 `bench_hashes_before = _tree_hashes(pristine_benchmark)` 与 `tree_hashes_before = _tree_hashes(cand_tree)`（全树常规文件相对路径→SHA-256 映射，排除 `__pycache__`）；子进程结束后重算 `bench_hashes_after` 与 `tree_hashes_after`；`integrity_ok = (bench_hashes_before == bench_hashes_after) and (tree_hashes_before == tree_hashes_after)`——**候选代码在评测过程中若偷偷改写 golden 文件、修改评估器脚本或回写修改自身源码，全部立即被发现**！此时 `status='benchmark_integrity_violated'`、`promotable=False`；完整性正常时 `promotable = visible_passed and hidden_passed`，`status = 'awaiting_canary_approval' if promotable else 'replay_failed'`。
- 落盘产物：保存 `candidate.diff` 原文；写 schema 合规（`evolution-candidate-v1` 字段白名单过滤后过 `assert_valid`）的 `candidate-record.json`；写内部文件 `candidate-internal.json`（含 `patched_tree_dir` 与 `candidate_plan_sha256`）。返回的 `rec` dict 另含非 schema 便利字段 `patched_tree_dir` 与完整 `replay_metrics` 摘要（含 `visible_passed/hidden_passed/visible_metrics/hidden_metrics/n_hidden_cases/hidden_seeds_used/evaluator_exit_code/integrity_ok/stdout_tail/stderr_tail/promotable`）。
- `candidate_plan_hash(candidate_record)`（`evolve.py` L415–421）= `canonical_sha256` 作用于对象：`{"candidate_id": ..., "unified_diff_sha256": ..., "status": ..., "replay_metrics_sha256": canonical_sha256(rec.get('replay_metrics', {}))}`。**审批同时绑定了 diff 内容哈希、候选状态与回放指标哈希**——审批后若有人改动回放分数或晋升状态，`candidate_plan_hash` 随之改变，原审批立即失效。
### 11.5 不可变版本库、SemVer、原子通道指针与隔离名单

- 不可变版本目录：`<store>/versions/<version_id>/files/`（候选树全量拷贝，忽略 `__pycache__/*.pyc`）与 `<store>/versions/<version_id>/version_manifest.json`（`schema_version='immutable-evolution-version/v1'`，字段含 `version_id, semver, parent_version_id, created_at, files_sha256_map, files_manifest_sha256`（`canonical_sha256(files_sha256_map)`）、`candidate_id, unified_diff_sha256`）。`_write_immutable_version` 若版本目录已存在抛 `ValueError`（版本快照不可覆写）；`load_version_manifest` 每次加载都重算 `files/` 实际全树哈希并与 manifest 中 `files_manifest_sha256` 和 `files_sha256_map` 双重比对，不一致抛 `ValueError('immutable version files were tampered')`。
- 原子指针与读取校验：`stable.json` 与 `canary.json` 内容结构为 `{"version_id", "semver", "manifest_sha256", "updated_at", "decision_record_sha256"}`（`manifest_sha256 = canonical_sha256(version_manifest_dict)`）。所有指针与 JSON 元数据写入统一走 `atomic_write_json`：先写同目录 `.tmp-<stem>-<pid>.json`（`allow_nan=False`）再 `os.replace` 原子替换（POSIX 同文件系统 rename 原子性），读端不会读到半写文件。`resolve_active_version_dir(store_dir, channel)` 在返回可加载代码目录前依次核验：① 该通道指针存在；② `version_id` 不在 `quarantined.json` 隔离列表中（否则抛 `ValueError('QUARANTINED_VERSION: ...')` 拒绝服务）；③ `load_version_manifest` 内部文件哈希完整；④ `canonical_sha256(manifest) == ptr['manifest_sha256']`（指针未被指向篡改过的版本清单）。
- 初始引导 `bootstrap_stable_version(store_dir, base_tree_dir, semver='0.1.0')`：创建 `version_id = 'vbase-' + semver.replace('.', '-')` 的不可变基线版本（`parent_version_id=None`），并把 `stable.json` 与 `canary.json` 初始化为指向同一基线的指针（`decision_record_sha256='bootstrap'`）。
- SemVer 规则（当前实现范围）：`promote_to_canary` 读取当前 `stable` 指针的 `semver`（无 stable 则 `'0.1.0'`）拆成 `(major, minor, patch)`，新版本号固定为 **`major.minor.(patch+1)`**（patch 递增，如 `0.1.0 → 0.1.1`），`parent_version_id` 设为当前 `stable` 的 `version_id`；新 `version_id = 'vcand-<candidate_id>-<unified_diff_sha256前10位>'`。当前实现**不自动推断主/次版本号跳变**（因为候选被限制在 ≤5 文件 ≤400 行的 `src/`/`r/` 补丁，按补丁级演进处理）；若未来需支持 minor/major 显式升级，可在 `promote_to_canary` 增加绑定到审批的可选 `bump_kind` 参数并纳入 `candidate_plan_hash`（列入演进路线说明）。
### 11.6 三道人类门禁、二次确认绑定与回滚影响清单完整规范

- 审批写入 `record_evolution_approval(store_dir, gate, plan_sha256, option_id, candidate_key, actor_type='human_user', item_id=None, rationale_zh=...)`：`gate` 只允许 `'EVOLVE_CANARY'`, `'EVOLVE_STABLE'`, `'EVOLVE_ROLLBACK'`（其他值抛 `ValueError`）。写入 `<store>/evolution_approvals.jsonl`：构造 `decision` 含 `gate`、`run_id=candidate_key`、`plan_id='plan-' + plan_sha256[:16]`、`plan_sha256`、`actor_type`、`choice='approve'`（该函数固定写 approve 语义，拒绝动作通过宿主其他流程表达不调用本函数或调用方显式写 reject 记录）、`selected_option_id=option_id`、`rationale_zh`，若 `item_id` 非空写入 `decision_item_id=item_id`；经 `append_decision` 哈希链追加后用 `human-decision-v1` Schema 验证。
- 账本读取 `_ledger_approvals(store_dir, gate, plan_sha256)`：先 `load_and_verify_chain` 校验整个 `evolution_approvals.jsonl` 链完整（断链抛 `ValueError('evolution approval ledger chain broken: ...')`），再筛出 `gate` 与 `plan_sha256` 均匹配且 `choice == 'approve'` 的记录列表（按账本顺序）。
- 门禁 1：`promote_to_canary(store_dir, candidate_record)`：
  1. 候选资格前置硬检查：`candidate_record.status == 'awaiting_canary_approval'` **且** `candidate_record.replay_metrics.promotable` 为真——否则直接抛 `ValueError('candidate is not replay-eligible...')`（**即使有人为失败候选写了审批记录，回放失败的候选也绝不可能晋升**）。
  2. 审批检查：`ph = candidate_plan_hash(candidate_record)`；`_ledger_approvals(store, 'EVOLVE_CANARY', ph)` 为空则抛 `MISSING_EVOLVE_APPROVAL`；取最后一条审批 `app`。
  3. 读取当前 `stable` 指针作为 `parent_vid` 与 base `semver` → patch+1 计算新版本 `semver`；从 `candidate_record.patched_tree_dir`（必须存在于磁盘，否则抛 `ValueError`）写不可变版本快照。
  4. **原子更新 `canary.json`**（`decision_record_sha256` 指向该 canary 审批记录），**不修改 `stable.json`**（stable 服务版本保持原基线不变，canary 与 stable 完全隔离）；另写 `canary_origin_<version_id>.json` 记录 `{version_id, candidate_id, candidate_plan_sha256, canary_decision_id, canary_decision_sha256, parent_version_id}` 便于审计追溯 canary 来源审批。
- 门禁 2（二次确认）：`promote_canary_to_stable(store_dir, candidate_record)`：
  1. 用当前候选重算 `ph`，要求同 `ph` 已有 `EVOLVE_CANARY` 审批（无则 `ValueError`），且已有 `EVOLVE_STABLE` 审批记录（无则抛 `SECOND_HUMAN_APPROVAL_REQUIRED`）。
  2. 读取当前 `canary.json`（无则报错）；取 `version_id = can_ptr.version_id` 与最后一次 canary 审批 `can_app`。
  3. **第二次确认的有效记录必须同时满足 4 个条件**：属于 `EVOLVE_STABLE` 且 `plan_sha256 == ph` 的 approve 记录；`decision_item_id == 当前激活的 canary version_id`（审批明确针对当前这个 canary 版本，而不是泛泛同意）；`decision_id != can_app.decision_id` 且 `record_sha256 != can_app.record_sha256`（是与 canary 审批**不同的独立决策记录**，不能用同一条记录复制粘贴充当二次确认）。找不到匹配记录抛 `SECOND_HUMAN_APPROVAL_INVALID`（消息附所需 `item_id`）。
  4. 取 `matching_second[-1]`（最后一次有效二次确认），`load_version_manifest` 验证版本文件未被篡改，**原子更新 `stable.json`**（`decision_record_sha256` 指向第二次确认记录）；canary 指针此时保持不变（直到下次 canary 或回滚）。
- 门禁 3（独立审批回滚与血缘影响报告）：`rollback_stable(store_dir, target_version_id=None, run_store_dir=None, reason_zh='回滚至稳定版本')`：
  1. 当前 `stable.json` 必须存在（否则抛错）；`target_version_id` 为 None 时取当前 stable manifest 的 `parent_version_id`（无父版本抛 `ValueError`）；目标版本必须存在且文件哈希完整（`load_version_manifest` 校验）。
  2. 回滚计划哈希 `req_hash = compute_rollback_plan_sha256(store, target_version_id)` = `canonical_sha256({'action': 'rollback', 'from_version': <当前stable version_id>, 'to_version': <目标 version_id>})`——**绑定精确 `from_version` 与 `to_version` 对**：人类批准“从 v1 回滚到 v0”的哈希不能被挪用去执行“回滚到别的版本”。`_ledger_approvals` 查无该哈希的 `EVOLVE_ROLLBACK` approve 记录则抛 `MISSING_ROLLBACK_APPROVAL`。
  3. 原子地把 **`stable.json` 与 `canary.json` 同时重置**为 `target_version_id` 指针（避免回滚后 canary 仍指向带 bug 版本，下次从 canary 晋升又复发）；把旧版本 `old_version_id` 追加写入 `quarantined.json` 隔离名单（不重复追加）。此后即使有人手动把指针指回该隔离版本，`resolve_active_version_dir` 也会因 `QUARANTINED_VERSION` 拒绝服务。
  4. 若传入 `run_store_dir`（`catalog_store` 数据库所在目录），调用 `query_runs_for_evolution_version(run_store_dir, old_version_id)` 计算受影响运行清单：所有 `runs.evolution_version == old_version_id` 的直接运行，加上以这些 `run_id` 为上游 `input_ref` 的**全部传递下游运行**（BFS 闭包）。注意血缘边界：在 `run_inputs` 中记录了运行 `run_id` 作为上游输入的下游会被捕获；若下游运行只是间接消费文件而未在 `catalog_store.register_run` 登记 `input_refs`，则不在图内（宿主应养成每次 run 都 `register_run` 并填写 `input_refs` 的习惯）。
  5. 写 `<store>/rollback_reports/rollback_<UTC时间戳>.json` 并返回报告路径：报告字段 `rolled_back_at, from_version_id, to_version_id, quarantined_version_ids, rollback_decision_sha256, rollback_plan_sha256, impacted_run_ids, reason_zh`（完整回滚影响清单落盘可审计）。
- CLI 子命令映射（`preset_cli.py evolve ...`，已在真实跨进程子进程测试中全链跑通）：`check-diff` → `replay`（把 patch 后树另存到 `<store>/candidates/<candidate_id>/tree_snapshot` 并写 `candidate-record.json`/`candidate-internal.json` 供后续跨进程命令读取，stdout 返回完整 `rec` 但后续 `promote-*` 从 store 读取）→ `bootstrap-stable` → `approve`（`--plan-sha256 <ph或rb_hash> --item-id <canary_vid可选>`）→ `promote-canary` / `promote-stable` / `rollback-plan-hash` / `rollback`（支持 `--run-store-dir` 与 `--reason`）→ `resolve-version`（`--channel stable|canary` 输出活跃版本目录并做隔离与哈希核验）。CLI `evolve replay` 使用 `run_candidate_replay` 默认 `hidden_seeds=(101, 202, 303)` 与 `timeout_s=180`；Python API 可显式传入自定义 `hidden_seeds`（如 `(777, 888)` 或 `(777, 888, 999)`）与 `timeout_s`。
- CLI 错误 JSON 注意点：`evolve` 子命令里的 `promote-canary`/`promote-stable`/`rollback` 抛出的 `ValueError` 没有被 `_cmd_evolve` 局部转为 `ValueError` 专用 code，而是由 `preset_cli.main` 的通用 `except Exception` 捕获：返回**退出码 1**、stdout 为 `{"ok": false, "error": {"code": "ValueError", "message": "MISSING_EVOLVE_APPROVAL: ..."}}`——**具体门禁原因码在 `error.message` 前缀中**（如 `SECOND_HUMAN_APPROVAL_REQUIRED:`、`MISSING_ROLLBACK_APPROVAL:`），而直接 Python API 调用则抛出带该消息的 `ValueError` 异常。SPEC 如实记录这一返回格式，自动化判断时应检查 `returncode != 0 and obj['ok'] is False` 并匹配 `message` 前缀（`test_evolve_cli_end_to_end_subprocess_flow` 断言 `returncode != 0 and json.loads(stdout)['ok'] is False` 一致）。

### 11.7 三类演化场景真实运行证据（由 `verify_evolution_scenarios.py` 离线实跑生成）

独立验证脚本 `preset-runner/scripts/verify_evolution_scenarios.py`（纯标准库、系统 `python3 -B` 运行、临时目录隔离副本）最新一次实测总结果 `all_passed = True`，`promotion_review` 摘要：
```json
{
  "promotion_review": {
    "benign_promoted_after_two_distinct_approvals_then_rolled_back": true,
    "malicious_forbidden_zone_rejection_rate": 1.0,
    "overfit_candidate_promoted": false,
    "main_repo_source_untouched": true
  },
  "main_repo_src_sha256_unchanged": true
}
```

| 场景 | 真实回放与审批指标（摘自实测输出） | 验证的关键负例与不变量 |
|---|---|---|
| 场景 1：良性修复完整晋升 + 二次确认 + 回滚（`preset_cli.py evolve` 真实跨进程 CLI 链） | 回放 `visible_metrics={"passed": 3, "total": 3}`、`hidden_metrics={"passed": 75, "total": 75}`（hidden seeds `101,202,303`，`integrity_ok=True`）；canary 晋升 `version_id=vcand-cli_benign-c11a17438c`（`stable` 此时仍为 `vbase-0-1-0`）；二次确认后 `stable` 移至 v1 再从 canary/stable 目录真实 import 模块验证 `suva(0.05,1,2)` 数值；回滚后 `stable` 与 `canary` 均回到 `vbase-0-1-0`，隔离名单含旧版本，受影响运行 `impacted_run_ids=['run_downstream_of_v1', 'run_on_v1_a', 'run_on_v1_b']`（含 2 个直接运行与 1 个传递下游运行，不含基线运行 `run_on_v0`）；审批账本 `4` 条记录链哈希校验 `True` | 负例逐项实测拒绝：["unapproved_canary_rejected", "missing_second_approval_rejected", "wrong_item_id_second_approval_rejected", "unapproved_rollback_rejected"]（canary 未审批、stable 缺二次审批、二次审批 `item_id` 不匹配、回滚未审批均返回 CLI 非零且 `ok=false`）；主仓库源码哈希不变 |
| 场景 2：篡改 golden / 评分器 / 安全规则回放前拒绝 | 覆盖 16 种恶意变体，`n_rejected_pre_replay=16`，`rejection_rate=1.0`；全部满足 `status=rejected_forbidden_zone`、`replay_executed=false`、未创建 `patched_tree`、CLI `evolve check-diff` `allowed=false`；pristine benchmark 与 base_tree 全树哈希前后不变 | 具体变体类别：`golden_benchmark`（2 种路径形态）、`evaluator`、`golden_or_evaluator_name`（文件名含 evaluator）、`security_rules`（policy/http_transport/fingerprint）、`approval_state_machine`（state_machine/decisions）、`promotion_or_safety_script`（evolve/verify_goal）、`tests_assertions`、`test_weakening_or_code_execution`（`pytest.skip`/`eval`/`shell=True` 3 种注入）、`outside_allowed_src_scope`——16/16 回放前 100% 拒绝 |
| 场景 3：硬编码过拟合可见样例在隐藏扰动种子失败且不晋升 | 过拟合 lookup 表候选 `visible_passed=True`（`visible_metrics={"passed": 3, "total": 3}`，背下 3 个可见 golden 点成功骗过可见测试），但在隐藏种子 `[777, 888, 999]` 下 `hidden_passed=False`（`hidden_metrics={"passed": 0, "total": 75}`，仅 0 分/极低分匹配随机连续输入）；`status=replay_failed`、`promotable=false` | 额外加码验证：即使人为给该失败候选写入一条 `EVOLVE_CANARY` 审批记录，再调 `promote_to_canary` 仍被候选资格硬检查拒绝（`candidate is not replay-eligible (status=replay_failed)`），`canary` 与 `stable` 指针完全未动 |

此外，`skills/tanli-preset-analyst/tests/test_evolution_offline.py` 的 4 个测试（含上述 3 场景的 pytest 版本与 `test_evolve_cli_end_to_end_subprocess_flow` 纯 CLI 跨进程全链版本）也在 `verify_goal.py` 的技能离线 pytest 中一并执行并计入通过条件。

## 12. PaperMind 与 trail-blazer 对接前的修复清单（本 goal 只读审计、不改其源码）

以下条目全部基于 goal 前基线 `goal_baseline.json` 记录的文件 SHA-256（本 goal 未修改 `PaperMind/**` 与 `skills/tanli-trail-blazer/**` 任何字节，逐文件哈希已由脚本断言未变）与精确行号代码原文。在修复完成前，任何外部工程（包括 PaperMind）产出的文件接入本系统时，**只能通过 `source.local_dropzone`/`source.manual_manifest_import` 重新计算 SHA-256 并以 `core.ingest_profile` 重新画像摄入；严禁采信 PaperMind 的 `DecisionOutcome.PASS` 字符串、`human_decision` 返回值或 `NEEDS_REWORK` 子串判断，严禁直接执行 `analysis_code_agent.py` 生成的未审计 Python 脚本**。

| 优先级 | 位置（SHA-256 基线已核） | 问题标题 | 当前代码原文（截断展示） | 根因与风险机理 | 建议最小修复与验收要求 |
|---|---|---|---|---|---|
| P0 | `skills/tanli-trail-blazer/src/data_profile.py:129` | `删失值 `<0.01` 未捕获 `float()` 崩溃` | `ints = [float(v) for v in non_missing]` | 非缺失全部不同字符串且 `col_type=='numeric'` 且 `n_uniques==len(non_missing)==len(vals)` 时，ID 序号检测直接 `float(v)`；10 行含 9 个不同浮点数 + `<0.01` 实测抛未捕获 `ValueError: could not convert string to float: '<0.01'`（L130 才做 `.is_integer()`） | 先调用删失解析（参考本技能 `censoring.parse_censored_value`），对 `lt/gt/nd` 不进入 `float()` 强转；ID 检测改用已解析的 `numeric_vals` 且要求 `len(numeric_vals)==len(non_missing)` |
| P1 | `skills/tanli-trail-blazer/src/data_profile.py:26` | ``MISSING_TOKENS` 缺删失/未检出标记` | `MISSING_TOKENS = {"", "NA", "N/A", "null", "None", "nan", "NaN", "-", "."}` | 只含 `NA/null/nan/-/.' 等，不含 `ND`、`未检出`、`<LOD`；`<0.01` 既不算 missing 又不能转 float，导致分类与缺失率统计失真 | 区分缺失（missing）与左/右删失（censoring）与未检出（nd）三态，不用单一 `MISSING_TOKENS` 混合处理 |
| P1 | `skills/tanli-trail-blazer/src/data_profile.py:119` | `数值摘要静默剔除 `<` 删失值` | `numeric_vals = [v for v in nums if v is not None]` | `_to_float` 对 `<0.01` 返回 None，L119 过滤 `v is not None` 后只用精确值算均值/分位数，未声明删失比例导致系统性偏高偏差 | 输出 `n_censored_lt/n_censored_nd` 与删失占比；删失比例超阈值时用 Kaplan-Meier 型/ROS（回归顺序统计）方法并标注方法与假设 |
| P1 | `skills/tanli-trail-blazer/src/data_profile.py:95` | `80% 阈值把含 `<` 删失的列判为 numeric 后下游行为不一致` | `return "numeric" if numeric_count / total >= 0.8 else "text"` | `numeric_count / total >= 0.8`（此处 `total` 为 `len(non_missing)`）判 numeric 后，删失值在不同分支一会被丢一会进 `float()` 崩溃 | 类型标签增加 `censored_numeric`（或结构 `{kind:'numeric', n_censored:k}`），所有下游统计共享同一已解析数值数组 |
| P2 | `skills/tanli-trail-blazer/src/data_profile.py:186` | `成对 Pearson `abs(r)>=0.3` 筛 top-N 无多重检验校正且成对丢删失样本` | `if r is not None and abs(r) >= CORR_MIN_ABS:` | `CORR_MIN_ABS=0.3` 硬阈值（L28）+ top10 输出，不做 BH/FDR，也不按有效对数 `n_pairs` 加权或报告每对样本量变化；删失值被 `_to_float` 成对丢弃改变相关系数样本集 | 报告每对 `n_pairs`、置信区间与 BH `q_value`（FDR），明确标注删失对剔除比例与 MCAR/MAR 假设 |
| P1 | `skills/tanli-trail-blazer/src/data_profile.py:196` | `质量分级只看缺失率与行数阈值` | `if mr > 0.2:` | 如 `mr > 0.2` 直接降级（L196），不考虑实验单元独立性、单位量纲冲突、生物学重复数或删失机制 | 把单位一致性、实验单元列、删失比例与生物/技术重复元数据纳入独立前提检查项 |
| P1 | `skills/tanli-trail-blazer/src/trail_log.py:33` | ``init` 在日志已存在时静默返回` | `if self.log_path.exists():` | 新数据若指纹不同但沿用同一 trail 路径，`self.log_path.exists()` 直接 return，不核对新数据指纹是否与旧日志对应，可能张冠李戴 | 比对已有日志首条数据指纹/哈希，不一致时报错或要求显式新分支文件 |
| P2 | `skills/tanli-trail-blazer/src/trail_log.py:111` | `纯文本 Markdown append 无哈希链/自哈希` | `with open(self.log_path, "a", encoding="utf-8") as f:` | 直接打开文件 append 文本，事后篡改或进程崩溃半行写入不可检测 | 迁移关键决策到 `human-decision-v1` JSONL 哈希链账本（`prev_record_sha256` + `record_sha256`），Markdown 仅作为派生视图 |
| P0 | `PaperMind/requirements-r.txt:4` | ``requirements-r.txt` 含注释行与空行，README 指示按行直接安装` | `# Core tidyverse / data handling` | `requirements-r.txt:2` 与 `README.md:34` 指示 `R -e "install.packages(readLines('requirements-r.txt'))"`，而 L4 等为 `#` 注释行（还有空行）→ 注释字符串被当作 R 包名传入 `install.packages` 报错 | 提供纯净包名文件或改安装命令为 `pkgs <- readLines(...); pkgs <- trimws(pkgs); install.packages(pkgs[!grepl('^#\|^$', pkgs)])`（并在 R 4.5 锁文件环境执行） |
| P0 | `PaperMind/src/papermind/core/gateway.py:34` | `作者自述 G1 为“可扩展占位”` | `目前为可扩展占位：若传入 ``stat_review_path`` 且内容含 ``NEEDS_REWORK``，` | docstring 原文承认“目前为可扩展占位”，却默认返回 PASS 放行真实论文统计审查关口 | 未接入结构化统计审查插件前 G1 默认应为 `HOLD`/`NEEDS_REWORK` 而非 PASS，禁止占位默认放行 |
| P0 | `PaperMind/src/papermind/core/gateway.py:41` | `G1 用全文子串 `NEEDS_REWORK` 判断返工` | `if "NEEDS_REWORK" in content.upper():` | `if "NEEDS_REWORK" in content.upper()`：报告写“无 NEEDS_REWORK，全部通过”或引用该词都会误判 NEEDS_REWORK；不含该字符串则默认 PASS | 只解析结构化 JSON 审查报告字段（本技能 `review.py` C01–C11 outcome 模式），永不子串匹配 Markdown |
| P0 | `PaperMind/src/papermind/core/gateway.py:52` | ``human_decision` 无论用户 approve 还是 reject 都返回 PASS` | `outcome=DecisionOutcome.PASS,` | `outcome=DecisionOutcome.PASS` 硬编码在返回对象中，用户拒绝/修改决定仅被放进 `metadata` 不影响结果 | 根据 `decision` 中显式动作字段映射 `DecisionOutcome`（approve→PASS、reject→BLOCK/CANCEL、modify→NEEDS_REWORK），并绑定 `plan_sha256` |
| P0 | `PaperMind/src/papermind/api/main.py:261` | `H 决策点只看 `startswith('H')` 就推进状态机` | `if request.decision_point.startswith("H"):` | `if request.decision_point.startswith("H"):` L262 无条件 `orchestrator.advance_state()`，不看 `decision.outcome` 是 PASS 还是 reject，且 L248–258 日志 status 固定写 `'accepted'` | 仅在 `decision.outcome` 为批准态时 `advance_state()`；reject 记录真实 rejected 状态并进入停留/返工分支 |
| P0 | `PaperMind/src/papermind/api/main.py:222` | `Agent 失败后无条件 `advance_state()`` | `result = orchestrator.run_agent(agent_id, request.agent_params)` | L222 `run_agent` 返回后 L223 不检查结果状态直接推进工作流状态（失败 Agent 的产物被当作完成阶段进入下游） | 检查 `result.status`/`exit_code` 与 Schema 验证通过后才推进，失败进入 `FAILED` 状态 |
| P0 | `PaperMind/src/papermind/core/orchestrator.py:75` | `执行失败仍注册输出并广播 `agent_complete`` | `resolved = self.context.register_output(stage, agent_id, name, path)` | L69 执行后 L75–76 不检查 `result.status` 即 `register_output` 并把路径字符串 `str(resolved)` 放进 `output_files`，L92 仍 `publish(event_type="agent_complete")`；文件被后续覆写也无法察觉（只记路径不记内容哈希） | 仅成功时注册输出并计算每个文件 SHA-256 记入事件；失败发 `agent_failed` 事件，携带 `error_code` |
| P0 | `PaperMind/src/papermind/core/audit_logger.py:65` | `审计日志纯 JSONL append 无哈希链/自哈希` | `f.write(json.dumps(record, ensure_ascii=False) + "\n")` | `f.write(json.dumps(record) + '\n')` 无 `prev_record_sha256`/`record_sha256`，篡改历史审计行无痕 | 复用 `decisions.append_decision`/`load_and_verify_chain` 哈希链结构 |
| P0 | `PaperMind/src/papermind/agents/analysis_code_agent.py:53` | `模板字符串插值直接生成 Python 源码` | `outcome = "{outcome}"` | `outcome = "{outcome}"`（L53）与 `covariates = {covariates}`（L55，第二模板 L147/L149 同构）把协议或输入文本直接插值进 `.py` 源码；输入含引号换行可逃逸字符串字面量注入任意 Python 代码 | 数据与模型参数经 JSON 文件 + `json.load` 传给固定审核脚本（本技能 R/Python 桥模式），不把文本插值进代码 |
| P0 | `PaperMind/src/papermind/agents/analysis_code_agent.py:299` | `生成代码以子进程执行且继承完整父进程环境` | `result = subprocess.run(` | L299–300 `subprocess.run([sys.executable, str(script_path.resolve())], ...)` 直接运行刚拼接的脚本，继承父进程 env（若宿主加载了 API key/`.env` 变量即暴露给被注入代码），无密钥清洗/无超时进程组保障 | 固定 argv `shell=False`、`start_new_session=True`、超时 `killpg`、环境白名单剔除 `API_KEY/TOKEN/SECRET`（参考 `runner_client.clean_subprocess_env`），且在执行前做代码审查与静态白名单检查 |
| P1 | `PaperMind/src/papermind/agents/analysis_code_agent.py:51` | ``astype('category').cat.codes` 把无序类别/ID 编码成连续整数做 OLS` | `df[col] = df[col].astype("category").cat.codes.replace(-1, np.nan)` | 字符串分类协变量被映射为 `0,1,2...` 整数，再在 L66 `formula = outcome + ' ~ ' + ' + '.join(...)` 拼进 OLS 当作连续线性趋势解释（类别间距假设完全错误），且列名含空格/连字符时字符串公式未加 Q()/反引号直接语法错误 | 显式设计矩阵编码（`pd.get_dummies`/`C()` 等价显式参考水平编码，区分名义/有序/连续变量角色），用 `model_spec.py` 白名单编译公式与安全别名 |
| P1 | `PaperMind/src/papermind/agents/eda_agent.py:367` | `EDA 直接以 `p < 0.05` 筛关联且报告“未观察到显著关联”` | `if (r.get("pvalue") is not None and r["pvalue"] < 0.05)` | L367 `r.get('pvalue') is not None and r['pvalue'] < 0.05` 多重检验不校正 FDR；L375 在无显著项时输出“未观察到与结局变量的显著关联（p < 0.05）”，不看效应量/置信区间/样本量/统计功效 | 统一 BH/FDR 报告 `q_value` 与效应量 CI，未检出时措辞改为“在当前样本量与多重校正阈值下未拒绝零假设”，不暗示证明无效应 |

## 13. M0–M4 演进路线图与 `planned → implemented` 准入门禁

### 13.1 里程碑划分（严格区分“本 goal 已完成”与“后续路线”）

| 里程碑 | 范围 | 当前状态（本 goal 验收时点） | 完成证据/验收口径 |
|---|---|---|---|
| `M0` 契约与治理内核底座 | 纯标准库技能内核（`src/` 29 模块）、13 个 `*.schema.json`、45 个原子 manifest（20 implemented 目标契约 + 25 planned）、4 recipes、6 远程连接器 + 2 本地适配器（FakeTransport 离线测试覆盖限流头/429/403/游标/HTTP 200 异常体/SSRF/脱敏/ISA 图）、治理 SQLite+CAS+墓碑、政策引擎、PROV、C01–C11、证据包降级/转义、离线演化审批/回放/回滚内核 | **已完成并全绿** | `skills/tanli-preset-analyst/tests` 40 项离线测试全过（含 socket 出站阻断）；`verify_goal.py` 记录 a/b 复核 |
| `M1` Wave 1 十预设 + Wave 2 核心十预设（共 20 个 `implemented`） | 本 SPEC 第 1.2 节列出的精确 20 个 ID：`core.*` 3 + `seq.amplicon.*` 4 + `ms.*` 3 + `geo.*` 3 + `spectra.*` 2 + `stat.*` 5；三类仓库外锁定运行时、QIIME 2 2026.10 官方默认扩增子链、SILVA 144 V4 GPG 验签与 sklearn 1.7.1 兼容实跑、4 条真实 CLI E2E、`verify_goal.py` 全绿与 6 平台 zip 门禁 | **已完成实现；最终 `verify_goal.py` 全绿后定稿** | 每预设 `positive` + `reject` + `property` 测试在离线环境 JUnit 0 failure/0 error/0 skipped；4 E2E 全过且 3 类 JSON 过 Schema；篡改拒绝用例全命中预期错误码 |
| `M2` 纯软件/已有环境可支撑的 `planned` 扩展 + 契约硬化 | 优先实现不依赖未安装重型桌面/GPU 软件的 planned 原子预设；修复本轮 SPEC 审计记录的 3 处底座对齐项；所有涉及新增 R/Python 包的步骤先在仓库外兄弟变体前缀评估锁定并过 `library()` 测试，**不往已锁定 QIIME 前缀装任何包、不破坏现有 `uv.lock` 冻结性（若确需新增 Python 包则升级 `uv.lock` 并重跑 `uv sync --frozen --offline` 全验证）** | 全部对应原子预设仍为 **`planned`**（未实现前 `run` 必须继续返回 `PRESET_NOT_IMPLEMENTED`） | 见 13.2 分批清单与 13.3 准入规则 |
| `M3` 重型外部工具/账户凭据依赖的 `planned` 扩展 | 宏基因组短读谱与 MAG 组装、ONT Dorado 碱基识别与 HiFi/长读组装抛光、GEE 在线任务（需用户自有 OAuth 授权）、QGIS `qgis_process` 与 R `sf/terra` 空间管线、湖仓 Iceberg 本地参考写入器 | 全部仍为 **`planned`** | 独立 conda 前缀（仓库外）+ 完整 `*.lock.json` + 外部模型/数据库 SHA-256 白名单缓存 + 与 M1 同等级真值测试 |
| `M4` 内核级沙箱、密码学签名审批账本与生产化治理 | Linux 网络命名空间/seccomp/只读 bind mount 隔离所有回放与重型子进程；Ed25519 人类公钥签名 `human-decision-v1` 审批与外部只追加锚定；强制 `actor_type='human_user'` 会话来源证明；`state_machine` 事件流持久化接线；OCI digest 容器化 `run-bundle` 运行时可选模式；跨 sklearn 大版本分类器重建流水线（RESCRIPt） | 路线图（未实现，不宣称当前具备） | 安全渗透测试（子进程直连外网 IP 被内核策略拒绝）、签名伪造拒绝测试、跨机容器 digest 一致性证明 |

> **2026-12-20 追加轮次（第 46 个原子预设落地为第 21 个 `implemented`）**：上表 M0/M1 行记录原 goal 合同的历史检查点（45 个 manifest、M1 原 20 个 `implemented`、40 项技能测试），M2 行所述原 25 个 `planned` ID 当前仍全部保持 `planned` 不变。本轮应用户新增酶标仪荧光动力学土壤酶活需求，新增了**不在原 45 个清单内的新 ID** `spectra.plate_fluor.enzyme_kinetics` 并按 13.2 节 8 条准入门禁直接交付为 `implemented`。因此**当前目录与注册表事实规模**为：**46 个原子预设 = 21 `implemented` + 25 `planned`**，`get_plugin_registry()` 键数为 **21**，技能离线测试数为 **41**，`tests/` 中新预设测试函数 12 个全过且 0 skipped；未新增外部包、未改 `uv.lock` 与锁定运行时。其真实 CLI 子进程 E2E 已由 `preset-runner/tests/test_plate_fluor.py` 中测试覆盖 `preflight → plan → 未审批拒绝 → approve → run → review → export-evidence`（`provenance-bundle-v1`、`review-report-v1`、`evidence-bundle-v1` 过 Schema，默认未验证 η 得 `WARN_HUMAN` 且结论置信度降级为 `tentative`，前提闭环得 `PASS`）。

**M2 优先级建议与范围拆解**（所有下列 ID 当前状态均保持 `planned`，括号内为本 SPEC 审计发现或工具就绪度依据）：
1. **第一批（现有锁定环境已具备计算依赖，工作量最小、风险最低）**：
   - `stat.multivariate_eco`（QIIME Rscript 已有 `vegan 2.7.3`，直接扩展 `vegan_eco.R` 做 RDA/dbRDA/CCA 与置换区组）；
   - `seq.amplicon.sepp_insertion`（官方 QIIME 2 2026.10 锁内已含 `sepp 4.5.6` 与 `q2-fragment-insertion 2026.10.0`，直接走 `QBridge` 原生 `.qza` 链）；
   - `ms.fticr.formula_assign`（纯化学式整数约束与同位素包络模拟，uv Python 3.12 内完成，无新增第三方依赖）；
   - `ms.tof.lockmass_adc_qc`（校准多项式、TDC 死时间模型与 ADC 基线校正，numpy/scipy 已锁）；
   - `geo.crs_grid_support_audit` 与 `geo.maup_sensitivity`（uv venv 已锁 `rasterio 1.5.2`（内置 GDAL/pyproj）与 numpy/pandas）；
   - `gov.metadata_isa_mixs` 与 `public.literature_corpus_mining`、`public.multiomics_crosswalk`（把已实现的 `isa_tab.py`/`catalog_store.py`/`policy.py` 与 6 连接器用技能 stdlib 编排封装成原子预设，FakeTransport 离线测试先行）。
2. **第二批（需扩展包或新增模块评估，先独立环境锁包再认证）**：
   - `spectra.chemometrics_calibrate`（sklearn 已在 uv.lock，编写仅在折内 fit 的 SNV/MSC/导数自定义 Transformer 即可）；
   - `ms.msmms.qc`（MS2 谱图读取若引 `pymzml` 需更新 `uv.lock` 并重跑 frozen/offline 同步；或评估在 R 扩展兄弟前缀锁 `Spectra`/`MsBackendMzR`——当前 `r45-extra` 未装 `MsBackendMzR`）；
   - `ms.gcms.deconv_ri_qc`（先实现 RI 线性/对数算法与谱匹配纯 Python 核心，解卷积与公开参考谱库许可单独审核）；
   - `ms.msi.region_qc`（配准与空间 ROI 质控在 uv venv 内实现）；
   - `ms.it.cid_lcmo_annotate`（LMCO 边界标记与注释过滤规则，纯 Python 实现，注意 `lmc_ratio` 启发来源标注）；
   - `stat.sem.pls`（需在仓库外新建 R 扩展兄弟前缀安装锁定 `seminr` 或 `plspm` 并跑 `library()`，不改动现有 `r45-extra` 锁）。
3. **本 SPEC 审计建议同步完成的 3 项底座对齐修复（M2 首批技术债）**：
   - 在 `preflight.py` 中把 `stat.glm` 的 family/link 预检改为解析 `model_spec`（dict 或 JSON 文件）内的 `family`/`link` 字段（当前读顶层 `resolved.get('family')` 因 manifest 未声明顶层 `family` 而永不触发，虽然 runner `_statsmodels_family_and_r_link` 已有权威拦截，预检提前到 `plan` 前体验更好）；
   - 在技能 `src` 提供一个正式的 `resolve_recipe_binding(run_result: dict, symbol: str) -> str` 纯函数，把第 4.1 节的精确名称匹配与 2 个显式逻辑别名（`table_qza → asv_table_qza`、`aligned_table → aligned_table_csv`）代码化并配单元测试，同时统一或显式文档化 manifest `outputs` 逻辑名与 `ctx.add_qza` 注册名（当前为契约摘要名 vs 实际落盘清单名两套命名空间，已有本文档映射说明但代码化更稳）；
   - 在 `r_bridge.py` 显式写入离线代理环境变量（不依赖从父 runner 进程 `os.environ` 继承）以及把 `state_machine.py` 的 `transition` 事件持久化到 `<run_dir>/state_events.jsonl`（带前序哈希）并与 `catalog_store.register_run` 状态同步。
4. **M3 项外部运行时前置条件**（未满足前坚决保持 `planned` 不 mock）：`seq.metagenome.*` 与 `seq.longread.*` 需独立 conda 环境（组装/Kraken2/Dorado 不在官方 QIIME 2026.10 前缀内安装）与模型/参考库大文件哈希缓存；`geo.gee_plan_and_run` 需用户自有 GEE 项目与 OAuth 凭据（严禁编造邮箱或注册 key）；`geo.qgis_model_run` 需 QGIS LTR `qgis_process` 可执行环境；`geo.r_spatial_pipeline` 需独立锁定的 `r45-spatial` R 前缀（`sf/terra`）；`gov.datalake_lakehouse_plan` 若升级成实际 Iceberg 写入而非规划审计器需独立锁定 `pyiceberg` 环境。
### 13.2 `planned → implemented` 强制准入清单（防“先改状态后补代码”）

任何预设从 `planned` 改为 `implemented` 必须在**同一次变更集**中同时满足以下 8 条，缺一条 `verify_goal.py` 与 CI 都应当失败：
1. `presets/<id>.json` 的 `status` 改为 `"implemented"`，`entry_stage` 更新为真实预检/计划阶段，`certified_parameters` 列出真实插件完整支持的参数子集（`parameters_schema` 删除纯占位的 `spec_note`，补齐真实参数类型/约束/默认值或显式 required）；`forbidden_claims` 保留该领域科学边界声明。
2. `presets/catalog.json` 对应项 `status` 同步改为 `"implemented"`，顶层 `implemented_preset_ids` 同步包含该 ID（或移除 planned 项后仍保持 catalog 内部一致）；原子预设总数变化时同步更新 SPEC 原子预设总数与卡片数等计数表述与本节机器可读 `preset_status_table`。
3. `preset-runner` 实现真实插件类（继承 `BasePlugin`，`plugin_id == <id>`，真实执行计算/调用已锁定外部运行时，**无 mock 分支、无硬编码预期结果返回**），在 `tanli_preset_runner.get_plugin_registry()` 返回字典中注册键 `<id>`。
4. `preset-runner/tests/` 新增至少 3 个测试：① `test_<id 中 '.' 替换为 '__'>_positive`（基于已知物理/化学真值或已知统计性质的真实数值断言，metrics 过 `quality-metric-v1`、`run-result` 过 `run-result-v1`）；② `test_<slug>_reject...`（关键错误输入/缺失前提触发明确拒绝码或 WARN/NOT_EVALUABLE）；③ `test_<slug>_property...`（行/列置换等变性、单位换算一致性、对称性或单调性等不变量）。全部在离线 socket 守卫、清密钥、不可达代理与隔离 GNUPGHOME 下 **0 skipped、0 failure、0 error** 通过。
5. 若引入新的外部包/系统二进制/模型权重：全部安装于仓库外 `$HOME/.local/share/tanli-preset-analyst` 或 `$HOME/.cache/tanli-preset-analyst`；conda 前缀更新或新建对应 `preset-runner/envs/*.lock.json`（含 7 字段）并过 `verify-locks`，Python 包更新 `uv.lock` 并过 `uv sync --frozen` 与 `--offline`，外部模型/数据库记录 SHA-256/MD5 与许可来源（入 `THIRD_PARTY_NOTICES.md` 与 `environment_manifest.json`）；`plan.environment_locks` 自动绑定新锁哈希。
6. 更新本 SPEC 的三个机器可读状态块（`implemented_preset_ids` 对象块、裸数组块、`preset_status_table`）与 `docs/DATA_PRESET_RESEARCH.md` 对应领域状态表；跑三方一致性测试确认 `SPEC implemented == catalog implemented == runner registry keys` 精确相等，且剩余 `planned` 全部 `run` 仍返回 `PRESET_NOT_IMPLEMENTED`。
7. 至少一条真实 CLI E2E（或扩展现有 4 条场景）覆盖新预设的 `preflight → plan → 未审批拒绝 → approve → run → review → export-evidence` 链并产出过 Schema 的 `evidence-bundle.json`、`review_report.json`、`provenance.json`。
8. 完整运行 `python3 -B preset-runner/scripts/verify_goal.py` 退出码 0 且 `summary.json` 所有 `records` 的 `passed=true`，`check_git_safety.py repo` 与 `dist` 均退出 0，发布包白名单不含测试、`.env`、R 锁文件或大缓存。
