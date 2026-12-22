# TANLI 多模态数据与统计预设接口深度调研报告（“数据分析仙姑”证据优先版）

- 报告日期：2026-12-19 至 2026-12-20（两轮在线只读实测 + 本机三类锁定运行时全量计算验证）。
- 对应工程与规范：技能 `skills/tanli-preset-analyst`、独立计算运行器 `preset-runner`；接口与架构开发规范见 `docs/DATA_PRESET_SPEC.md`。
- 覆盖范围：用户提出的七大方向——① 测序数据分析（扩增子、宏基因组、三代测序、绝对定量测序等）；② 质谱数据分析（ICP-MS、LC-MS、GC-MS、MS/MS 与 MSxMS、TOF-MS、FT-ICR-MS、离子阱等，附空间质谱成像 MSI）；③ 公共地理数据分析（GEE、QGIS、R 等）；④ 光谱数据分析（紫外-可见吸收光谱、荧光 EEM 与 PARAFAC、化学计量学等）；⑤ 常用统计分析（结构方程模型 SEM、GLM/GAM、机器学习模型等）；⑥ 数据治理框架（元数据管理、数据湖/湖仓、政策与血缘）；⑦ 公共数据挖掘渠道（测序/代谢/文献/空间公共元数据与跨库关联）。
- 现状声明：本报告与 `docs/DATA_PRESET_SPEC.md` 是真实落地的调研与契约文档，配套 **21 个已实现并真机测试通过的原子预设（`status = implemented`；其中原 M1 合同 20 个，2026-12-20 新增酶标仪荧光动力学土壤酶活 1 个，原子预设合计 46 个）**、**25 个明确标记为 `planned` 的契约预设**（调用 `run` 一律返回非零且 `error.code = PRESET_NOT_IMPLEMENTED`，绝不 mock 假结果）、**6 个只读公共 REST 连接器 + 2 个本地导入适配器 + 4 个配方**、治理/政策/PROV/审查/证据包底座与离线半自动演化闭环。

## 1. 证据分级、溯源方法与合规边界

### 1.1 五级证据标签（全文标注使用）

| 标签 | 含义 | 本报告中的典型证据载体 |
|---|---|---|
| `[E1-源码核验]` | 本机磁盘文件逐行读取源码，行号与代码片段由脚本逐条断言核对，且文件 SHA-256 与 goal 前基线 `goal_baseline.json` 完全一致（未改一字节） | 59 个行号审计点自动核对全部通过；GitHub 34 个文件 blob SHA-1 重算核对通过，每个引用行号经 `(line, token)` 断言 |
| `[E2-真机实跑]` | 在本机仓库外锁定运行时上真实运行进程（CLI/子进程），记录退出码、数值输出、JUnit XML 或哈希结果 | runner 离线 pytest **63 passed, 0 failure, 0 error, 0 skipped**（819.11s）；技能离线 pytest **40 passed**；trail-blazer 删失崩溃三组实测；演化 3 场景与 E2E 场景实测 |
| `[E3-在线实测]` | 对公开 REST API 发起的显式只读小样本请求（无登录绕过、无验证码绕过、无付费墙绕过），记录状态码、延迟、限流头与响应体前缀 | 2026-12-19 03:40–04:25 UTC 共 11 批探测（wire 行 469–594，逐行核对 UTC 时间戳均在 2026-12-19）；2026-12-20 复测与 `live_smoke_connectors.py` 6 连接器健康报告 |
| `[L-文献/标准]` | 经 Crossref 官方 REST API（`/works/<doi>` 或 `query.title` 精确标题高相似返回）核验 DOI 的同行评审文献、官方政府标准 PDF（SHA-256 + 逐页文本核对）与官方规范文件 | 全部 DOI 以 `https://doi.org/<doi>` 链接列出；EPA 6020B 官方 PDF SHA-256 固定、规则包条目带英文原句引文与章节号 |
| `[C-经验/分歧]` | 不同文献、软件版本或社区指南结论存在分歧或依赖经验阈值的情况，**并列呈现分歧双方与适用条件**，不伪装成唯一公认定律 | 抽平在 α/β 与 DA 的边界（McMurdie & Holmes 2014 vs Schloss 2024）、全长与区域特异分类器、DA 方法间不一致（Nearing 2022）、多个阈值来源标 `heuristic` 或 `lab_sop` |

### 1.2 合规与安全边界（与合同逐条对齐）

- **文献与数据获取合规**：所有文献引用仅使用 Crossref 官方 API 核验的 DOI 官方解析链接（`https://doi.org/...`）、开放预印本平台（arXiv 官方页面 `https://arxiv.org/abs/...`）、官方代码托管仓库与政府公开标准页面（如美国 EPA 官网 `https://www.epa.gov/...`、SILVA 官方站点 `https://www.arb-silva.de/...`）。本报告不使用、不推荐也不引用任何绕过版权保护的非授权文献分发渠道；不绕过登录、验证码或付费墙，不使用他人邮箱或编造邮箱注册 API key。
- **本机与仓库边界**：goal 开始前已将全部基线文件 SHA-256 与 Git HEAD/ref/暂存区状态写入仓库外 `goal_baseline.json`。经脚本复核：基线记录的 141 个 goal 前文件全部仍在原处，其中 **138 个 SHA-256 字节不变**，仅合同明确允许的 3 个文件（`suite.yaml`、`scripts/tests/test_build_plugin.py`、`build_plugin.py`）发生最小改动；HEAD 与分支 ref 不变、暂存区为空。`PaperMind/**`、`skills/tanli-trail-blazer/**`、`skills/tanli-idea-inquisitor/**` 的所有审计行号均基于 SHA-256 未变的只读文件。未读取任何 `.env` 文件；重型运行时、分类器、micromamba、包缓存与隔离 `GNUPGHOME` 全部位于仓库外 `$HOME/.local/share/tanli-preset-analyst` 与 `$HOME/.cache/tanli-preset-analyst`。
- **单次观测的统计限度**：`[E3-在线实测]` 反映特定时间点、特定出口网络 IP（共享校园/NAT 出口会共享匿名配额，例如 OpenAlex 无 key 每日 $0.10 美元预算）的真实观测，不等于上游永久可用或不可用。因此本系统将**离线适配器契约正确性**（FakeTransport 确定性测试）与**上游瞬时健康状态**（`live_smoke_connectors.py` 的 `upstream_status: ok | degraded`）分开报告。

## 2. 既有代码资产逐行源码审计（trail-blazer 与 PaperMind）

### 2.1 审计方法与结论摘要

在规划本技能之前，对仓库内既有的两条数据/分析链路做逐行源码审计：`tanli-trail-blazer`（数据画像与探索日志）与独立附属工程 `PaperMind`（多 Agent 论文分析流水线）。目的不是重复造轮子，而是找出会导致**错误科学结论、未捕获崩溃、密钥泄漏或审批形同虚设**的真实代码缺陷，在新架构中设计对应的结构化防线。

**核心结论速览**：
1. `trail-blazer` 的 `data_profile.py` 存在**可稳定复现的未捕获 `ValueError` 崩溃**（含 `<0.01` 检测限删失字符串且满足特定唯一性/比例条件时，`data_profile.py:129` 直接 `float(v)` 抛错）；即使避开崩溃，它还会把 `<0.01` 从均值/分位数计算中**静默剔除**且**不计入 `missing` 计数**，并报告错误的非缺失统计量。其相关分析（`abs(r)>=0.3` top-N）无多重检验校正，日志无哈希链。
2. `PaperMind` 的审批与状态推进链存在**结构性失效**：`gateway.py:52` 的 `human_decision` 无论传入批准还是拒绝都硬编码返回 `DecisionOutcome.PASS`；`api/main.py:261–262` 对人类决策点只要名字以 `H` 开头就不看决策内容一律 `advance_state()`；Agent 执行失败也照常推进状态（`main.py:222–223`）、注册输出路径（`orchestrator.py:75–76`）并广播 `agent_complete`（`orchestrator.py:92`）；G1 统计审核自述是占位（`gateway.py:34`）靠全文子串匹配 `NEEDS_REWORK`（L41）且默认 PASS（L53）。
3. `PaperMind` 的代码生成 Agent 把用户/协议文本直接插值进 Python 源码（`analysis_code_agent.py:53,55`）后用 `subprocess.run` 执行（L299–300，继承父进程完整环境变量，无密钥清洗与内核沙箱）；同时 `cat.codes` 把无序字符串类别编码成整数当连续变量做 OLS（L51、L66），EDA 以裸 `p < 0.05` 筛显著无 FDR 校正（`eda_agent.py:367`）。审计日志为纯 JSONL 追加无哈希链（`audit_logger.py:65`），输出只记路径不记内容哈希。

### 2.2 `trail-blazer` 删失值缺陷的三种输入实测复现（`[E2-真机实跑]`）

使用只读 `importlib` 加载未改动的 `skills/tanli-trail-blazer/src/data_profile.py`，调用其公开函数 `profile_rows(header, rows)`（L98）输入下列三组单列表，实测结果（完整记录保存于生成时临时探针，traceback 末帧精确到行）：
| 测试输入（`conc` 单列） | 实测结果（只读运行） |
|---|---|
| 9 个不同浮点字符串 `'0.1'..'0.9'` + `'<0.01'`（共 10 行，0 个 MISSING_TOKENS） | 未捕获异常 `ValueError: could not convert string to float: '<0.01'`；末帧 `data_profile.py:129` 代码 `ints = [float(v) for v in non_missing]` |
| 8 个不同浮点字符串 `'0.1'..'0.8'` + `'<0.01'` + `'ND'`（共 10 行，`'ND'` 不在 MISSING_TOKENS 中） | 未捕获异常 `ValueError: could not convert string to float: '<0.01'`；末帧 `data_profile.py:129` 代码 `ints = [float(v) for v in non_missing]` |
| 8 个浮点 `'0.1'..'0.8'` + `'<0.01'` + `'NA'`（共 10 行，`'NA'` 在 MISSING_TOKENS 中） | 未崩溃，但输出 `{'type': 'numeric', 'missing': 1, 'missing_rate': 0.1, 'unique': 9, 'stats': {'min': 0.1, 'q1': 0.275, 'median': 0.45, 'mean': 0.45, 'q3': 0.625, 'max': 0.8, 'std': 0.2291}, 'outliers_iqr': 0}` |

**根因链条精确到行（`data_profile.py`）**：L26 `MISSING_TOKENS` 不含 `'<0.01'` 与 `'ND'` → L117 `non_missing = [v for v in vals if not _is_missing(v)]` 把二者都当作非缺失保留 → L119 `numeric_vals` 只保留 `_to_float` 可解析的精确数（`'<0.01'` 被静默滤掉）→ L123 调用 `_classify_column` 判 numeric（L95 `numeric_count / total >= 0.8`，此处传入的 `total` 为 `len(non_missing)`）→ L126–128 ID 序号检测条件 `col_type == "numeric" and n_uniques == len(non_missing) == total`（此 `total` 为外层 L114 的 `len(vals)`）→ 一旦“所有行都非缺失（`len(non_missing)==len(vals)`）且非缺失字符串互不相同（`n_uniques==len(non_missing)`）且数值比例 ≥0.8”同时成立，L129 `ints = [float(v) for v in non_missing]` 对 `'<0.01'` 执行 `float()` 立即崩溃。Case C 中 `'NA'` 使 `len(non_missing)=9 < len(vals)=10` 跳过 L129，但代价是：报告 `missing=1`（只算了 NA），`min/mean/median` 只基于 8 个精确值算出 `mean=0.45`，而 `<0.01` 的真实存在被彻底隐去——读者看到 `missing_rate=0.1` 会误以为剩下 90% 数据全部进入了均值，实际只有 8/10 = 80% 进入！这正是**删失数据（LOD/LOQ）在化学与生态测序中最典型也最危险的统计陷阱**。

### 2.3 源码行号审计明细表（所有行号与原文经脚本逐条断言）

下表覆盖 59 个机器核验行号点（每一行均经脚本检查 `磁盘第 line 行文本` 匹配记录的代码行且 `sha256(文件) == goal_baseline.files[file].sha256`）：
| 审计点键 | 精确位置 | 代码原文（strip 后） | 风险/含义说明 |
|---|---|---|---|
| `data_profile_missing_tokens` | `skills/tanli-trail-blazer/src/data_profile.py:26` | `MISSING_TOKENS = {"", "NA", "N/A", "null", "None", "nan", "NaN", "-", "."}` | `MISSING_TOKENS` 不含 `ND`/`未检出`/`<LOD` 删失类字符串 |
| `data_profile_max_cat` | `skills/tanli-trail-blazer/src/data_profile.py:25` | `MAX_CATEGORICAL_CARDINALITY = 20       # 唯一值 <= 20 视为类别（若非全数值）` | 类别基数阈值硬编码 `20`（`MAX_CATEGORICAL_CARDINALITY=20`） |
| `data_profile_corr_min_abs` | `skills/tanli-trail-blazer/src/data_profile.py:28` | `CORR_MIN_ABS = 0.3                     # 相关对输出阈值` | 相关筛选阈值硬编码 `0.3`（`CORR_MIN_ABS=0.3`） |
| `data_profile_classify_80` | `skills/tanli-trail-blazer/src/data_profile.py:95` | `return "numeric" if numeric_count / total >= 0.8 else "text"` | `numeric_count / total >= 0.8` 判 numeric 的 80% 启发阈值 |
| `data_profile_non_missing` | `skills/tanli-trail-blazer/src/data_profile.py:117` | `non_missing = [v for v in vals if not _is_missing(v)]` | 非缺失列表保留 `<0.01` 等删失文本 |
| `data_profile_float_crash` | `skills/tanli-trail-blazer/src/data_profile.py:129` | `ints = [float(v) for v in non_missing]` | `float(v)` 强转未捕获，`<0.01` 触发崩溃的确切行 |
| `data_profile_numeric_vals` | `skills/tanli-trail-blazer/src/data_profile.py:119` | `numeric_vals = [v for v in nums if v is not None]` | `numeric_vals` 仅保留可精确解析值，删失值静默消失 |
| `data_profile_pearson_loop` | `skills/tanli-trail-blazer/src/data_profile.py:185` | `r = _pearson(xs, ys)` | 成对 Pearson 循环基于被剔除删失后的成对交集 |
| `data_profile_corr_threshold_filter` | `skills/tanli-trail-blazer/src/data_profile.py:186` | `if r is not None and abs(r) >= CORR_MIN_ABS:` | `abs(r) >= 0.3` 筛选输出，无 BH/FDR 多重检验校正 |
| `data_profile_quality_grade_missing` | `skills/tanli-trail-blazer/src/data_profile.py:196` | `if mr > 0.2:` | `mr > 0.2` 缺失率单一指标驱动质量分级 |
| `traillog_init_exists_return` | `skills/tanli-trail-blazer/src/trail_log.py:33` | `if self.log_path.exists():` | 日志文件已存在即静默返回，不比对数据指纹 |
| `traillog_plain_append` | `skills/tanli-trail-blazer/src/trail_log.py:111` | `with open(self.log_path, "a", encoding="utf-8") as f:` | 纯文本 append，无哈希链与自哈希保护 |
| `pm_req_r_readlines` | `PaperMind/requirements-r.txt:2` | `# Install with: R -e "install.packages(readLines('requirements-r.txt'))"` | 注释给出 `readLines('requirements-r.txt')` 安装方式 |
| `pm_readme_readlines` | `PaperMind/README.md:34` | `R -e "install.packages(readLines('requirements-r.txt'))"` | README L34 同样指示未过滤注释行的 `readLines` 安装 |
| `pm_req_r_comment` | `PaperMind/requirements-r.txt:4` | `# Core tidyverse / data handling` | 依赖文件第 4 行即 `#` 注释行，会被当成 R 包名安装 |
| `pm_gw_g1_substring` | `PaperMind/src/papermind/core/gateway.py:41` | `if "NEEDS_REWORK" in content.upper():` | G1 全文子串匹配 `NEEDS_REWORK` 决定返工 |
| `pm_gw_g1_default_pass` | `PaperMind/src/papermind/core/gateway.py:53` | `feedback="Statistical review passed.",` | G1 未触发子串时返回 `Statistical review passed.` 默认 PASS |
| `pm_gw_human_always_pass` | `PaperMind/src/papermind/core/gateway.py:52` | `outcome=DecisionOutcome.PASS,` | `human_decision` 返回对象硬编码 `outcome=DecisionOutcome.PASS` |
| `pm_main_run_agent` | `PaperMind/src/papermind/api/main.py:222` | `result = orchestrator.run_agent(agent_id, request.agent_params)` | `run_agent` 调用返回 result 后未在本行检查成败 |
| `pm_main_advance_uncond` | `PaperMind/src/papermind/api/main.py:223` | `orchestrator.advance_state()` | 紧接着无条件 `orchestrator.advance_state()` |
| `pm_orch_exec_agent` | `PaperMind/src/papermind/core/orchestrator.py:69` | `result = agent.execute(agent_input)` | orchestrator 执行 `agent.execute(agent_input)` |
| `pm_orch_register_out` | `PaperMind/src/papermind/core/orchestrator.py:75` | `resolved = self.context.register_output(stage, agent_id, name, path)` | 不区分 result 成败即 `register_output` |
| `pm_orch_output_path_str` | `PaperMind/src/papermind/core/orchestrator.py:76` | `output_files.append(str(resolved))` | `output_files` 只收集路径字符串 `str(resolved)`，无内容哈希 |
| `pm_orch_bus_complete` | `PaperMind/src/papermind/core/orchestrator.py:92` | `event_type="agent_complete",` | 即使失败也发布 `agent_complete` 总线事件 |
| `pm_audit_plain_write` | `PaperMind/src/papermind/core/audit_logger.py:65` | `f.write(json.dumps(record, ensure_ascii=False) + "\n")` | 审计日志直接 append 一行 JSON，无前序哈希链/自哈希 |
| `pm_ac_template_outcome` | `PaperMind/src/papermind/agents/analysis_code_agent.py:53` | `outcome = "{outcome}"` | 模板内直接 `outcome = "{outcome}"` 字符串插值 |
| `pm_ac_template_cov` | `PaperMind/src/papermind/agents/analysis_code_agent.py:55` | `covariates = {covariates}` | 模板内直接 `covariates = {covariates}` 插值 |
| `pm_ac_cat_codes` | `PaperMind/src/papermind/agents/analysis_code_agent.py:51` | `df[col] = df[col].astype("category").cat.codes.replace(-1, np.nan)` | `cat.codes` 把任意字符串列（含无序类别/ID）转为整数编码 |
| `pm_ac_ols_formula` | `PaperMind/src/papermind/agents/analysis_code_agent.py:66` | `formula = outcome + " ~ " + " + ".join([exposure] + covariates)` | 公式用 `outcome + ' ~ ' + ' + '.join(...)` 纯字符串拼接 |
| `pm_ac_subproc_run` | `PaperMind/src/papermind/agents/analysis_code_agent.py:299` | `result = subprocess.run(` | `subprocess.run(...)` 执行动态生成脚本（L300 传脚本路径） |
| `pm_eda_p05_filter` | `PaperMind/src/papermind/agents/eda_agent.py:367` | `if (r.get("pvalue") is not None and r["pvalue"] < 0.05)` | EDA 直接按 `pvalue < 0.05` 过滤显著项，无 FDR 校正 |
| `pm_main_240` | `PaperMind/src/papermind/api/main.py:240` | `from ..core.gateway import DecisionGateway` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_241` | `PaperMind/src/papermind/api/main.py:241` | `` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_242` | `PaperMind/src/papermind/api/main.py:242` | `decision = DecisionGateway.human_decision(` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_243` | `PaperMind/src/papermind/api/main.py:243` | `request.decision_point,` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_244` | `PaperMind/src/papermind/api/main.py:244` | `request.decision,` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_245` | `PaperMind/src/papermind/api/main.py:245` | `request.feedback,` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_246` | `PaperMind/src/papermind/api/main.py:246` | `)` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_247` | `PaperMind/src/papermind/api/main.py:247` | `` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_248` | `PaperMind/src/papermind/api/main.py:248` | `orchestrator.logger.log(` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_249` | `PaperMind/src/papermind/api/main.py:249` | `stage=orchestrator.state_machine.state.value,` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_250` | `PaperMind/src/papermind/api/main.py:250` | `agent_id="HUMAN",` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_251` | `PaperMind/src/papermind/api/main.py:251` | `event="human_decision",` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_252` | `PaperMind/src/papermind/api/main.py:252` | `status="accepted",` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_253` | `PaperMind/src/papermind/api/main.py:253` | `human_decision={` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_254` | `PaperMind/src/papermind/api/main.py:254` | `"decision_point": request.decision_point,` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_255` | `PaperMind/src/papermind/api/main.py:255` | `"decision": request.decision,` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_256` | `PaperMind/src/papermind/api/main.py:256` | `"feedback": request.feedback,` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_257` | `PaperMind/src/papermind/api/main.py:257` | `},` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_258` | `PaperMind/src/papermind/api/main.py:258` | `)` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_259` | `PaperMind/src/papermind/api/main.py:259` | `` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_260` | `PaperMind/src/papermind/api/main.py:260` | `# Advance state for human points (except G1 which is handled by evaluate_gateway)` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_261` | `PaperMind/src/papermind/api/main.py:261` | `if request.decision_point.startswith("H"):` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_262` | `PaperMind/src/papermind/api/main.py:262` | `orchestrator.advance_state()` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_263` | `PaperMind/src/papermind/api/main.py:263` | `` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_264` | `PaperMind/src/papermind/api/main.py:264` | `return HumanDecisionResponse(` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_265` | `PaperMind/src/papermind/api/main.py:265` | `status=decision.outcome.value,` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_266` | `PaperMind/src/papermind/api/main.py:266` | `decision_point=request.decision_point,` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |
| `pm_main_267` | `PaperMind/src/papermind/api/main.py:267` | `next_stage=_agent_stage(orchestrator.state_machine.state.value),` | H 决策点处理块上下文字段（与 L261–262 联动，详见 SPEC 第 12 节） |

补充精确定位（同文件 SHA-256 已核）：`PaperMind/src/papermind/core/gateway.py:34` docstring 原文为“目前为可扩展占位：若传入 ``stat_review_path`` 且内容含 ``NEEDS_REWORK``，”；`PaperMind/src/papermind/agents/analysis_code_agent.py` 第二套模板在 L147、L149 重复同样的 `{outcome}`/`{covariates}` 插值；`PaperMind/src/papermind/agents/eda_agent.py:375` 在无裸 `p<0.05` 项时输出文本“未观察到与结局变量的显著关联（p < 0.05）”。

### 2.4 新架构针对上述缺陷的已落地防线对照（`[E2-真机实跑]` 已测）

| 旧链路缺陷 | 新系统 `tanli-preset-analyst` / `preset-runner` 防线（已实现模块） | 验证方式 |
|---|---|---|
| `<0.01` 崩溃与被静默剔除且不计 missing | `censoring.py` `parse_censored_value` 识别 `lt`（`<0.01`、`≤...` 提取 `limit_value`）、`gt`、`nd`（`ND/未检出/bdl/below lod` 等）、`approx` 与 `missing`；`text_unparsed` 对不可解析文本返回 None 绝不 `float()` 崩溃；`core.ingest_profile` 使用结构化解析与删失摘要 | 技能离线单测 + 摄入预检拒绝 `.env`（`FORBIDDEN_SECRET_INPUT`） |
| p<0.05 裸阈值与无多重校正、Top-N 相关筛选 | GLM/SEM/piecewise 输出 BH `q_value`（piecewise 跨全部局部斜率统一 BH `q_value_BH_across_all_local_slopes`），ANCOM-BC2 显式 `--p-p-adjust-method BH` 与 `diff_robust` 并报 `bh_q` 重算核对（实测最大差 `3e-10`），同时做 ALDEx2 敏感性对照；机器检验 REFORMS 项给 PASS/FAIL，人工项标 `HUMAN_ATTESTATION_REQUIRED` | `test_stat__*__positive`、da 差值重算断言、REFORMS 清单断言 |
| `cat.codes` 整数化无序类别、列名字符串拼接公式 | `model_spec.py` `assert_no_injection`（禁 14 类 token）+ 列白名单 + `make_safe_aliases` 安全别名 + 显式设计矩阵/`C()` 参考编码；`stat.glm` 显式设计列与 R `glm_ref_checks.R` 交叉核对系数差 `<1e-6` | `test_stat__glm_*`（非分离交叉核对、分离下 Firth `\|β\|=10.24 < MLE 110.56` 且如实报 R MLE 交叉核对 `passed=False`） |
| 审批永远 PASS、失败仍推进状态、只看 Markdown 子串 | `review.py` C01–C11 纯 JSON 检查，`NOT_EVALUABLE` 不计 PASS（触发 `WARN_HUMAN`），critical FAIL → `BLOCK`，其他 FAIL → `NEEDS_REWORK`；`preset_cli.py run` 在启动子进程前强制 `_verify_plan_ready_for_run`（未审批 rc=4 `HUMAN_APPROVAL_REQUIRED_OR_INVALID`） | 每条 E2E `run_full_step` 都先实测未审批 `run` 被拒绝再 approve；`test_evolution_offline.py` 门禁负例 |
| 纯文本/JSONL 日志无哈希链、只记路径不记哈希 | `decisions.py` `prev_record_sha256`（GENESIS 起链）+ `record_sha256` 自哈希，追加前验证全链；`result_importer.py` 14 道核验（输入哈希、plan_sha256、result/manifest 自哈希、逐文件 SHA-256/size、`rr.outputs` 必须在已验 manifest 哈希集合中） | `import-results` N1/N2/N5 负例实测分别命中 `OUTPUT_HASH_MISMATCH`/`PLAN_HASH_MISMATCH`/`PLAN_HASH_MISMATCH` |
| 插值生成 Python 代码子进程带全量 env 执行 | 固定 argv `shell=False`（QBridge/RBridge/runner_client 全部列表 argv）+ R 脚本只收 JSON 请求文件路径 + Python 侧 ModelSpec 预编译；子进程清洗 `API_KEY/TOKEN/SECRET/PASSWORD` 与 `PYTHON*` 环境变量 + `start_new_session=True` + 超时 `os.killpg(SIGKILL)` 整组回收 | 3 场景 E2E（2/3/4 预跑已绿）与全部 63 个 runner 测试在清洗 env 下实跑通过 |

## 3. 七大领域实际流程、核心卡点与预设落地映射

本章逐一对用户提出的七大领域拆解**真实生产数据流 DAG → 子类流程与物理/化学/统计机理 → 实操卡点与静默出错模式 → 本技能的预设承接（精确区分 `implemented` 与 `planned`）**。所有 `implemented` 预设均已在本机离线真机测试中通过“已知真值正向科学测试 + 失败模式拒绝/告警测试 + 置换/单位/不变量性质测试”（`[E2-真机实跑]`）。
### 3.1 领域一：测序数据分析（扩增子、宏基因组、三代长读、绝对定量）

#### 3.1.1 扩增子测序（16S/ITS/18S marker-gene）

- **标准数据流 DAG**：双端/单端 FASTQ + 样本元数据 + 引物序列 → 样本配对清单（V2 TSV manifest）→ 导入为带语义类型的 `SampleData[PairedEndSequencesWithQuality]` → 原始读长质量分布概览（demux summarize）→ 去引物（Cutadapt，Martin 2011 [10.14806/ej.17.1.200](https://doi.org/10.14806/ej.17.1.200)）→ 去噪与 ASV 推断（DADA2，Callahan et al. 2016 [10.1038/nmeth.3869](https://doi.org/10.1038/nmeth.3869)）→ 特征表与代表序列质控汇总（feature-table summarize）→ 去污染（decontam，Davis et al. 2018 [10.1186/s40168-018-0605-2](https://doi.org/10.1186/s40168-018-0605-2)）→ 系统发育树与多样性（α/β、Faith PD、UniFrac）→ 分类注释（q2-feature-classifier，Bokulich et al. 2018 [10.1186/s40168-018-0470-z](https://doi.org/10.1186/s40168-018-0470-z)）→ 差异丰度（DA）。QIIME 2 框架本身引用 Bolyen et al. 2019（[10.1038/s41587-019-0209-9](https://doi.org/10.1038/s41587-019-0209-9)）。
- **卡点 1：引物残留与切除方向**。引物残留会把真实碱基差异伪装成错配，污染 DADA2 每运行一次的错误率模型并制造假嵌合体（GPTomics `amplicon-processing/SKILL.md:34` 与 `dada2_workflow.R:3–4` 均强调 primer-first）。上游脚本常在 shell 里对反向引物做手工反向互补，而 QIIME 2 `cutadapt trim-paired` 的 `--p-front-r` 期望的是 R2 读段 **5'→3' 起始端实际出现的序列**（Cutadapt `front` 模式按读段正向匹配，Cutadapt 参数 `-G`/`front_r` 桥接不做自动反向互补）。GPTomics `assign_qiime2_region.sh:12` 明确写出 `r-primer is given 5'->3', NOT reverse-complemented`，与我们在 QIIME 2026.10 上把 515F 与 806R（`GGACTACNVGGGTWTCTAAT`）按 5'→3' 前置到原 FASTQ 后实测 **cutadapt 切除后逐条 Counter 还原 R1 11/11、R2 11/11 原 reads** 的结果完全一致（详见第 5 章）。
- **卡点 2：截断长度与重叠预算**。双端合并要求两向保留长度之和覆盖扩增子长度加上最小重叠（通常 `min_overlap ≥ 12 bp`）。V4（约 252–253 bp）用 2×250 裕度充足，而 V3–V4（约 460 bp + 引物）在 2×250 下仅剩约 28–40 bp 重叠余量（GPTomics `amplicon-processing/SKILL.md:63,118` 算例指出 `250+250` 对 `~460 bp` 只剩约 28 bp 松弛度）——截断过狠会静默丢失无法合并的长扩增子并改变群落组成，截断过松又会把末端低质量碱基送进错误模型。`trim_left_f >= trunc_len_f`（非零时）是明显的配置自杀错误，本实现 preflight 以 `TRIM_LEFT_GE_TRUNC_LEN` 提前阻断。
- **卡点 3：错误模型 per-run 与跨批次合并**。DADA2 的参数化错误模型是每个测序 run（流动槽/化学试剂/仪器状态）特有的（GPTomics `SKILL.md:20,35`），把不同 run 混在一起 `learnErrors` 会把批次差异学进错误率。跨 run 合并表必须逐 run 去噪后 `mergeSequenceTables` 再统一去嵌合体（其 `dada2_workflow.R:28,55` 采用同一思路）；QIIME 路径下多 run 合并也需保持语义与 provenance 一致。
- **卡点 4：ITS 可变长度与引物区选择**。真菌 ITS 长度高度可变（种内/种间插入缺失），对 ITS 沿用 16S V4 的激进固定 `trunc_len` 会系统性截掉长 ITS 片段造成分类偏倚（AlterLab `evals/evals.json:40–41` 的评测集专门考了这一点）。ITS 通常推荐 `ITSxpress` 截取 ITS 区并配 **UNITE** 分类器而非 SILVA（AlterLab `evals/evals.json:49`；GPTomics `taxonomy-assignment/usage-guide.md:22` 明确指出 GTDB 只有原核基因组、无 Eukarya，不能分类 ITS/18S）。
- **卡点 5：ASV vs OTU 与稀疏/低丰度真值**。Callahan et al. 2017（[10.1038/ismej.2017.119](https://doi.org/10.1038/ismej.2017.119)）论证了精确序列变体（ASV）替代 97% OTU 聚类的优势（可重复、跨研究可比、分辨率到单碱基差异），但低丰度稀有 ASV 对 `pool` 策略（独立样本推断 vs `pool='pseudo'`）与最小丰度阈值敏感，二态丰度下不宜盲目用伪计数做参数 t 检验（见 3.1.5 差异丰度文献分歧）。
- **卡点 6：污染（kitome）与 decontam 的阈值方向**。低生物量样本极易被提取试剂/PCR 试剂背景微生物（kitome）淹没（GPTomics `amplicon-processing/usage-guide.md:77`），必须随批做提取空白与无模板 PCR 对照并记录 DNA 浓度（Davis et al. 2018 [10.1186/s40168-018-0605-2](https://doi.org/10.1186/s40168-018-0605-2)）。本机阅读官方 `q2_quality_control/decontam.py` 与 `_threshold_graph/_visualizer.py:189` 核实：官方阈值参数 `--threshold` 默认 `0.1`，判定表达式为 `contams = (p_vals < threshold)`，输出分数表列是 `['#OTU ID', 'freq', 'p']`，**`p` 越小越像污染、cutoff 是 `< 0.1`**！我们早期实现曾误按“分数越大越污染、≥0.5”处理，读源码后彻底纠正为 `score_direction='lower_is_more_contaminant'`、升序排序、`score < 0.1`，并如实统计 `n_features_scored`/`n_features_with_na_score`（模型不可估特征官方输出 NA 分数，不填 0 或 1）。另外官方 `decontam-score-viz` 输入语义类型是 `Collection[...]` 而非单个 `.qza`，不能拿 scores `.qza` 硬塞——本实现保留原生 `decontam-identify` scores `.qza` 与 summary `.qzv`，不自动删除特征（`remove_feature_ids` 必须经 G2 人类批准并保留原表）。受控测试（40 生物特征 + 5 植入污染特征）中官方 decontam 评分最低的 5 个特征正是全部 5 个植入污染物（`p≈1.3e-10` 至 `6.2e-10`，背景 `p≈0.999999`）。
- **卡点 7：组成性（compositional）与抽平悖论（文献分歧并列 `[C]`）**。测序仪固定每次测序总读数，一个类群真实扩增会挤压其他类群的相对份额（closure 效应，Gloor et al. 2017 [10.3389/fmicb.2017.02224](https://doi.org/10.3389/fmicb.2017.02224)），因此“相对丰度上升 ≠ 绝对细胞数上升”（GPTomics `differential-abundance/SKILL.md:31` 同样强调此点）。关于抽平（rarefaction）在文献中存在真实分歧，必须并列呈现：
| 议题与双方文献 | 核心论点 | 本系统的工程取舍（实现约束） |
|---|---|---|
| **α/β 多样性的测序深度控制**：McMurdie & Holmes 2014（PLOS Comput Biol，[10.1371/journal.pcbi.1003531](https://doi.org/10.1371/journal.pcbi.1003531)）vs Schloss 2024（mSphere，[10.1128/msphere.00354-23](https://doi.org/10.1128/msphere.00354-23)） | McMurdie & Holmes 认为在差异丰度检验中抽平丢弃读数与有效样本量不可接受（信息损失且伪重复风险）；Schloss 2024（标题即“Rarefaction is currently the best approach to control for uneven sequencing effort in amplicon sequence analyses”）论证在 α/β 群落比较中控制不均匀测序努力时，基于罕见化曲线的抽平仍是最稳健的方法之一（对比 CSS/DESeq2 等归一化在 α/β 指标上的偏差） | **区分场景、绝不混用**：α/β 多样性走 QIIME `core-metrics-phylogenetic` 抽平，但 `sampling_depth` **必须显式给正整数**（`preflight` 对缺失/0/负/布尔一律 `SAMPLING_DEPTH_INVALID` 阻断，无 10000 默认），显式输出 `dropped_samples` 列表、`dropped_samples_exactly_match_libsize_lt_depth_rule` 校验、α 向量样本集与 rarefied 表一致性，并提供 `unrarefied_sensitivity` 未抽平敏感性对照 |
| **DA 是否抽平**：DA 主流观点（McMurdie 2014、GPTomics `diversity-analysis/SKILL.md:36`）均反对 DA 用抽平表 | DA 应使用未抽平原始整数计数模型（如 ANCOM-BC2 建模采样分数，或 ALDEx2 Dirichlet 蒙特卡洛 CLR 后验），抽平既损失功效又改变零值结构 | `.qza` provenance 硬门禁：`preflight` 解析 `.qza` 内 `action.yaml` 嵌套 provenance（`feature-table.rarefy` 或 `core-metrics` 来源）直接阻断 `RAREFIED_TABLE_FOR_DA`（rc=2）；真实链上 `qiime feature-table rarefy` 产出的 `.qza` 实测被拒绝 |

- **卡点 8：系统发育树与 Faith PD/UniFrac 的真实性**。UniFrac 与 Faith PD 完全依赖树拓扑与枝长——树是模型而非数据固有属性（GPTomics `diversity-analysis/SKILL.md:35`）。de novo MAFFT+FastTree（QIIME `phylogeny align-to-tree-mafft-fasttree`）快但受短扩增子序列比对不确定性与远缘枝长压缩影响；SEPP fragment-insertion 把短读片段插入全长参考树理论上更稳（GPTomics `core_metrics_qiime2.sh:24` 推荐 SEPP），但其后必须接 `fragment-insertion filter-features`（L32–36）——未插入片段被滤除会造成**第二次静默表缩小**（GPTomics 注释 L31 专门提醒“a second silent table-shrink”），必须核对 `n_input = n_kept + n_removed` 计数守恒。本机 QIIME 2026.10 官方锁内已有 `sepp 4.5.6` 与 `q2-fragment-insertion 2026.10.0`，本版 `diversity` 默认走 de novo 树，`sepp_insertion` 原子预设诚实列为 `planned`（`diversity` 的 `use_sepp` 参数也未列入 `certified_parameters`）。
- **卡点 9：Shannon 底数混乱（bits vs nats）与 Hill 有效类群数**。QIIME 的 `shannon` 默认以 **2 为底（单位 bits）**，而 R `vegan::diversity` 与 phyloseq 默认以**自然对数 e 为底（nats）**；Hill 数 q=1（有效类群数）为 `exp(H_nats) = 2^(H_bits)`。GPTomics 文档与脚本在这一点上自相矛盾：`diversity-analysis/SKILL.md:43` 先写 `Hill q=1 = exp(H')` 紧接着写 `QIIME2 log2/bits, R ln/nats` 却在建议列写 `report exp(H')`（未换算底数），`diversity_analysis.R:32` 直接 `exp(alpha$Shannon)`（对 R 的 nats Shannon 是对的，注释却说 `exp(H')` 能“dodge the base”——若拿到的是 QIIME bits 值用 `exp` 就错了）。本实现 `formulas.py` 用 `shannon_hill_q1_from_bits(h_bits) = 2**h_bits` 和 `shannon_bits_to_nats` 显式换算，并在插件中手算 `log2` Shannon 与 QIIME `shannon_vector` 交叉核对（最大绝对误差实测 `0.0`）。
- **卡点 10：PERMANOVA 与离散度混杂（betadisper）**。`adonis`/`adonis2` 显著只说明组间距离质心位置差异，但当各组组内离散程度不同（异方差）时，位置差异与扩散差异混淆——必须同时跑 `vegan::betadisper` + `permutest` 检查组内离散度（GPTomics `diversity-analysis/SKILL.md:144–148` 亦强调“if betadisper is significant the adonis2 result is ambiguous”，`diversity_analysis.R:62,68` 两者都跑）。本实现 QIIME `adonis`（`--p-formula` RHS 不含 `~`，因为 `diversity adonis` 内部公式接口只收 RHS）与 Python PERMANOVA 距离矩阵计算、R `vegan adonis2` 三方交叉核对 `R²`（实测差 `<1e-4`，例值 `0.6996`），离散度显著时设 `dispersion_confounded` 并给 `WARN` 后验检查，避免把离散度差异误读成群落位置移动。
- **卡点 11：差异丰度方法间巨大分歧与参数默认值暗坑（文献分歧 `[C]`）**。Nearing et al. 2022（Nature Communications，[10.1038/s41467-022-28034-z](https://doi.org/10.1038/s41467-022-28034-z)）在 38 个真实数据集上系统比较多种微生物 DA 方法，发现不同方法给出的显著差异类群列表常常只有部分重叠、结论对方法选择高度敏感。GPTomics `differential-abundance/SKILL.md:29` 正确总结了这一现状并提倡**报告明确命名的 ≥2 种组成性敏感方法共识**（交集高置信、并集探索性、单工具命中暂定）。具体方法暗坑：① **ANCOM-BC**（Lin & Peddada 2020 [10.1038/s41467-020-17041-7](https://doi.org/10.1038/s41467-020-17041-7)）与多组/重复测量版 **ANCOM-BC2**（[10.1038/s41592-023-02092-7](https://doi.org/10.1038/s41592-023-02092-7)）默认 `p_adj_method` 是 **`holm` 而非 `BH`**（GPTomics `SKILL.md:18` 明确提醒 `ancombc` 与 `ancombc2` 参数名也发生过变化）——用户以为用了 BH 控制 FDR 实际上跑的是 Holm；本实现 CLI 显式传 `--p-p-adjust-method BH` 并在 `.qza` provenance 与 `commands.json` 双重核验 `BH` 参数落盘，Python 重算 BH q 值核对。② **`diff_robust` 与伪计数敏感性**：ANCOM-BC2 的 `diff_robust`（对 pseudo-count 敏感性分析）与默认伪计数选择影响低丰度结论，本实现显式传 `--p-diff-robust` 并检查 `diff_robust` slice 存在且报告 `diff_robust` 命中数。③ **结构零 `structural_zeros=True` 必须配 `group`**：上游 ANCOM-BC2 插件源码在该组合缺失时直接抛 `ValueError`，本实现 `preflight` 提前阻断 `ANCOMBC2_GROUP_REQUIRED_FOR_STRUCTURAL_ZEROS`。④ **多协变量公式系数选择**：`ancombc2` 输出是 QIIME `ANCOMBC2SliceMapping` 切片集合而非单表，且分类系数列名形如 `group::g2`（或重命名后带 `variable/level/reference` 属性）；当 `fixed_effects_formula` 含 `group + batch` 时 LFC 矩阵会有多个系数列（实测 `n_coef_cols=3`），若不精确选择目标 `variable/level` 就会把截距或 batch 系数当成分组效应！本实现通过 QIIME 原生环境 helper 读取 `ANCOMBC2SliceMapping` 并精确选中 `target_contrast` 指定的唯一 1 列，reference level 通过 `--p-reference-levels "列::水平"` 显式固定（preflight 校验格式与参考水平存在于 metadata、因子退化水平样本数 <2 阻断 `INSUFFICIENT_FACTOR_LEVELS`、水平样本数 <5 给 `SMALL_LEVEL_SAMPLE_SIZE_HEURISTIC` 提示）。⑤ **ALDEx2 列名与效应量**：ALDEx2（Fernandes et al. 2014 [10.1186/2049-2618-2-15](https://doi.org/10.1186/2049-2618-2-15)）基于 Dirichlet 蒙特卡洛抽样与 CLR 变换（零值通过后验抽样自然处理，不引入任意伪计数）。Welch 检验时脚本必须读 BH 校正后的期望 p 列 `we.eBH` 而不是原始 `we.ep`（GPTomics `aldex2_analysis.R:53–54` 注释明确写出 `report this, NOT we.ep`，并使用 `mc.samples=128` 与效应量下限过滤——后者属经验阈值需标启发来源）；本实现 `amplicon_aldex2.R` 传 `test='t', paired.test=FALSE` 读取 `we.eBH`/`we.ep` 并输出 `target_contrast` 方向一致性与 `sensitivity_consistency`（`consistent` / `direction_consistent_magnitude_varies` / `direction_disagrees`）。⑥ **DESeq2 稀疏适用边界**：DESeq2 中位数比值 size factor 在微生物稀疏高零值表下几何均值参考容易退化为 0（GPTomics `SKILL.md:57` 标为 `caveat only`），本实现不将其作为默认 DA 主方法（`deseq2_fallback` 列为未认证提示参数，传入会显式拒绝）。
- **受控实测结果摘要（`[E2-真机实跑]`）**：在 24 样本（g1=12、g2=12，含平衡 batch）× 45 特征模拟未抽平计数表上（5 个植入 4× 差异丰度特征），`seq.amplicon.diff_abund` 返回 `succeeded`：5 个植入特征全部 `q < 0.05` 且 `diff_robust=True`（`n_q_lt_alpha=5`、`n_diff_robust_true=5`），与 ALDEx2 方向一致性 `sensitivity_consistency="consistent"`，后验检查 `ancombc2_bh_and_diff_robust_active`、`bh_q_recalculation_check`、`rarefied_table_rejected_guard` 全部 PASS。全零库样本在插件中显式排除并记入 `zero_library_samples_excluded`（不在分母偷藏）。同时诚实记录小样本真实边界：官方 q2-dada2 小夹具仅有 8 个非零库样本（10 个非零 input 样本中 2 个 non-chimeric=0，外加 BLANK 全零）与 17 个 ASV，在此极稀疏小样本表上跑 ANCOM-BC2 会触发上游 R 包内部错误 `values must be length 1, but FUN(X[[2]]) result is length 0`——本系统不伪造成功，E2E 场景 1 完整记录该链上 stderr 失败事实，再在显式标注的受控模拟 `.qza` 上完成正向验证。
#### 3.1.2 宏基因组鸟枪测序（shotgun metagenomics）

- **数据流与两条技术路线**：① **读段级物种谱**（read-based profiling：质量控制→去人源/宿主 reads→k-mer 分类器 Kraken2 + 丰度重估计 Bracken，或基于 marker 基因的 MetaPhlAn）与 ② **组装级 MAG 路线**（assembly-based：组装 MEGAHIT/metaSPAdes→contig 覆盖度→分箱 binning MetaBAT2/MaxBin2/CONCOCT→MAG 质量评估 CheckM/CheckM2 完整度与污染度→GTDB 分类与注释）。
- **核心卡点**：
  1. **人源宿主污染与数据合规**：临床/宿主相关样本中人源 reads 比例常极高（可达 90%+），既浪费测序又涉及人类遗传数据隐私法规（人源序列提交公共库有专门管控政策）。去宿主必须在分析第一步记录去除比例，且原始未去人源数据外发须过政策门禁（本实现 `policy.py` 对 confidential/unpublished 外发默认 DENY）。
  2. **数据库版本与索引锁定决定分类结果**：Kraken2/MetaPhlAn 的分类严重依赖数据库构建版本（RefSeq 日期、NCBI taxonomy 更新）——同一批 reads 换两个年份的数据库，属/种级丰度可相差数倍。SPEC 要求把数据库 release、索引文件 SHA-256 与参数（置信度阈值）一并写入 `input_hashes`/`environment_locks`，禁止只写 `kraken2` 不写库版本。
  3. **参考偏倚与未培养类群**：marker-based 与 k-mer 分类对参考库中代表不足的类群（环境微生物、古菌、病毒）有系统性低估；组成性偏差在宏基因组中同样存在（Gloor 2017 [10.3389/fmicb.2017.02224](https://doi.org/10.3389/fmicb.2017.02224)）。
  4. **组装内存、覆盖度阈值与嵌合 contig**：`k-mer` 列表需匹配覆盖深度与读长（过高 k 在低覆盖区断裂，过低 k 在重复区塌缩）；分箱后单一 contig 嵌合（chimeric contig）与 bin 污染会被“高完整度+低污染度”单看完整度掩盖——MIMAG 质量分级（高质量要求完整度 >90% 且污染 <5% 并附 rRNA/tRNA 等，属经验标准指南阈值）必须成对看完整度与污染度并核对数据库版本（CheckM vs CheckM2 数值不可混比）。
  5. **非冗余基因目录与功能注释许可**：构建非冗余基因目录时聚类相似度/覆盖度阈值（如 95% 核苷酸一致性）改变基因拷贝数归一化；KO/KEGG 注释涉及**再分发许可限制**（KEGG 数据受订阅/许可约束不可随意打包再分发，对比公开 MetaCyc/COG/CAZy 的不同条款）——本实现 `policy.py` 专门内置 `LICENSE_PROHIBITS_REDISTRIBUTION`、`RESTRICTED_REDISTRIBUTION_NEEDS_HUMAN_G3` 与非商业/相同方式共享条件决策，防止数据湖或 LLM 外发时侵犯数据库许可。
- **为何当前 `planned` 而不 mock**：官方 QIIME 2 环境内不含 Kraken2/Bracken/MEGAHIT/CheckM2（本 goal 严守“绝不往官方 QIIME 前缀额外装包”禁令）；需为 M3 单独创建锁定宏基因组 conda 环境并缓存大型参考索引（数十 GB 哈希核验）后再上线真实插件。本 SPEC 已为 `seq.metagenome.profile` 与 `seq.metagenome.assembly_mag` 写明合成已知群落真值验收标准（见 SPEC 第 2 节各卡片）。
#### 3.1.3 三代测序（ONT 纳米孔与 PacBio HiFi）

- **子流程 A：ONT 信号级到读段**：POD5（Apache Arrow 列式信号容器，替代旧 FAST5/HDF5）→ Dorado 碱基识别（basecaller 模型名与 flowcell/pore 化学版本绑定，如 `dna_r10.4.1_e8.2_400bps_*`）→ barcode/接头拆分（barcoding 匹配策略与端数）→ 含修饰信息读段输出（BAM 带 MM/ML 标签）或 FASTQ。
- **子流程 B：PacBio HiFi**：环形一致性测序（CCS：单分子多轮亚读 self-consistency 纠错）→ 按 `--min-passes`（通过次数）与 `--min-rq`（预计准确度 Q20/Q30）过滤生成 HiFi reads → 高质量扩增子可用 QIIME `dada2 denoise-ccs`（官方 `dada2` 插件提供专门 `denoise-ccs` action，本机缓存 `qiime_cli_contract.json` 已覆盖 `dada2/denoise-ccs` 检查项属插件内能力）或长读组装 Hifiasm-meta/metaFlye。
- **核心卡点**：
  1. **Flowcell/pore 型号与模型错配**：R9.4.1 数据用 R10.4.1 模型碱基识别会产生灾难性碱基错误（同聚物长度严重失真）——预设 `seq.longread.basecall_demux` 的 `forbidden_claims` 已明确写入“R9.4 数据禁用 R10.4 模型”；预检应核对 POD5 元数据中的 flowcell 型号与选定 Dorado 模型字符串中的 `r9.4`/`r10.4` 标签一致性。
  2. **碱基模型与修饰标签丢失**：FASTQ 格式**不保留** 5mC/6mA 等碱基修饰的 `MM`/`ML` BAM 辅助标签（以及移动块/甲基化概率）；把 BAM 转 FASTQ 后声称“同时分析了甲基化”属伪陈述——`forbidden_claims` 已明确写入，若支持导出则必须打 `provenance_dropped_export` 与修饰标签丢失声明。
  3. **barcode 串扰与双端拆分**：多重 barcode（multiplexing）样本中低比例 barcode bleed-through 会造成跨样本污染假阳性；双末端 barcode（双端匹配）显著降低假 barcode 分配但会丢弃 barcode 不完全匹配短读，需报告 `unclassified` 比例而非只报成功拆分部分。barcode 白名单必须防止前缀包含关系误配。
  4. **HiFi 不是配对末端**：HiFi read 是单条一致性读段，若误用 `denoise-paired` 走双端合并流程必然报错或丢弃全部数据；扩增子长度在 HiFi 全长 16S（~1500 bp）下截断策略与 V4 完全不同（不应沿用 250 bp `trunc_len`）。长度多态与假嵌合在 `denoise-ccs` 中需独立验证。
  5. **组装重复区塌陷与过抛光**：长读组装对大型重复（rRNA operon 拷贝）仍可能 collapse，抛光（Medaka/Polypolish）模型若与碱基化学版本不匹配会引入系统性同聚物误差（把真实变异抛平成参考序列），应报告抛光前后碱基一致性与 BUSCO/完整性变化。
- **当前状态**：`seq.longread.basecall_demux`、`seq.longread.hifi_ccs_qc`、`seq.longread.assemble_polish` 全部 `planned`。原因：Dorado 二进制与模型权重未在本机仓库外预置（且依赖特定 CPU/GPU 计算能力），本 goal 不编造 Dorado 运行结果；HiFi `denoise-ccs` 虽在官方 QIIME 内，但 HiFi 专用质控契约（环形 passes/准确度分布/修饰标签声明）尚未完成独立真值基准测试，故诚实保持 `planned` 并把目标验收真值写入 SPEC。
#### 3.1.4 绝对定量测序（Quantitative Microbiome Profiling, QMP 与分子拷贝定量）

- **为什么需要绝对定量**：16S 相对丰度是闭合百分比，总生物量（microbial load）变化会让所有菌的相对百分比反向变动——典型“blooming-taxon illusion”（一个菌大量繁殖使所有其他菌相对份额下降，即便其他菌绝对数没变）。Vandeputte et al. 2017（Nature，`Quantitative microbiome profiling links gut community variation to microbial load`，[10.1038/nature24460](https://doi.org/10.1038/nature24460)）系统展示了肠道微生物组中大量关联在引入微生物负荷后改变方向或显著性。早期组成性方法讨论（如 [10.1038/nmeth.2658](https://doi.org/10.1038/nmeth.2658) 所代表的标记基因调查差异丰度方法论传统）也反复强调零值与采样分数校正问题。
- **三类主流 load anchor（外部负荷锚点）路线**：
  1. **流式细胞计数 + 体积/质量归一**：流式细胞仪直接计数总细菌细胞数（cells/mL 或 cells/g），再乘扩增子各 ASV 的相对比例得到每个类群的绝对细胞负荷（`absolute_i = load_total * p_i`）——直观但对死菌/活菌、细胞聚团、流式门控阈值敏感；总负荷计数表必须与相对丰度表做**显式样本 ID 连接**（`core.crossmodal_align`），严禁按文件行序相乘。
  2. **内标 spike-in 校准**：在提取前加入已知绝对数量的外源参照细胞/合成序列（宿主天然不存在的菌株或合成 barcode），用内标在测序产出中的回收读数比例反推样本原始分子/细胞投入量——卡点在于**内标与样本基质物理/化学性质不完全同质**（裂解效率不同导致提取偏差未完全抵消）、内标加样移液误差本身需 gravimetric/volumetric 校准、内标可能天然携带近缘交叉扩增序列。必须显式报告内标回收率变异。
  3. **定量 PCR / 数字 PCR 标准曲线与分子锚**：用 qPCR 标准曲线（16S 拷贝数/mL）或数字 PCR（分区泊松统计直接计数分子）给出总 16S 拷贝负荷再换算类群绝对量。受 **MIQE 指南**规范约束：MIQE 1.0（Bustin et al. 2009, *Clinical Chemistry*，[10.1373/clinchem.2008.112797](https://doi.org/10.1373/clinchem.2008.112797)）；2025 年更新的 **MIQE 2.0**（*Clinical Chemistry*，[10.1093/clinchem/hvaf043](https://doi.org/10.1093/clinchem/hvaf043)）与数字 PCR 版 **dMIQE**（[10.1373/clinchem.2013.206375](https://doi.org/10.1373/clinchem.2013.206375)）均要求报告扩增效率（常见验收区间约 90–110%，来源为 MIQE 实验可接受标准指引而非物理常数）、标准曲线决定系数 R²、检测限 LOD/定量限 LOQ、无模板对照阴性结果、引物序列/退火温度与抑制物测试。
- **单位换算与 16S 拷贝数陷阱**：从测序分子量/拷贝数换算到“细胞数”时，不同菌种 16S rRNA 操纵子拷贝数（16S copy number, rrn  operon 数）差异可达 1–15 以上——用平均拷贝数统一除，会把高拷贝菌系统性高估、低拷贝菌低估；若不校正必须声明输出单位是“16S 基因拷贝当量”而非“细胞数”。同时 `cells/g wet` 与 `cells/g dry` 必须用含水率换算（本实现 `units.py` `wet_to_dry`/`dry_to_wet` 已内置精确 `1-m` 换算与区间检查，返回 `INVALID_MOISTURE_FRACTION` 拒绝越界含水率）；本实现单位系统对 `mg/L` vs `mol/L` 跨量纲换算要求显式摩尔质量（`MOLAR_MASS_REQUIRED`），对未知单位抛 `UNKNOWN_UNIT`。
- **当前状态**：`seq.absolute.qmp_calibrate` 为 `planned`。原因：QMP 的核心不是一段乘法公式，而是锚点误差传播（移液 CV、标准曲线残差、内标回收方差、细胞计数 CV）与湿/干重/体积/拷贝数的单位元数据强耦合；若只实现无不确定度传播的 `rel_abund * load` 简单相乘就上线，会制造“精确到小数点后三位的假绝对定量”。SPEC 已把合成真值验收标准定为误差容差、单位往返误差 `<1e-12` 与效率区间门禁，列入 M2/M3 路线。

**3.1.5 测序领域全部 11 个原子预设状态汇总（`category = seq`）预设状态清单**

| 预设 ID | 中文名称 | 状态 | 执行引擎 | entry_stage |
|---|---|---|---|---|
| `seq.absolute.qmp_calibrate` | 绝对定量锚定 qPCR/ddPCR 扩增子份额校准（MIQE 2.0） | `planned` | `mixed` | `planned_preflight` |
| `seq.amplicon.diff_abund` | QIIME ANCOM-BC2（BH+diff_robust）主方法与 ALDEx2 敏感性共识差异丰度 | `implemented` | `mixed` | `feature_table` |
| `seq.amplicon.diversity` | QIIME 系统发育树/core-metrics-phylogenetic + betadisper + 未抽平多样性分析 | `implemented` | `qiime2-cli` | `feature_table_and_tree` |
| `seq.amplicon.feature_qc` | QIIME feature-table summarize 与 decontam 评分/审批过滤特征质控 | `implemented` | `qiime2-cli` | `feature_table` |
| `seq.amplicon.raw_qc_denoise` | 扩增子原始双端 FASTQ QIIME 2 manifest/cutadapt/DADA2 默认去噪与分类链 | `implemented` | `qiime2-cli` | `raw_fastq` |
| `seq.amplicon.sepp_insertion` | QIIME SEPP 片段插入参考树模式（UniFrac 拓扑敏感性） | `planned` | `qiime2-cli` | `planned_preflight` |
| `seq.longread.assemble_polish` | 三代/混合基因组组装与多轮抛光质控 | `planned` | `mixed` | `planned_preflight` |
| `seq.longread.basecall_demux` | ONT POD5 Dorado 碱基识别与 barcode 拆分（模型/化学/采样率锁定） | `planned` | `python-uv` | `planned_preflight` |
| `seq.longread.hifi_ccs_qc` | PacBio 三代 HiFi/CLR 子读长合并与 lima 引物 barcode 质控 | `planned` | `python-uv` | `planned_preflight` |
| `seq.metagenome.assembly_mag` | 宏基因组组装、分箱与 MAG 质量分级（MIMAG） | `planned` | `mixed` | `planned_preflight` |
| `seq.metagenome.profile` | 宏基因组短读长去宿主与物种/功能谱生产契约 | `planned` | `mixed` | `planned_preflight` |

测序大类汇总：扩增子 4 个核心预设（`seq.amplicon.raw_qc_denoise`、`seq.amplicon.feature_qc`、`seq.amplicon.diversity`、`seq.amplicon.diff_abund`）已 `implemented` 并真机全绿；宏基因组谱与 MAG、三代碱基识别/HiFi/组装抛光、绝对定量 QMP、SEPP 插入共 **7 个为 `planned`**（各自原因见 3.1.2–3.1.4 及 SPEC 卡片中的目标验收真值）。

### 3.2 领域二：质谱数据分析（ICP-MS、LC-MS、GC-MS、MS/MS、TOF-MS、FT-ICR-MS、离子阱、MSI）

#### 3.2.0 质谱数据交换底座：厂商格式、mzML、CV accession 与 mzQC

- **厂商私有格式 → 开放标准**：Waters `.raw`、Thermo `.raw`、Sciex `.wiff`、Agilent `.d`、Bruker `.d` 为闭源或半闭源格式，跨平台开源解析通常先经 ProteoWizard `msconvert` 转为 mzML（注意 ProteoWizard 部分解码器依赖 Windows 原生 DLL，Linux 下供应商解码支持范围有限）。因此本实现把 **`ms.mzml.ingest_qc`（mzML 标准接入与质控）作为通用质谱上游认证入口**，而“厂商原始 `.raw` 直接解码（`vendor_raw_decode`）”明确列为**未认证参数**（preflight 报 `UNSUPPORTED_PARAMETER`，输入 `.mzML.gz` 也明确提示本认证子集只接未压缩 `.mzML` 路径）。
- **mzML / mzQC 规范真实性核验（`[E2-真机实跑]`）**：
  - **mzML XML Schema**：本机离线缓存官方 HUPO-PSI `mzML1.1.1.xsd`（来源 `https://github.com/HUPO-PSI/mzML`），用 `lxml` 离线编译 XMLSchema 做文档级 XSD 验证（**不依赖运行时联网下载 XSD**，防 XML 外部实体与断网失败）。合成 mzML 文件通过 XSD `lxml` PASS，且经扩展 R `mzR`（版本 `2.44.0`）读取后**扫描数、MS 级数、保留时间 RT 列表与 Python 侧完全一致**。
  - **PSI-MS 受控词表（CV） accession 动态解析**：官方 mzML 元素大量带 `accession="MS:..."` 属性；若不校验 CV 名称一致性，文件里可以写错 CV 编号（例如把基峰离子错标成别的指标）。本机缓存 `psi-ms.obo`（data-version **`4.2.24`**，来源 `https://github.com/HUPO-PSI/psi-ms-CV`），动态解析 `name`↔`accession` 映射。特别记录：质谱质控指标 CV 统一位于 **`MS:4000000`–`MS:4999999`** 号段（`MS:4000xxx`），历史独立的 `qc-cv.obo` 已并入 `psi-ms.obo` 的 `MS` 命名空间（`fetch_benchmark_fixtures.py` 记录了这一命名空间事实）。
  - **mzQC 官方 Schema 全量校验**：mzQC 是 HUPO-PSI 专门用于记录质谱运行质量指标的标准 JSON 格式。本机缓存官方 `mzqc_schema.json`（Draft-07 规范，根对象结构 `{"mzQC": {...}}`），用 `jsonschema` Draft-07 验证器对生成的 mzQC 文档做**完整 Schema 校验 PASS**（不是只检查几个键存在）。
  - **二进制数组解码损坏检测**：mzML `<binary>` 为 base64 编码（可选 zlib 压缩与 32/64 位浮点精度 CV 参数）。篡改或损坏 base64 文本在常规解析器里可能静默截断成短数组导致后续对齐出错；本实现显式捕获损坏 base64 并抛 `MZML_BASE64_CORRUPT`（测试 `test_ms__mzml__ingest_qc_reject_corrupt_base64` 通过），二进制往返性质测试验证原始数值数组经编码解码后精度一致。
#### 3.2.1 ICP-MS（电感耦合等离子体质谱）：校准、漂移、内标与 EPA/SOP 阈值来源诚实分离

- **物理流程与干扰机理**：样品气溶胶经雾化器进入 ICP 等离子体高温电离，四极杆/磁扇形质量分析器按 `m/z` 分离离子计数。关键物理干扰分两类：① **质谱重叠干扰**——多原子离子（如氩氧化物 `40Ar16O+` 在 `m/z 56` 干扰 `56Fe`、`40Ar35Cl+` 在 `m/z 75` 干扰 `75As`、双电荷离子半质量处重叠）与同位素重叠；碰撞/反应池（CRC，He 碰撞或 NH3/O2 反应气）与动能歧视缓解，但残留干扰仍需加标回收（MS）验证。② **物理/基质抑制与空间电荷效应**：高盐基质改变雾化效率与离子传输导致信号整体压低（内标响应同步下降）——所以 ICP-MS **必须加内标元素（IS）**按 ` analyte/IS` 比值信号校正漂移与基质抑制，而不是只用原始强度做外标曲线。
- **校准与序列 QC 流程**：空白 → 校准标准系列（单点或多点，线性或加权回归）→ ICV（初始校准核查液）→ 样品序列（每 N 个样品插入 CCV 校准连续核查与 CCB 连续校准空白、ICB 初始校准空白）→ 加标样 MS/MSD 与平行样 DUP → 冲洗 rinse → 结束 CCV/CCB。无 `run_order`（进样顺序）列时，任何“漂移随时间变化”的时序检查都无法成立——本实现 preflight 发 `RUN_ORDER_MISSING_TIME_SEQUENCE_NOT_EVALUABLE` 警告并把时序项标 `NOT_EVALUABLE` 而不是 `PASS`。
- **EPA 6020B 原文标准 vs 实验室 SOP 数值严格区分（本系统规则包的真实亮点 `[L]` + `[E2]`）**：市面上大量脚本随口写“ICP-MS 加标回收率 70–130% 是 EPA 标准”——我们下载核对了美国 EPA 官网公开 PDF（`https://www.epa.gov/sites/default/files/2015-12/documents/6020b.pdf`，文件 SHA-256 `24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580`），逐页提取文本并编写 `preset-runner/rulepacks/EPA6020B_2014.json`，**只有 EPA 原文明确写了数字限值的才标 `source: "standard"` 并附章节号与英文原句**，其余限值一律标 `source: "lab_sop"` 并注明非 EPA 强制数字。下表由规则包原文直接生成：
| 阈值项 | 来源级别 | 规则包数值/限值摘要 | 标准章节与页码 / SOP 说明 | 核验原文引句或 SOP 声明 |
|---|---|---|---|---|
| `icv_recovery_pct` | `standard`（EPA 原文） | source_pdf_sha256=24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580, low=90.0, high=110.0 | 10.5.1（SW-846 Update V 6020B - 20，PDF 页索引 20） | The acceptance range is 90-110% of the true value. |
| `low_level_readback_pct` | `standard`（EPA 原文） | source_pdf_sha256=24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580, low=80.0, high=120.0 | 10.5.2（SW-846 Update V 6020B - 20，PDF 页索引 20） | the low level standard should quantitate to within 80-120% of the true value. |
| `mid_level_readback_pct` | `standard`（EPA 原文） | source_pdf_sha256=24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580, low=90.0, high=110.0 | 10.5.3（SW-846 Update V 6020B - 20，PDF 页索引 20） | the mid- level standard should quantitate to within 90-110% |
| `ccv_recovery_pct` | `standard`（EPA 原文） | source_pdf_sha256=24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580, low=90.0, high=110.0 | 10.5.5（SW-846 Update V 6020B - 20，PDF 页索引 20） | the analysis result of the CCV standard must be within ± 10% of its true value |
| `cal_min_r_squared` | `standard`（EPA 原文） | source_pdf_sha256=24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580, min_value=0.99 | 10.4（SW-846 Update V 6020B - 20，PDF 页索引 20） | correlation coefficient (r) should be > 0.995 or the coefficient of determination (r 2) should be > 0.990 |
| `cal_min_standards_multipoint` | `standard`（EPA 原文） | source_pdf_sha256=24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580, min_value=3 | 10.4（SW-846 Update V 6020B - 20，PDF 页索引 20） | If a multipoint curve is used a minimum of three standards are required |
| `icb_max_fraction_of_lloq` | `standard`（EPA 原文） | source_pdf_sha256=24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580, max_fraction_of_lloq=0.5 | 10.5.4（SW-846 Update V 6020B - 20，PDF 页索引 20） | must not contain target analytes above half the LLOQ |
| `ccb_max_fraction_of_lloq` | `standard`（EPA 原文） | source_pdf_sha256=24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580, max_fraction_of_lloq=1.0 | 10.5.5（SW-846 Update V 6020B - 20，PDF 页索引 20） | and the CCB must not contain target analytes above the LLOQ |
| `ccv_interval_max_ordinary_samples` | `standard`（EPA 原文） | source_pdf_sha256=24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580, max_ordinary_samples_between_ccv=10 | 10.5.5（SW-846 Update V 6020B - 20，PDF 页索引 20） | Verify the ongoing validity of the calibration curve after every 10 samples, and at the end of each analysis batch run |
| `dry_weight_formula` | `standard`（EPA 原文） | source_pdf_sha256=24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580, formula=C_mg_L * V_L / (W_kg * S_dry_fraction) | 12.2（SW-846 Update V 6020B - 22，PDF 页索引 22） | where: Concentration DW = Concentration on a dry weight basis (mg/kg) C = Digest concentration (mg/L) V = Final volume after sample preparation (L) W =Wet sample mass (kg) |
| `ms_recovery_pct` | `lab_sop`（项目/实验室 SOP） | low=70.0, high=130.0 | 引用说明：项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 r… | 项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 rinse 只规定回到方法 LLOQ 或数据质量目标，不设固定百分比限值。 |
| `msd_recovery_pct` | `lab_sop`（项目/实验室 SOP） | low=70.0, high=130.0 | 引用说明：项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 r… | 项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 rinse 只规定回到方法 LLOQ 或数据质量目标，不设固定百分比限值。 |
| `ics_recovery_pct` | `lab_sop`（项目/实验室 SOP） | low=80.0, high=120.0 | 引用说明：项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 r… | 项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 rinse 只规定回到方法 LLOQ 或数据质量目标，不设固定百分比限值。 |
| `dup_rpd_max_pct` | `lab_sop`（项目/实验室 SOP） | max=20.0 | 引用说明：项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 r… | 项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 rinse 只规定回到方法 LLOQ 或数据质量目标，不设固定百分比限值。 |
| `ms_msd_rpd_max_pct` | `lab_sop`（项目/实验室 SOP） | max=20.0 | 引用说明：项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 r… | 项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 rinse 只规定回到方法 LLOQ 或数据质量目标，不设固定百分比限值。 |
| `is_recovery_low_pct` | `lab_sop`（项目/实验室 SOP） | low=60.0, high=125.0 | 引用说明：项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 r… | 项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 rinse 只规定回到方法 LLOQ 或数据质量目标，不设固定百分比限值。 |
| `is_sequence_drift_max_pct` | `lab_sop`（项目/实验室 SOP） | max=15.0 | 引用说明：项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 r… | 项目/合成 SOP 补充数值（非 EPA 6020B 强制数字）；EPA 6020B Sec. 11.6 第21页对 rinse 只规定回到方法 LLOQ 或数据质量目标，不设固定百分比限值。 |

- **一个体现“不编造标准”的细节（`explicitly_not_fixed_standard_numbers`）**：规则包中 rinse carryover（冲洗残留率）没有设置 EPA `standard` 百分比限值——规则包原文字段明确说明：`EPA 6020B Sec. 11.6 (PDF/印刷页 21) 仅要求冲洗至方法 LLOQ 或数据质量目标（通常约30秒），未给固定百分比阈值`。因此遇到 rinse 残留只有比值而无显式 SOP 限值时，插件只报告相对比值并将阈值判定标 `NOT_EVALUABLE`（判据缺省），绝不把行业口口相传的某个百分比伪装成 EPA 强制标准！同理，EPA Sec. 10.4 校准决定系数原文是 `r > 0.995` 或 `R² > 0.990`（`r²` 文本提取空格见原句 `coefficient of determination (r 2) should be > 0.990`），而 SOP 规则包的 `cal_min_r_squared` 为 `0.99` 且 `source=lab_sop`——两者在报告中并列显示来源，绝不混称。
- **单位一致性硬约束**：浓度比值的回收率（%）对质量浓度缩放不变，但**绝对浓度上限**（如合成 SOP 的 `ccb_max_concentration = 0.5 ug/L`、`icb_max_concentration = 0.5 ug/L`、`rinse_max_concentration = 0.5 ug/L`）是固定物理浓度，不能随用户把输入单位从 `ug/L` 改成 `mg/L` 就把限值也从 0.5 原样照搬（那相当于把限值偷偷放大 1000 倍！）。规则包对此显式声明 `limit_unit: "ug/L"` 与 `unit_ref: "fixed_sop_limit_unit_in_limit_unit_field_independent_of_input_concentration_unit"`；插件统一换算输入浓度与限值到同一单位再比较。单位性质测试 `test_ms__icpms__cal_qc_property_unit_consistency` 与 `ug/L ↔ mg/L` 线性换算实测通过，干重换算遵循 Sec. 12.2 公式（`C_mg_L * V_L / (W_kg * S_dry)`）与 `units.py` 含水率换算。
- **当前状态**：`ms.icpms.cal_qc` 为 `implemented`（正向线性校准 R²≈1、ICV/CCV/MS 回收约 100%、超差合成样被正确标 WARN/FAIL 后验检查、缺 run_order 时序检查 NOT_EVALUABLE）。
#### 3.2.2 LC-MS 非靶向代谢组（Non-targeted metabolomics）

- **核心工具链（XCMS）**：Smith et al. 2006（Analytical Chemistry，`XCMS: Processing Mass Spectrometry Data for Metabolite Profiling Using Nonlinear Peak Alignment, Matching, and Identification`，[10.1021/ac051437y](https://doi.org/10.1021/ac051437y)）开创了基于非线性保留时间对齐、峰匹配与分组中心的非靶向 LC-MS 工作流。本机扩展 R 前缀锁定 **XCMS `4.8.0`**（`MSnbase`/`mzR` 后端）。由于本机未安装 `MsBackendMzR`（`r_api_probe.json` 实测 `has_readMSData: false` 指的是 XCMS 命名空间内不导出 `readMSData`——`readMSData` 由 `MSnbase` 提供），本实现采用 `MSnbase::readMSData(files, msLevel.=1L, mode="onDisk")` 经由 `mzR` 读取磁盘 mzML，并在开头执行 `BiocParallel::register(SerialParam(), default=TRUE)` 强制串行后端（避免多进程 `SnowParam` 在受限沙箱/进程组超时回收下产生孤儿 worker 与非确定性顺序差异），同时 XCMS 4.8 新 API（`XcmsExperiment`、`CentWaveParam`、`PeakDensityParam`、`ObiwarpParam` 等）已由 `r_api_probe.json` 实测核实（`has_XcmsExperiment: true`、`has_CentWaveParam: true`、`has_PeakGroupParam: false`——旧版 `PeakGroupParam` 在新版已被取代，盲抄旧教程必报错）。
- **卡点 1：centWave 参数与峰宽尺度**。`centWave` 核心参数为 `ppm`（质量误差窗口）、`peakwidth`（以**秒**为单位的峰宽范围 `c(min, max)`，非扫描点数也非分钟！）、`snthresh`（信噪比阈值）与 `prefilter`（强度与步数下限）。把色谱峰宽写成 `c(20, 80)` 若仪器峰宽实际是 2 秒会漏掉窄峰；反之基线噪声漂移或单调浓度斜坡若被误检为峰会污染特征表。本实现用数学高斯色谱峰（m/z `200.1`、`350.5`、`455.3`，RT `36`、`56`、`80` s，`peakwidth=c(15,60)`、`ppm=10`）合成 mzML 实跑 XCMS：稳定检出 **3 个特征**（精确对应 3 个真实 m/z 与 RT），而纯单调斜坡信号不被误判为峰（单调斜坡不是局部极大峰形，centWave ROI 局部极值逻辑正确排除）。本机读取 `r_api_probe.json` 记录了 `CentWaveParam` 的 24 个真实形参顺序，所有参数通过命名参数 `do.call` 传入而不依赖位置顺序。
- **卡点 2：RT 对齐与 correspondence（分组）参数耦合**。先用 `PeakDensityParam`（m/z 分箱密度带宽 `bw` 与最小样本比例 `minFraction`）做初始分组，再用 `adjustRtime`（如 `ObiwarpParam` 或 peakGroups 方法）校正保留时间漂移，校完必须**重新 groupChromPeaks** 再 `fillChromPeaks`——顺序颠倒或未重分组会让校正后偏移的峰留在旧分组里。`minFraction` 若默认设得过高会直接把仅在一组存在的真实差异代谢物在分组阶段滤掉（组间特异标志物消失！）；参数须结合实验设计组数显式设置并报告丢弃的特征数。
- **卡点 3：缺失值的物理本质（MCAR vs MAR/MNAR）与盲目填补（文献与统计共识 `[L]`）**。非靶向 LC-MS 矩阵的零/NA 不是一回事：MCAR（完全随机缺失）与 MAR（随机缺失）可部分来自低于检测限的随机采样波动，而 **MNAR（非随机缺失，Missing Not At Random）** 往往代表该化合物在某组样本中真实不存在或低于定量限。Lazar et al. 2016（J. Proteome Research，`Accounting for the Multiple Natures of Missing Values in Label-Free Quantitative Proteomics Data Sets to Compare Imputation Strategies`，[10.1021/acs.jproteome.5b00981](https://doi.org/10.1021/acs.jproteome.5b00981)）专门比较了不同缺失机制下插补策略的表现，证明对 MNAR 数据用全局最小值一半或 KNN 均值填补会人为压低组内方差、制造假显著差异！本实现严格执行两条红线：① **原始未插补特征矩阵单独输出并打标志**（`raw_unimputed` 语义标记），绝不只交一张已被填补掩盖过的矩阵；② `fillChromPeaks` 填补后的矩阵**单列输出并带插补标志**（下游可追踪哪些单元格是填补估算值），同时如实输出各组原始缺失率供判断缺失机制。测试 `test_ms__lcms__untargeted_preprocess_property_matrix_consistency` 验证未插补与插补矩阵维度一致且标记字段正确。
- **卡点 4：批次漂移、校正前提与混杂设计矩阵**。LC-MS 进样序列中响应因子随柱老化/基质累积漂移（run-order 漂移），用 QC 样本做信号漂移校正（如 QC-RLSC 支持向量/loess 趋势校正）是常见做法，但若 **批次（batch）与处理组（group）完全或高度混杂**（例如对照组全排在第一天、处理组全排在第二天），批次校正会把真实生物处理效应一起“校正”掉（或相反把批次效应错当生物效应）——这是不可逆的统计混淆。本实现 `preflight` 在 metadata 同时含 `batch` 与 `group` 列时**计算 `batch × group` 显式设计矩阵秩**（`_batch_group_design_rank`，高斯消元矩阵秩），若秩 `< 1 + (ng-1) + (nb-1)` 期望秩立即以 `BATCH_GROUP_CONFOUNDED` 阻断批次校正（防止从混杂数据里假装把批次拆开），缺 `run_order` 拒绝需要时序顺序的校正模式（`test_ms__lcms__untargeted_preprocess_reject_missing_run_order` 通过）。
- **卡点 5：鉴定置信度等级不得混称（MSI 4 级 vs Schymanski 5 级 `[L]`）**。代谢组学界有两套常被混用的等级体系：
  - **MSI（Metabolomics Standards Initiative）化学分析报告标准**：Sumner et al. 2007（*Metabolomics*，`Proposed minimum reporting standards for chemical analysis`，[10.1007/s11306-007-0082-2](https://doi.org/10.1007/s11306-007-0082-2)）——Level 1 **identified metabolites**（须用**相同实验条件下**参考标准品的至少 2 个独立正交性质匹配，如精确质量+保留时间+MS/MS 谱）、Level 2 putatively annotated（仅凭谱库/文献匹配未跑标准品）、Level 3 putatively characterized compound classes（特征仅指向某化学类别）、Level 4 unknown（已知 m/z/RT 信号但无结构信息）。
  - **Schymanski 等 HRMS 鉴定置信度等级**：Schymanski et al. 2014（*Environmental Science & Technology*，`Identifying Small Molecules via High Resolution Mass Spectrometry: Communicating Confidence`，[10.1021/es5002105](https://doi.org/10.1021/es5002105)）——面向高分辨质谱（HRMS）分 Level 1（confirmed structure，标准品或确凿证据）、Level 2a/2b（probable structure，诊断碎片证据）、Level 3（tentative candidate(s)，多个候选结构）、Level 4（unequivocal molecular formula，唯一分子式）、Level 5（exact mass of interest，仅精确质量）。
  两套等级数字方向近似但细分定义不同（Schymanski 多 Level 4 分子式层与 2a/2b 子级，MSI 把无分子式的纯信号列 Level 4）——报告里**必须写清采用哪套体系**！仅有精确 m/z（即使误差 <1 ppm）最多支持分子式候选（Schymanski L4 或 L5，且还需同位素模式佐证），**绝不能直接标为 Level 1 鉴定**；本实现非靶向输出将未经 MS/MS 标准品确认的特征明确标为未确认精确质量特征并禁止 Level 1 声称。
- **当前状态**：`ms.lcms.untargeted_preprocess` 为 `implemented`（实测 3 真峰检出 m/z 与 RT 正确、组 A/B 面积比约 `3.65`（设定真值 `3.75`）与 `0.26`（设定真值 `0.25`）——注意这里组比接近设定真值源于高斯峰面积积分比例、面积重测线性，未插补矩阵标志正确，group-blind correspondence 与混杂秩预检实测通过）。

#### 3.2.3 GC-MS（气相色谱-质谱）与保留指数 RI、硬电离解卷积

- **特点**：气相色谱分离挥发性/半挥发性化合物（衍生化后极性代谢物亦可分析），主流 **EI 70 eV 硬电离**把分子打碎成高度可重复的碎片谱——优点是谱库匹配重现性好（NIST/Wiley 谱库跨仪器可检索），缺点是分子离子峰常常极弱甚至消失，共洗脱峰的两个化合物碎片互相叠加难以识别归属。
- **核心卡点**：① **保留时间不可跨实验室直接复现，必须换算保留指数（Retention Index, RI）**：线性升温程序下采用 Van den Dool & Kratz 线性保留指数 `RI = 100*n + 100*(tR(x) - tR(n)) / (tR(n+1) - tR(n))`（`n` 为相邻正构烷烃碳数），恒温或特定温程段使用对数保留指数 `100 * log(tR')/log(tR'_n) ...`（需明确温度程序前提）；正构烷烃 ladder 与样品不在同一根极性柱（非极性 DB-5/HP-5MS vs 极性 WAX 柱）上时 RI 表**完全不可通用**（柱极性改变洗脱顺序，如芳烃与酯的洗脱次序反转！）。② **解卷积（deconvolution）假阳性**：重叠共洗脱峰在低 m/z 共有碎片（如 m/z 43、57、91 烃类碎片）高度相关，解卷积算法按形状相似度拆分时容易把柱流失（column bleed，硅氧烷背景特征 m/z **207、281、355** 硅氧烷离子系列）或隔垫流失杂质并成“代谢物”——必须做空白溶剂扣除与硅氧烷 m/z 标记，解卷积纯度（purity）低的峰单列。③ **内标与衍生化不完全**：衍生化（硅烷化 MSTFA/BSTFA）反应效率受样品含水量影响，未完全衍生会生成多峰异构衍生物，内标应分不同保留时间多点加入而非单内标覆盖全程漂移。
- **当前状态**：`ms.gcms.deconv_ri_qc` 为 `planned`（本机 uv venv 暂无经过认证的 GC-MS 解卷积器，NIST 商业谱库有版权许可不可打包进开源发布包——SPEC 已写明 RI 手算误差 `<1e-6` 与同分谱余弦 ≥0.95 的离线合成验收方案与许可边界）。
#### 3.2.4 MS/MS 与 MSxMS（串联质谱、多级质谱与碎片证据）

用户同时提到 `MSxMS`（多级串联 MSⁿ，如 MS³、MS⁴）与 MS/MS：二者在信息流与约束上高度关联，统一在碎片证据规范下处理，并把专门的 MS/MS 质控原子预设 `ms.msmms.qc` 作为入口。

- **核心卡点**：
  1. **前体隔离纯度（isolation purity）与 ¹³C 同位素混入**：四极杆隔离窗口有有限宽度（如 1.3 Da 或 2.0 Da），若窗口内混入了同位素峰（相邻分子/加合离子的 ¹³C 同位素间距 `+1.003355 Da`）或共洗脱背景母离子，产生的子离子碎片并不属于目标分子，直接比对参考谱会得出“存在某诊断碎片”的假阳性（HCD/CID 共隔离干扰是 DDA 文库匹配错误的首要来源之一）。纯化学式的同位素差（`¹³C - ¹²C ≈ 1.003355 Da`）与质子/氢原子质量差（电子质量约 `0.00054858 Da`）是不同物理量，不能混写。
  2. **碰撞能量 CE 标度不可跨平台直接比较**：CID/Q-TOF 常用绝对碰撞能量 **eV**（随前体 m/z 与电荷 z 变化），部分 QqQ/QTOF 平台用归一化碰撞能量 **NCE%**（相对于仪器厂商经验基准 m/z 折算）——直接把 NCE 30 与 CE 30 eV 当同一个能量比较碎片强度会错配谱库。
  3. **多级质谱 MSⁿ（MSxMS）能量逐级耗散与轨迹歧义**：离子阱做 MS³/MS⁴ 时每级隔离碰撞都损失离子数且碎片只能由上一级被选碎片继续裂解产生——一条碎片在 MS² 出现不代表在 MS³ 也直接对应母核，必须维护**碎片谱系树（precursor ion tree / fragmentation pathway）**：每一级节点记录 `(母m/z, 隔离窗, CE, 子m/z, 相对强度)`，禁止把不同分支子离子的碎片跨支拼接成一个分子的“全碎片证据”（片段拼接错误是天然产物结构解析常见幻觉来源）。
  4. **质量误差 ppm 与碎片离子类型**：`ppm = (measured_mz - theoretical_mz) / theoretical_mz * 1e6`（本实现 `formulas.py` `mass_error_ppm`）；碎片匹配必须指定允许误差窗口（QTOF/FT 通常 ±5–10 ppm，低分辨离子阱 unit mass ±0.2–0.5 Da）并区分碎片离子加合/丢失形式（如 `[M+H-NH3]+` 中性丢失、`[M+Na]+` 钠加合与 `+21.9819 Da` 钠氢置换）。
  5. **谱库检索分数与鉴定置信度**：余弦相似度（cosine score）遇到主峰被漏采或高丰度噪声峰会严重偏移；修饰余弦（modified cosine，用于分子网络/GNPS 类比对允许质量偏移对齐同源类似物碎片）只能给出**结构类似/同家族提示**而不能证明具体连接位置；本实现坚持未经标准品正交确认的特征不宣称 MSI/Schymanski Level 1（引用见 3.2.2）。
- **当前状态**：`ms.msmms.qc` 为 `planned`（需读取 MS2 谱图数组并做隔离窗纯度计算与谱库匹配；本版 `ms.mzml.ingest_qc` 已支持 MS1/MS 级数核验底座，MS2 提取工具依赖尚未锁入 uv.lock，不硬写半成品）。
#### 3.2.5 TOF-MS（飞行时间质谱）：ADC vs TDC、死时间与锁质量

- **物理原理**：离子在固定加速电压下获得动能，飞行时间与质荷比平方根成正比：`t = t0 + k * sqrt(m/z)`（所以 **`m/z ∝ (t - t0)²`**）。精确校准必须拟合 `m/z` 与 `sqrt` 时间轴的多项式关系并报告拟合残差分布（校准残差若呈系统性弯曲说明飞行区场不均匀或加速电压波动）。
- **ADC 与 TDC 两种采集硬件的根本差异与卡点**：
  - **ADC（模拟数字转换器，瞬态记录仪）**：对每个时间 bin 记录模拟信号电压幅度再积分成质谱——可同时记录同一 bin 内多个离子（无单离子计数死区非线性问题），动态范围较线性，但受**基线噪声、随机电子噪声与阈值截断**影响，低丰度小峰埋入基线噪声时阈值选取不当会制造“鬼峰”或削平真实小峰（基线扣除窗口与平滑参数必须显式声明）。
  - **TDC（时间数字转换器）**：只记录单个离子到达的离散时间戳（二值事件计数）——时间精度高、背景噪声低，但存在**计数器死时间（dead time, tau）**：前一个离子到达后的极短窗口内第二个离子到达不能被分辨（non-paralyzable 死时间模型下观测计数率与真实计数率满足 `N_obs = N_true / (1 + N_true * tau)`）。在色谱峰顶点或分子离子同位素主峰处真实离子通量极高，TDC 出现**计数饱和与“多击中（multi-hit/pile-up）”丢失**——结果就是高丰度峰的实测峰面积被非线性压低、同位素比失真（轻同位素峰强度超高，重同位素相对比例被高估/扭曲）！不同仪器采集卡的 dead-time 补偿算法不同，若未校正直接把 TDC 高强度信号当线性响应积分，定量曲线高端弯曲。
  - **锁质量（lock mass / internal mass calibration）陷阱**：飞行时间仪器的 m/z 会随温度与加速电源漂移，常用已知外标参考峰（lock mass，如某些稳定的溶剂簇离子或内标肽）实时校正。卡点有三：① **锁质量峰自身不稳定或被目标分析物离子峰重叠**——如果 lock mass 窗口内混入了样品中的真实高丰度离子，把该混合峰当内标去校，就会把样品的真实信号归一化压掉（或错误拉动全场 m/z 轴），因此必须做锁质量窗口内多峰/峰形纯度检查；② **锁质量漂移本身需平滑插值而非逐扫描硬拉**——对单扫描锁质量峰质心噪声敏感，逐扫描按单次偏移硬拉会引入高频质量抖动，应在合理时间窗做稳健局部回归并输出校正前后 RMS ppm 漂移；③ 某些平台使用 **TDC 在线锁质量补偿**与**死时间校正是耦合的**（高强度下锁质量峰到达时间偏移），不能把软件 m/z 校准当成死时间线性化校正。
- **当前状态**：`ms.tof.lockmass_adc_qc` 为 `planned`（纯算法可在锁定 numpy/scipy 下实现，SPEC 已给出 `sqrt` 关系校准残差、TDC 死时间饱和参数还原、锁质量重叠拒绝归一化与 ADC 基线扣除的明确验收测试设计）。
#### 3.2.6 FT-ICR-MS（傅里叶变换离子回旋共振质谱）与分子式指认

- **极高分辨能力与代价**：FT-ICR-MS 测量离子在磁场中的回旋频率并通过傅里叶变换得到质谱，分辨本领 `R = m/Δm` 可达数十万至上百万，可把复杂天然有机质（DOM/石油/代谢组混合物）数千个成分逐一同位素分辨，质量精度可达亚 ppm（0.1–0.5 ppm）。但超高分辨不等于“随便都能给对分子式”：
- **核心卡点**：
  1. **吸收模式 vs 幅值模式、瞬态衰减与峰合并（peak coalescence）**：自由感应衰减信号（FID）时长决定分辨率；若瞬态信号提前衰减（空间电荷 collisions 去相干）或施加窗函数（apodization）过重会展宽峰宽，分辨率下降。当两个 m/z 极近的成分间距小于有效分辨率时发生**峰合并（coalescence）**——合并峰的质心落在两峰之间产生**质量偏移**，且相邻高峰还会通过空间电荷相互作用（image charge 镜像电荷互相吸引）拉偏彼此表观 m/z 并扭曲峰面积比（峰高不能简单当浓度线性比！）。校准必须使用覆盖目标质量范围与强度范围的**多点内部校准**并检查校准残差随 m/z 的分布而非只看一个平均 ppm。
  2. **电子质量与质子质量混用（亚 ppm 精度下立刻超差！）**：计算离子 `m/z` 时，中性分子质量（按中性原子质量加和）与离子 m/z 相差的是**质子质量 `M_PROTON_U = 1.007276466621 Da`**，而不是氢原子质量 `M_H_ATOM_U = 1.00782503223 Da`——两者相差一个电子质量 `0.0005485799 Da`！本实现 `formulas.py` 专门定义了三个常量（`M_PROTON_U`、`M_H_ATOM_U`、`M_ELECTRON_U`）和 `proton_vs_hydrogen_atom_diff_da(n_protons)` 用来显式计算这个差异。算一笔账：在 `m/z = 400`、质量容差 `0.5 ppm`（对应绝对差 `0.0002 Da`）下，电子质量 `0.0005486 Da` 对应 `1.37 ppm`——**如果把氢原子质量当成质子质量代入公式枚举，所有奇偶电子态分子的候选误差都会系统性偏移 ~1.37 ppm，直接把正确分子式排除出 0.5 ppm 窗口**！这是高分辨质谱手写脚本最常见且极难察觉的常数 bug，必须在代码层用显式常数隔离。
  3. **分子式搜索空间爆炸与约束规则**：不给元素边界，仅一个 `m/z` 在 ±0.5 ppm 内能匹配出成百上千个 C/H/O/N/S/P 组合。必须施加化学合理性约束并说明来源：① 元素个数上下界（C/H/N/O/S/P，卤素 Cl/F/Br 默认关闭或显式开启——卤素质量缺陷大，不加边界会产生大量含卤假分子式）；② **DBE（双键当量/不饱和度）非负整数约束**：对含 C,H,N,O,S,P 中性分子 `DBE = C - H/2 + N/2 + P/2 + 1`（若算离子态需把质子化数/电荷明确换算为对应中性等价式再算 DBE，绝不能在离子 m/z 上套中性公式！）；③ **氮规则（Nitrogen rule）与奇偶电子规则**、Senior 规则、H/C 比值经验区间（普通有机物 H/C 多在 0.5–2.5，极端芳香稠环 H/C 可低至 0.3–0.5，生命有机分子通常不过高）；④ **同位素精细结构佐证**：¹³C 间距 `+1.003355 Da` 的强度比可反推碳原子数 `n_C ≈ I(M+1)/I(M) / 0.0107`，³⁴S 同位素（天然丰度约 4.25%，与 ³²S 间距 `+1.9958 Da`）可确认是否含 S 及 S 个数——用同位素包络过滤碳/硫数能砍掉大量错误分子式，但若源内碎裂或背景污染导致同位素比值失真，硬过滤也会误杀，应作为**带不确定度的证据权重**而非绝对布尔门（阈值来源需标注）。
  4. **van Krevelen 图的解释边界与“分子式 ≠ 结构”**：O/C 与 H/C 比值散点图（van Krevelen 图，把脂质/蛋白样/木质素/单宁/碳水化合物区域涂色块）是 DOM 研究的常用可视化，但每个点只代表**一个分子式**——同一分子式对应大量不同官能团位置与立体异构体（同分异构体），FT-ICR-MS 常规质量分析**无法区分同分异构体**，因此不能从 FT-ICR-MS 分子式列表直接说“木质素分子增加了”这种结构级断言（规范用语应为“具有木质素类 van Krevelen 区间 H/C、O/C 特征的分子式簇相对信号增强”——关联性/描述性措辞，本系统 `evidence.py` 结论类型检查与措辞降级正是为此设计）。
- **当前状态**：`ms.fticr.formula_assign` 为 `planned`（纯化学计量与同位素包络算法在已锁 numpy/scipy 下即可实现，列入 SPEC M2 第一批候选；验收方案要求 500 个已知化学式在 0 与 ±0.2 ppm 噪声下测试召回率并单测含氮规则与质子/电子质量差常数）。
#### 3.2.7 离子阱质谱（Ion trap）与 CID 低质量截止（LMCO）

- **物理机制**：三维（Paul 离子阱）或线性离子阱利用射频（RF）电场把离子囚禁在阱内，通过选择性激发（共振 CID，collision-induced dissociation）使母离子与氦/氮缓冲气碰撞碎裂。在经典的**共振激发 CID**工作模式下，阱内四极场稳定性参数与 RF 幅度的耦合决定了低质量碎片能否被稳定囚禁：当 RF 幅度升到激发母离子共振跃迁所需值时，质荷比低于某一阈值的碎片因达到不稳定区参数而被甩出阱外丢失——这就是**低质量截止（Low-Mass Cut-Off, LMCO）**现象。
- **经验比例与陷阱**：经典教科书与仪器经验常把 LMCO 近似记为母离子 m/z 的 **~28%–29%（常见启发值 ~28.5%，即 `q_z` 激发工作点对应的稳定边界比例）**——注意它取决于激活 RF 幅度与具体离子阱几何/软件设置，**不是所有模式下固定不变的普适常数**！后果：
  1. **小分子碎片/特征低 m/z 离子系统性缺失**：例如母离子 `m/z = 500`，LMCO≈28.5% 时 `m/z < 142.5` 的碎片（如很多单糖/氨基酸亚胺离子、小分子有机酸核心碎片）在经典共振 CID 离子阱谱里**根本不会出现**——若拿这类谱去和 **HCD（高能碰撞解离，beam-type 四极杆碰撞池，无共振激发 LMCO 限制）或 QTOF** 的高分辨参考谱做常规余弦相似度匹配，低 m/z 端大片碎片“缺失”会让匹配分数暴跌或错误偏向无低 m/z 峰的候选分子！
  2. **正解**：先在采集元数据中确认碎裂模式（共振 CID 离子阱 vs HCD/碰撞池 CID）；对共振 CID 数据在匹配参考谱时**按理论 LMCO 把参考谱中低于截止的碎片预先屏蔽或降权**（或改用 HCD 模式采集），并把 `lmc_ratio` 参数与实际仪器方法绑定、标注启发来源而非硬写常数 0.285。多级 MSⁿ 在离子阱里还需注意每级母离子隔离纯度与前体丢失（前面几级碎片在下一级 CID 激活窗里需要足够 RF 宽度）。
- **当前状态**：`ms.it.cid_lcmo_annotate` 为 `planned`（LMCO 区间标记与参考谱截止掩码本身逻辑清晰，但需与具体仪器输出 mzML 的 activation type CV 参数（如 CID vs HCD 的 `MS:` accession）绑定测试后再上线；SPEC 已写出 `m/z_parent=1000` 边界测试与 HCD 不误用 LMCO 的告警测试）。
#### 3.2.8 空间质谱成像（MSI，补充子方向）：配准与像素伪重复

- **卡点**：MALDI/DESI 质谱成像的每个像素是一张质谱，面内分辨率与离子化斑点大小绑定，不同组织切片间有位置漂移；基质喷涂不均造成“热点（hot spots）”假强信号。最致命统计错误是把同一组织切片上的数千个像素当成数千个独立生物学重复——`n_observations`（像素数）可达几万，而 **`n_experimental_units`（独立生物学个体数）**只有例如 3 只动物或 3 例病人！如果把像素直接进 t 检验/ANOVA，p 值会小到荒谬（伪重复 pseudoreplication）。`core.crossmodal_align` 与 `stat.ml`/`core.cv_design` 的实验单元/group 泄漏控制是本系统通用的防线；MSI 专属配准与 ROI 区域质控预设 `ms.msi.region_qc` 为 `planned`（SPEC 要求 `n_observations` 与 `n_experimental_units` 分开输出、跨 ROI 边界零平滑泄漏）。
**3.2.9 质谱领域全部 9 个原子预设状态汇总（`category = ms`）预设状态清单**

| 预设 ID | 中文名称 | 状态 | 执行引擎 | entry_stage |
|---|---|---|---|---|
| `ms.fticr.formula_assign` | FT-ICR-MS 超高分辨校准、m_p/m_H 质量约定、含卤 DBE 与公式假阳性过滤 | `planned` | `python-uv` | `planned_preflight` |
| `ms.gcms.deconv_ri_qc` | GC-MS 解卷积、保留指数（LRI 正烷烃 vs Fiehn FAME）与共洗脱 QC | `planned` | `mixed` | `planned_preflight` |
| `ms.icpms.cal_qc` | ICP-MS 校准/内标/漂移/加标/记忆/删失 Tobit 质控与规则包 | `implemented` | `python-uv` | `icpms_sequence_table` |
| `ms.it.cid_lcmo_annotate` | 离子阱共振 CID 低质量截止（LMCO 约 28% m/z）条件化碎片注释 | `planned` | `python-uv` | `planned_preflight` |
| `ms.lcms.untargeted_preprocess` | XCMS 非靶向 LC-MS 峰提取/对齐/分组、group-blind 默认与 QC 漂移敏感性 | `implemented` | `mixed` | `untargeted_lcms_mzml` |
| `ms.msi.region_qc` | 质谱成像 MSI 配准、区域分组与空间自相关鉴别控制 | `planned` | `python-uv` | `planned_preflight` |
| `ms.msmms.qc` | 串联质谱 MSxMS 谱图碎片覆盖、前体纯度与同位素母离子质控 | `planned` | `python-uv` | `planned_preflight` |
| `ms.mzml.ingest_qc` | mzML 1.1.x 纯标准库解析、本地 XSD、TIC/BPC/扫描 QC 与 mzQC 输出 | `implemented` | `mixed` | `mzml_ingest` |
| `ms.tof.lockmass_adc_qc` | TOF-MS 锁质量校准、ADC vs TDC 计数死时间/饱和与质量精度审计 | `planned` | `python-uv` | `planned_preflight` |

质谱大类汇总：`ms.icpms.cal_qc`、`ms.mzml.ingest_qc`、`ms.lcms.untargeted_preprocess` 共 **3 个 `implemented`**；GC-MS、MS/MS、TOF、FT-ICR、离子阱、MSI 共 **6 个 `planned`**（各自算法验收真值与依赖边界已写入 SPEC 对应卡片，不以近似假算法顶替）。
### 3.3 领域三：公共地理数据分析（GEE、QGIS、R 空间栈与公共 STAC 产品）

#### 3.3.1 总体架构判断：元数据发现（连接器）与栅格计算（本地运行器）分离

公共地理数据链路最容易出错的做法是让 Agent 直接对着云端 URL 写一段不受控脚本。本系统将其拆成清晰的两层：① **只读元数据发现层**由连接器 `source.stac.search` 承担（白名单域名、STAC `/search` POST/GET 分页、限流与超时、`PARTIAL_TRUNCATED` 截断标记），产出可哈希、可入 CAS 的 `source-snapshot-v1` 元数据快照；② **本地确定性栅格处理层**由 `geo.*` 原子预设承担（离线计算、显式 `target_crs`、rasterio 窗口读取与掩膜重投影、所有中间波段 `.tif` 哈希入 manifest）。这样公共 API 的临时抖动不会打断已下载/已定位资产的本地复算，也让每次空间统计结果都能追溯到具体的 STAC Item ID 与栅格文件 SHA-256。

#### 3.3.2 GEE（Google Earth Engine）：惰性求值、配额与重投影陷阱

- **惰性计算图与客户端/服务端类型混用**：Earth Engine 代码里的 `ee.Image`/`ee.ImageCollection` 是服务端惰性计算图句柄（proxy object），不是本地数值数组——对 `ee.Image` 直接做 Python `for` 循环或 `if img:` 判断的是**服务端对象的 Python 包装引用**（`ee` 重载了部分运算符但 `if ee_obj` 这类逻辑判断存在客户端与服务端语义陷阱，应使用 `ee.Algorithms.If`），在循环里反复调用 `.getInfo()` 会把一次可批量 map 的计算拆成成千上万次同步远程 HTTP RPC 调用，极慢且迅速耗尽配额。
- **默认投影与 scale 陷阱**：GEE 中许多 `ee.Image` 运算若不显式指定 `projection` 与 `scale`，会采用**默认投影 EPSG:4326（WGS84 经纬度）与默认名义尺度（约 1° 或影像首波段名义尺度）**——例如对 Landsat/Sentinel-2 直接 `reduceRegion` 不指定 `scale=30` 或 `scale=10` 时，会在约 1° 像素网格上聚合出看似合理实则空间分辨率完全错误的数值！同理，重投影函数 `.reproject()` 若在客户端代码里乱用会永久改变输出金字塔（pyramiding policy）且在大尺度上耗费巨额算力（GEE 官方最佳实践建议谨慎使用 `reproject`，靠导出/区域统计时指定目标 `crs` 与 `scale`）。
- **配额与导出任务异步性**：GEE 有严格的并发计算与导出配额限制（错误信息如 `Too many concurrent aggregations`、`User memory limit exceeded`、`Computation timed out`、导出任务队列上限）——高并发无队列请求会批量失败。`Export.image.toDrive` / `toCloudStorage` / `toAsset` 是**异步任务**：提交后只返回 task ID，计算尚未发生；把“已提交任务”报告成“数据已下载到本地”是常见错误陈述。正确做法是把任务提交状态、task ID 与最终导出文件哈希分开记录。
- **去云与 QA 波段差异**：Landsat `QA_PIXEL` 与 Sentinel-2 `SCL`（场景分类）编码含义不同（见 3.3.4/3.3.5），直接用 `cloud` 波段名盲读会报错或错掩；`scl` 类别值在云类别（如 8、9、10）与云阴影（3）上与 QA 位运算规则不能互抄。多时相合成 `median()` 去云虽稳健但会平滑掉物候期内真实短临变化（如洪水峰值），合成时间窗口需与科学假设匹配。
- **GEE 静态 STAC 目录的契约差异**：GEE 公共数据目录在 `https://storage.googleapis.com/earthengine-stac/` 发布的是 **STAC 静态 JSON 目录（文件树 + links 链接）**，**没有 STAC API 的 `POST /search` 检索端点**！客户端若按动态 STAC API 对 `storage.googleapis.com` POST `/search` 会收到 404 或 XML 存储桶错误。本实现连接器在 `normalize_query` 中专门识别该地址并抛出 `STAC_STATIC_CATALOG_NO_SEARCH`（提示应走静态 `catalog.json` 链接导航与客户端过滤，或使用支持 `/search` 的动态 STAC 服务）；`STAC_ENDPOINT_PRESETS` 预设端点也只做白名单域名管理。
- **当前状态**：`geo.gee_plan_and_run` 为 `planned`——运行 GEE 需要**用户本人的 Earth Engine 项目与 OAuth 认证凭据**，本 goal 严禁编造邮箱、注册凭证或绕过登录认证，因此诚实标为 `planned`。SPEC 已设计其无界 `getInfo` 预检阻断与离线 GEE 表达式计划审计验收方案。
#### 3.3.3 STAC API 分页、游标键名与集合 ID 差异（`[E3-在线实测]` 支撑）

- **STAC 版本与端点差异**：STAC 静态目录（`catalog.json` → `links` 导航到子 catalog/item）与动态 STAC API（`GET /collections`、`POST /search` 带 JSON body `collections/datetime/bbox/limit/intersects`）能力不同。本连接器 `source.stac.search` 的 `allowed_hosts` 白名单只含 4 个公共动态 STAC 服务域名：`earth-search.aws.element84.com`（Element 84 Earth Search）、`planetarycomputer.microsoft.com`（Microsoft Planetary Computer）、`stac.dataspace.copernicus.eu`（欧盟哥白尼数据空间 CDSE）、`cmr.earthdata.nasa.gov`（NASA Earthdata CMR）。
- **游标 `next` 与 `merge: false`（2026-12-19 wire 594 实测）**：E84 Earth Search `/v1/search` 返回的分页链接实测为 `{'rel': 'next', 'method': 'POST', 'href': 'https://earth-search.aws.element84.com/v1/search', 'merge': False, 'body': {...}}`，其中 **`body` 里的游标键名是 `next`**（值为类似 `'2023-06-04T19:22:20.267000Z,S2A_..._L2A,sentinel-2-l2a'` 的复合游标串，同时保留原请求参数如 `limit: 2`）！如果分页器自作聪明把游标键改成 `cursor` 或丢掉 `merge=False` 强行合并旧 body，后续页请求就会失效或死循环。本实现 `paginate_stac_next` 严格遵循 STAC API `next` link 规范：`method` 取 link 原值、`merge` 默认 False（False 时用 link 的 `body` 原样作为下一请求体，绝不篡改键名）、并做请求签名 `(method, url, canonical(body))` 去重循环检测。
- **裸日期区间 400 与集合 ID 不匹配静默空集（wire 579/594 实测）**：PC 的 STAC 对 `datetime` 区间参数要求完整 RFC3339 时间戳（`YYYY-MM-DDT00:00:00Z/YYYY-MM-DDT23:59:59Z`），传裸日期区间 `2024-01-01/2024-01-08` 实测返回 **HTTP 400**——本实现 `normalize_query` 预检直接抛 `STAC_BARE_DATE_INTERVAL_REJECTED`（参数阶段就拦住，不浪费网络往返）。另一次实测中，PC 与 E84 在同样 `sentinel-2-l2a` 相关查询条件下出现 `PC features=0` 而 `E84 matched=8, returned=2`：原因是不同服务商集合命名不同（E84 `/collections` 实测同时列出 `'sentinel-2-pre-c1-l2a'`, `'sentinel-2-l2a'`, `'sentinel-2-c1-l2a'` 等多个 Sentinel-2 L2A 集合 ID，PC 的集合列表里是 `'sentinel-2-l2a'`）。若查询了某服务上不存在的 collection，有的服务返回 400、有的返回 200 但 `numberMatched=0, features=[]`——**HTTP 200 空结果不等于该区域该时段无卫星过境**！本系统要求响应 schema 校验 `features` 为 list、分页 envelope 显式区分 `EMPTY_FIRST_PAGE`（`complete=True`）与 `PARTIAL_TRUNCATED`（未抓全），并在配方中提示核对集合 ID 列表。
#### 3.3.4 Landsat Collection 2 Level-2（地表反射率 SR 与地表温度 ST）

- **官方 USGS 缩放系数（`[L]`/`[E2]` 源码常量核对）**：本插件源码常量 `LANDSAT_C2_SR_SCALE = 0.0000275`、`offset = -0.2`，地表温度（`product_type='surface_temperature'`）缩放为 `ST_K = DN * 0.00341802 + 149.0`（报告字段 `landsat_formula_source` 明确标为 `USGS Landsat Collection 2 scaling factors (SR scale=0.0000275 offset=-0.2, ST scale=0.00341802 offset=149.0)`）。若用户输入已经是缩放后的浮点产品（`scale_state='already_scaled'`），插件透传而不二次乘 scale——**二次缩放**（对已缩放反射率再乘 `0.0000275` 减 `0.2` 得到一堆 `-0.199` 左右的废数）是实务中极高发错误，`scale_state` 枚举强制显式声明。
- **`QA_PIXEL` 位运算掩膜（精确位位置）**：本实现 `QA_PIXEL_DEFAULT_BITS = {"fill": 0, "dilated_cloud": 1, "cirrus": 2, "cloud": 3, "cloud_shadow": 4, "snow": 5, "water": 7}`（`QA_RADSAT` 传感器辐射饱和文件作为可选端口 `qa_radsat_file` 输入）。位位置极易与旧 Collection 1 或其他传感器 QA 混淆：**L8/9 的卷云（cirrus）在 bit 2、云（cloud）在 bit 3、云阴影（cloud shadow）在 bit 4、雪（snow）在 bit 5、水体（water）在 bit 7**，而 L4–7 无卷云语义（源码 L207 提示 L4–7 无 cirrus 时应把 `qa_bits.cirrus` 显式设 `-1` 或不纳入 `mask_classes`，`qa_bits` 可传入自定义位映射覆盖默认字典——所以位定义不靠拍脑袋猜传感器型号，而是显式字典参数驱动）。`nodata_dn` 默认 `0`（输入无数据 DN），处理时必须**先按整数 DN/QA 位做掩膜置 nodata，再对未掩膜浮点像素乘 scale 加 offset**——若先乘 scale 减 0.2 再掩膜 DN==0 就会把 fill 像素变成 `-0.2` 并漏过基于原始 DN 的掩膜判断！`nodata` 在输出栅格中以显式 nodata 标记保留。
#### 3.3.5 Sentinel-2 Level-2A（BOA_ADD_OFFSET、Collection-1 重处理与 SCL 重采样）

- **`BOA_ADD_OFFSET` 历史与重处理复杂性**：Sentinel-2 L2A 底光学反射率（Bottom-of-Atmosphere BOA）存储为整型 DN，其偏移规则随处理基线（processing baseline, PB）改变：早期 PB < 4.0 产品无负偏移（`BOA_ADD_OFFSET` 概念等价 0，缩放除 `QUANTIFICATION_VALUE` 即 10000）；PB 04.00（2022-01 底起）引入 `-1000` 的 `BOA_ADD_OFFSET` 以让负反射率值也能用无符号整型表示。**最大的坑**：欧空局后续对 **Sentinel-2 Collection-1 做了历史数据全量重处理**，使得 2017–2021 年“采集日期很老”的产品也可能已经带有 PB 04.00+ 的 `-1000` offset！因此**“采集年份早于 2022 就不用加 offset”这一规则已被历史重处理打破**。
- **本实现的显式决策规则（源码 L429 `offset_decision_rule_zh` 原文核对）**：“仅按显式参数、产品元数据 `BOA_ADD_OFFSET` 或显式 `processing_baseline`(<4.0 时 0) 决定偏移；绝不按采集年份推断（兼容 Sentinel-2 Collection-1 历史重处理）。”具体优先顺序：显式参数 `boa_add_offset`（或逐波段 `boa_add_offset_per_band`）→ 输入 `metadata_json` 中的 `BOA_ADD_OFFSET`（全局或产品元数据逐波段列表 `product_metadata_per_band_BOA_ADD_OFFSET`）→ 显式 `processing_baseline`（仅当明确 `< 4.0` 时取 0）→ 若仍为 `dn_requires_scale` 且没有任何显式/元数据偏移信息则**抛 `PluginError(code='BOA_ADD_OFFSET_METADATA_MISSING')` 拒绝计算**，报错原文明确写“拒绝按采集年份猜测 offset（Collection-1 重处理含 offset）”。公式为 `(DN_float + BOA_ADD_OFFSET) / QUANTIFICATION_VALUE`（`QUANTIFICATION_VALUE` 默认 `10000.0` 且 `exclusiveMinimum: 0`），其中 **`BOA_ADD_OFFSET` 本身带正负号（例如 `-1000`）直接相加，不是再减一次 1000**（符号翻转错误会把整体反射率平移 `+0.1` 或 `-0.2` 量级，测试 `test_geo__sentinel2_sr_prep_property_boa_offset_sign_and_metadata_override` 专门验证符号与元数据优先级覆盖）。
- **SCL 场景分类与重采样规则**：`SCL`（Scene Classification Layer）是**无序整型类别码**（默认标签→整数码映射见 `SCL_LABEL_TO_CODE_DEFAULT`，未知自定义标签抛 `UNKNOWN_SCL_LABEL` 并提示用 `scl_label_inputs` 显式给映射；常用掩膜类别如云阴影 3、中云 8、高云 9、卷云 10、雪冰 11 等由用户通过 `mask_scl_classes` 显式给出或默认配置）。**类别栅格（SCL、QA）绝不能用 `bilinear` 双线性插值重采样**——对码值 4 和 8 插值会得到不存在的码值 6（语义彻底错乱）！本实现强制 **`SCL` 重投影/对齐到波段网格用 `Resampling.nearest`（最近邻）**，而**连续反射率波段在预先掩膜无效像素（预置 `nodata=-9999`）后用 `Resampling.bilinear`**，且先转 `float64` 再加带符号 offset——后验检查专门断言这条重采样规则（源码 L432/L441）。
#### 3.3.6 QGIS（`qgis_process`）、R 空间栈（`sf`/`terra`）与坐标参考系 CRS

- **工具角色差异**：QGIS 强在桌面可视化、地图制图与内置 Processing 算法库（`qgis_process run <alg_id>` 可无头批量运行算法和 `.model3` 模型）；R 空间栈强在统计生态（`sf` 矢量简洁特征几何符合 OGC Simple Features、`terra` 栅格代数与地形/空间统计、`spatial`/`spdep` 空间自相关模型）；Python `rasterio`/`pyproj`（本机 uv 环境已锁 `rasterio 1.5.2`）擅长确定性窗口裁剪、掩膜与栅格重投影。不同工具间的坐标轴顺序约定不同是头号坑。
- **CRS 与轴序 `always_xy` 陷阱**：PROJ ≥6 遵循 EPSG 官方轴顺序——EPSG:4326 官方定义是 **`(lat, lon)`（纬度在前）**，而 GIS 用户写 CSV `lon,lat` 时以为经纬在前。若坐标转换函数未显式统一 `always_xy=True`（强制 X=lon 东向、Y=lat 北向），中国/北京的经纬会互换导致点位掉到地球另一端或“中国跑到纬度 116°N 超出范围报错”，更糟的是落在互换后合法范围内的点会**静默错位**！此外：① 长度（缓冲距离 `buffer`）与面积计算**不能在 EPSG:4326 度数坐标下直接算**（1° 经度在赤道约 111 km、在北京约 85 km，纬度方向也不同）——必须先投影到合适的米制投影（局部 UTM 带或等面积投影如 Albers/Cylindrical Equal Area）再算 `buffer_m`；② 栅格重投影时要区分连续波段（双线性）与类别/QA 图层（最近邻），并注意源 CRS 与目标 CRS 的 `nodata` 传播；③ 基准面转换（如 CGCS2000、WGS84、北京 54 间的 datum shift）不是简单坐标格式变换，精度有限时需在元数据说明。
- **跨工具可复现性**：QGIS `.model3` 模型引用参数名可能随 QGIS 版本变动，且模型内部嵌有相对路径或硬编码图层路径——无头执行前应做模型参数白名单与输入路径重绑定（参考本系统 `bundles.py` 的输入重绑定思想）。
- **当前状态**：`geo.qgis_model_run` 与 `geo.r_spatial_pipeline` 为 `planned`（本机未在仓库外安装锁定 QGIS 或 R `sf/terra` 前缀；`geo.r_spatial_pipeline` 设计走本系统已验证的 `Rscript --vanilla` JSON 桥），而基于 Python `rasterio` 的 STAC 局部提取与 Landsat/Sentinel-2 预处理共 **3 个 `implemented`** 已真机全绿。
#### 3.3.7 MAUP（可变空间单元问题）与空间自相关

- **MAUP 两种效应**：地理聚合数据对“分区边界怎么画（zoning effect）”和“聚合网格多大（scale effect）”高度敏感——同一批点数据按行政区 A 统计与按重新划分边界 B 统计，得到的相关性甚至回归系数符号都可能翻转（ ecological fallacy / MAUP ）。生态与环境研究（如疾病/污染与土地利用关联、景观格局指数）常在多种网格尺度与分区方案下结论不一致，若只挑最显著的一张网格图报告就是空间版 p-hacking。`geo.maup_sensitivity`（`planned`）目标正是强制在多个显式给定分区/尺度方案上重复同一指标并报告分布区间与最小稳定方向一致性，且结合小单元抑制规则（`policy.py` `suppress_small_cells`）保护隐私与统计稳定性。
- **空间自相关与空间交叉验证泄漏**：相邻空间点因扩散/环境梯度天然相关（Moran's I 显著非零；随机分布期望为 `-1/(n-1)`，本实现 `formulas.py` `moran_expected(n)` 已内置）。在空间自相关数据上做随机 K 折交叉验证会让训练集空间近邻直接泄入测试折，使模型预测精度（R²/AUC）严重虚高！`core.cv_design` 与 `stat.ml` 已实现空间/分组策略参数与 `buffer_m` 缓冲区参数（preflight 要求空间策略 `group_column` 显式给出、`buffer_m <= 0` 阻断 `INVALID_SPATIAL_BUFFER`，`stat.ml` 声明了 `group_column` 却用 `cv_strategy='random'` 直接阻断 `GROUP_LEAKAGE_RANDOM_CV_REJECTED` 或要求 G2 豁免）。
**3.3.8 公共地理领域全部 8 个原子预设状态汇总（`category = geo`）预设状态清单**

| 预设 ID | 中文名称 | 状态 | 执行引擎 | entry_stage |
|---|---|---|---|---|
| `geo.crs_grid_support_audit` | 空间数据 CRS 基准/轴序（always_xy）/像元支撑尺度与穿透深度审计 | `planned` | `python-uv` | `planned_preflight` |
| `geo.gee_plan_and_run` | Google Earth Engine 惰性脚本计划、配额预算、导出任务与 GEE STAC 目录预检 | `planned` | `python-uv` | `planned_preflight` |
| `geo.landsat_c2_sr_prep` | Landsat Collection 2 SR/ST 缩放因子与 QA 位掩膜（先掩 fill 后 float 缩放） | `implemented` | `python-uv` | `landsat_c2_geotiff` |
| `geo.maup_sensitivity` | 可变空间单元问题（MAUP）多尺度多区划聚合与空间自相关敏感性 | `planned` | `python-uv` | `planned_preflight` |
| `geo.qgis_model_run` | QGIS qgis_process 模型执行器（stdin JSON、--ellipsoid、offscreen 与 provider 检查） | `planned` | `python-uv` | `planned_preflight` |
| `geo.r_spatial_pipeline` | R sf/terra/stars 空间流水线与 renv/GDAL/PROJ 外部依赖契约 | `planned` | `r-ext-env` | `planned_preflight` |
| `geo.sentinel2_sr_prep` | Sentinel-2 SR 元数据 BOA_ADD_OFFSET 缩放与 SCL 掩膜/网格对齐 | `implemented` | `python-uv` | `sentinel2_geotiff` |
| `geo.stac_discover_extract` | 本地 STAC Item 集合窗口/点位 GeoTIFF 提取与 CRS 显式转换 | `implemented` | `python-uv` | `stac_local_extract` |

### 3.4 领域四：光谱数据分析（紫外-可见吸收光谱、荧光 EEM 与 PARAFAC、化学计量学）

#### 3.4.1 紫外-可见吸收光谱（UV-Vis）与 DOM 常用指数

- **比尔-朗伯定律与十进制/自然对数约定**：吸光度定义是十进制 `A = log10(P0/P) = -log10(T/100)`（`T%` 为百分透过率）。`T% = 10%` 对应 `A=1`、`T% = 1%` 对应 `A=2`、`T% = 0.1%` 对应 `A=3`。当仪器输出 `T% <= 0`（探测器暗电流扣除后过零或负透过率）时 `-log10` 发散——本实现 `formulas.absorbance_from_transmittance_pct` 与插件显式拒绝非正透过率（`ValueError` / 插件码 `TRANSMITTANCE_NONPOSITIVE`），绝不把 `log10` 截断成一个巨大有限数混进平均值。
- **光程归一、稀释倍数与空白扣除域（全部按本机插件源码核对）**：插件 `value_scale` 支持 `'absorbance'`（默认）与 `'percent_transmittance'`（先按上式转 A）；`path_cm`（光程 cm，`exclusiveMinimum: 0` 默认 1.0）与 `dilution_factor`（稀释倍数，`exclusiveMinimum: 0` 默认 1.0）组合得到**归一到 1 cm 光程的校正吸光度**：`a_norm = (A_corr / path_cm) * dilution_factor`（其中 `A_corr = A_sample - A_blank` 为吸光度域扣空白结果）。**空白必须在吸光度域相减**（若空白在 `%T` 域测得，先转 A_blank 再相减；若直接在 `%T` 域用 `T_sample - T_blank` 在物理上完全错误——比尔定律对透过率是指数关系，只有吸光度才是加性线性量！源码 L185 步骤日志明确写出“在吸光度域扣除空白（A_corr = A_sample - A_blank），非 %T 域相减”）。扣空白后出现轻微负吸光度（仪器噪声与比色皿差异）保留并标 `negative_absorbance_after_blank_check`（最小值 `< -0.05` 时给 `WARN` 提示比色皿/基线问题而非静默截断负值为 0）。
- **SUVA254（比紫外吸收，Specific UV Absorbance at 254 nm）**：公式为 `SUVA254 = 100 * A254_1cm_norm / DOC_mg_L`，其中 `A254_1cm_norm = (A254_corr / path_cm) * dilution_factor`（插件源码公式字符串 `SUVA254 = 100 * (A254_corr / path_cm * dilution_factor) / DOC_mg_L`），单位 **`L m⁻¹ mg⁻¹`（即 L/(mg·m)，常写 L·m⁻¹·mg⁻¹ 或文献常用 m⁻¹·(mg/L)⁻¹）**，换算因子 `100` 来自 `100 cm = 1 m` 的长度单位转换。Weishaar et al. 2003（*Environmental Science & Technology*，`Evaluation of Specific Ultraviolet Absorbance as an Indicator of the Chemical Composition and Reactivity of Dissolved Organic Carbon`，[10.1021/es030360x](https://doi.org/10.1021/es030360x)）确立了 SUVA254 与 DOM 芳香性（aromaticity）正相关的经典经验关系。两个高频坑：
  1. **乱乘 2.303**：decadic 吸光度 `A` 本身已经是 `log10` 底，SUVA 定义直接用 `A` 计算**不需要乘 `2.303`**（`2.303` 是把十进制消光系数换算为 Napierian/`ln` 吸收系数时才用的 `ln(10)` 因子）。本实现后验检查名直接叫 `suva254_decadic_no_2.303`，固定测试点 `A254=0.05, path_cm=1, DOC=2` 精确得 `SUVA254 = 2.5`（`100*0.05/2`），误差为 0；同时 `formulas.suva254` 若显式传 `basis='napierian'` 才会走 `2.302585...` 因子并换单位标签（`preflight` 默认认证路径使用 decadic 定义）。
  2. **254 nm 波长点缺失时硬取最近邻**：若仪器扫描步长为 2 nm 或偏移导致波长列没有精确的 `254.0`，用 252 nm 或 256 nm 直接冒充 A254 会引入与光谱陡峭斜率成正比的系统误差！插件参数 `a254_mode` 枚举二选一：`exact_or_fail`（默认，波长轴没有精确 254 nm 时严格报错/不计算该点而不偷换波长）与 `linear_interp_with_flag`（在 254 nm 两侧波长点之间做线性插值，**不外推**——254 nm 超出波长测量范围时仍不取值，且凡插值得到的点都打显式插值旗标 `flag`）。缺 DOC（未在 `metadata`/`doc_column` 给有效正值）时 SUVA 值为 `None`、`suva_status = 'NOT_EVALUABLE'`，后验检查 `suva_doc_availability_honesty` 标 `NOT_EVALUABLE`（`assumptions.not_evaluable` 列入 `DOC 缺失样品的 SUVA254`）——**绝不拿 DOC=1 之类假默认值算出一个假 SUVA**。另外插件为 `suva254` metric 给的 `PASS`/`WARN` 区间 `1.0–5.0 L/(m·mg)` 显式标 `threshold_source='heuristic'` 且引用注明“UV-Vis 常用 SUVA 参考区间仅作启发提示，非通用水质合格限”，不夸大成水质标准限值。
- **光谱斜率 S 与斜率比 SR**：`S` 在 `ln(A)` 域对波长做普通最小二乘拟合，定义为 `S = -OLS_slope(ln(A_norm), wavelength_nm)`（单位 `nm⁻¹`，源码 `slope_formula_note` 原句），拟合时限定在给定波长区间并输出 `r_squared` 与拟合状态（`r_squared` 太低提示该波段偏离指数吸收模型）。`SR = S275-295 / S350-400`（Helms et al. 2008 *Limnology and Oceanography*，`Absorption spectral slopes and slope ratios as indicators of molecular weight, source, and photobleaching of chromophoric dissolved organic matter`，[10.4319/lo.2008.53.3.0955](https://doi.org/10.4319/lo.2008.53.3.0955)——注意正确文献年份是 **2008** 该篇而非早期其他年份，Crossref 已核）：`S275-295` 与 `S350-400` 两段波长区间的斜率之比常被用于指示 DOM 平均分子量与光漂白（photobleaching）程度。斜率必须在 `ln(A)` 域对波长（nm）拟合而非直接对 `A` 线性拟合（直接线性拟合的是浓度依赖斜率，不同浓度样品不可比）。
- **当前状态**：`spectra.uvvis.qc_index` 为 `implemented`（固定点 SUVA `2.5` 精确通过、`T<=0` 拒绝、吸光度域扣空白、254 nm 精确/插值与不外推性质测试、缺 DOC `NOT_EVALUABLE` 全部实测绿）。
#### 3.4.2 荧光激发-发射矩阵（EEM）与 PARAFAC 三维分解

- **数据张量结构**：荧光 EEM 对每个样品测量一个二维矩阵（激发波长 Ex 轴 × 发射波长 Em 轴），`N` 个样品堆叠成三阶张量 `X`（维度 `I × J × K`）。PARAFAC（Parallel Factor Analysis，三线性 CANDECOMP/PARAFAC 模型，教程文献 Bro 1997 *Chemometrics and Intelligent Laboratory Systems*，`PARAFAC. Tutorial and applications`，[10.1016/s0169-7439(97)00032-4](https://doi.org/10.1016/s0169-7439(97)00032-4)）将张量近似分解为 `X_ijk ≈ Σ_{r=1}^{R} a_{ir} b_{jr} c_{kr}`（样品得分/强度 `A (I×R)`、激发谱载荷 `B (J×R)`、发射谱载荷 `C (K×R)`）。与 PCA/SVD 不同，**满足三线性约束的 PARAFAC 具有本质唯一性（essentially unique，仅差因子列排列与尺度缩放），不需要正交旋转即可把数学因子对应到物理荧光团（fluorophores）**——这是 PARAFAC 在荧光 EEM 上不可替代的根本原因。
- **卡点 1：前处理严格顺序与拉曼/内滤效应（IFE）物理**。溶解有机质（DOM）荧光测量有三大物理干扰：
  1. **空白/背景信号**：溶剂与超纯水本身的背景荧光需在输入端统一扣除（本实现支持 `blank_subtract=True` 配显式 `blank_mean_value` 均值常数扣除，`prep_steps_applied` 逐步记录）；
  2. **拉曼散射归一（Raman normalization）**：仪器光源强度与探测器灵敏度随时间漂移，常用超纯水的拉曼散射峰积分面积把荧光强度换算为 **Raman Units（R.U.）**——本实现 `raman_normalize=True` 要求显式提供正的 `raman_area`（否则抛/阻断 `RAMAN_AREA_REQUIRED_POSITIVE`），按 `X / raman_area` 归一；
  3. **内滤效应（Inner Filter Effect, IFE）**：有色 DOM 吸光很强时，入射激发光在进入样品液柱途中就被大量吸收（初级内滤），激发出的荧光在射出液柱到达探测器前又被样品自身吸收（次级内滤），导致**高浓度样品表观荧光强度不再随浓度线性增长（荧光曲线“平台”甚至“下降”）**——若不做 IFE 校正，PARAFAC 会把高吸光度样品的信号人为压扁，使因子得分与真实浓度脱节、激发谱载荷被扭曲！在比色皿几何近似对称光路（激发光束与发射光束在液池中心交叉）下，标准 Beer-Lambert 衰减近似公式为乘性校正因子 **`F_corr = F_obs * 10^((A_ex + A_em) / 2)`**（`A_ex`、`A_em` 为对应 Ex、Em 波长处的十进制吸光度，教材依据 Lakowicz *Principles of Fluorescence Spectroscopy* 第 3 版 2006 [10.1007/978-0-387-46312-4](https://doi.org/10.1007/978-0-387-46312-4)）。本实现严格按源码顺序执行 **空白扣除 → 拉曼归一 → IFE 乘性校正**（顺序记录在模型 JSON `prep.order`：`blank_subtract` → `raman_normalize` → `ife_scale` → `scatter_mask_from_raw_finite_and_bands`），IFE 具体实现为 `corr_ife = 10.0 ** ((ex_abs[:,:,None] + em_abs[:,None,:]) / 2.0)` 广播乘到张量上（吸光度曲线来自输入 `absorbance` 曲线 CSV 的 `ex_nm` 列映射到 Ex/Em 轴或显式标量 `absorbance_scalar`；缺吸光度且未 `skip_ife` 直接抛 `ABSORBANCE_REQUIRED_FOR_IFE`）。`skip_ife=True` 是显式科学豁免：技能 preflight 强制追加 **`G2` 人类审批门禁**（`IFE_SKIPPED_REQUIRES_G2`），并在报告中输出 WARN 后验检查 `ife_explicitly_skipped` 与 `ife_corrected=false`，绝不冒称已做 IFE。同时若校正前最大总吸光度 `max(A_ex + A_em) > total_absorbance_threshold`（默认 **`1.5`**，`threshold_source='heuristic'`）给出 WARN `high_total_absorbance_dilution_recommended` 建议稀释后复测——因为吸光度太高时交叉光束几何偏离线性 Beer-Lambert 假设，公式近似本身失效，**软件乘一个修正因子救不了被非线性吃掉的物理信号，只能提醒重做稀释实验**。
- **卡点 2：瑞利散射 mask 的权重极性与观测位置非有限防护**。瑞利散射（Rayleigh scattering）发生在 `em = ex`（一级瑞利）与 `em = 2*ex`（二级瑞利）附近，强度高且非荧光信号；此外一阶拉曼水峰位于固定频移位置，未预扣除时也是窄带伪影。PARAFAC 对 NaN 敏感——朴素做法把散射带设成 `NaN` 或 `0` 直接喂进普通最小二乘 ALS，会要么报错要么把 `0` 当成“真实零荧光观测”往下压因子曲线！正确做法是**加权最小二乘 + 观测掩码权重 `W`**：本实现 `_build_scatter_mask` 生成权重矩阵 `W`，`W=1` 表示真实有效观测位置，`W=0` 表示被屏蔽位置（**一级瑞利 `|em - ex| <= scatter_ex_halfwidth_nm`**（默认 `10.0` nm）、**二级瑞利 `|em - 2*ex| <= scatter_em_halfwidth_nm`**（默认 `12.0` nm）以及**原始输入中非有限的单元格**）；屏蔽位置不计入目标损失函数（加权 ALS 在每轮对每个观测子集做非负最小二乘 NNLS 更新，权重 `W=0` 的位置梯度为零——我们专门做了性质测试：**把 `W=0` 位置的输入值改成任意巨大正数，拟合出的因子模型完全不变**！测试 `test_spectra__eem__parafac_property_scatter_mask_not_observed_zero` 通过）。`scatter_mask` 的位置始终由原始 `X_raw` 的非有限分布与波长几何确定，不受前处理数值缩放影响；且插件在 ALS 前显式检查 `W=1` 位置预处理后不得出现 `NaN/Inf`（否则抛 `PARAFAC_NONFINITE_AT_OBSERVED_POSITIONS`——例如空白扣成了非法值或拉曼面积异常会在 W=1 处暴露并阻断，绝不带着坏数据拟合）。区分一个细节：**Rayleigh 弹性散射是非线性的谱带外推干扰需 mask 权重排除，而水拉曼峰通常是加性窄峰应通过超纯水空白拉曼扣除或拉曼带掩膜专门处理**，两者混为一谈会留残峰。
- **卡点 3：非负约束、多起点局部极小与因子排列置换对齐（label switching）**。荧光纯组分浓度谱与发射/激发谱物理上非负（噪声扣除可能产生微小负值），因此非负约束 CP-ALS（加权非负交替最小二乘，逐观测子集 NNLS）比无约束最小二乘更符合化学物理、防止一个组分为负另一个为正的“数学抵消假组分”。但 CP-ALS 目标函数非凸，随机初始化可能陷入局部极小；同时非负 CP 的解本质上只差**因子列的排列顺序与列尺度乘子**——多起点（参数 `n_starts` 默认 5，范围 1–20）之间比较解或合并时，如果不先把第 k 次运行的第 1 列与第 m 次运行的第 2 列对应起来就直接平均，会把三个不同荧光团的谱平均成一团四不像！本实现用 `linear_sum_assignment`（匈牙利最优指派算法）基于载荷相似度对多起点因子做**列匹配对齐**后再比较目标函数选优，并做归一化约定（B 矩阵各列 L2 范数归一为 1、外积 `outer(B_r, C_r)` 的最大元素缩放为 1，全部尺度吸收进样品得分列 `A[:, r]`——保证输出 `B/C` 形状与 `A` 强度尺度有固定、可复现的约定）。
- **卡点 4：组分个数 R 的选择（拆半验证与核心一致性的正确地位）**。荧光 PARAFAC 选几个组分（3 个还是 4 个）不能只挑残差最小的（残差随 R 单调不增！）或只看单一指标：
  - **拆半验证（split-half validation）**：把样品随机分成两半（可多次配对，`split_halves_pairs` 默认 3 对）各自独立拟合 PARAFAC，比较两半得到的激发谱载荷与发射谱载荷相似度。**Tucker 一致性系数（Tucker Congruence Coefficient, TCC）**定义为两向量余弦归一化内积 `TCC(b1, b2) = <b1, b2> / (||b1||*||b2||)`（值域 [-1,1]，对正交非负光谱越接近 1 越一致，同一起点顺序也要先做 `linear_sum_assignment` 最优配对防排列错位）。本实现报告 `tcc_ex`（Ex 载荷 TCC）、`tcc_em`（Em 载荷 TCC）、`tcc_product`（乘积或联合配对度量，按报告字段原义）与 `min_tcc`，参考阈值参数 `tcc_threshold` 默认 **`0.95`**（常用经验标准 `TCC > 0.95` 视为高度一致，须标启发来源）。若两半拆分的某因子 `min_tcc` 低于阈值，说明该组分在数据子样本间不稳定，不能硬说有 R 个稳健荧光团。
  - **核心一致性（Core Consistency, CC）的适用条件与局限**：CC 衡量三线性超对角核心张量近似程度（理想三线性模型 core 接近单位对角阵）。但文献提醒 **Tucker core consistency 在受限模型下有特定适用范围**——我们核验到的文献为 `Tucker core consistency for validation of restricted Tucker3 models`（*Analytica Chimica Acta*，[10.1016/j.aca.2012.02.028](https://doi.org/10.1016/j.aca.2012.02.028)），标题即指出其针对 **restricted Tucker3** 模型的核心一致性验证理论（把基于 Tucker3 核心一致性直接套到强非负/非三线性或偏离 Tucker 结构的 PARAFAC 上解读时需知其假设边界）。本实现把残差拟合、多起点重复一致性、拆半 `tcc_ex/tcc_em` 与核心诊断并列报告供人类判断，不拿某一个 CC 数字自动拍板组分个数。
- **卡点 5：`project` 模式（新样品投影到已训练模型）的冻结不变量**。拿到新一批 EEM 样品时，**绝不能把新样品拼进旧样品重新拟合 PARAFAC**（重拟合会改变所有因子方向，前后两批 Fmax 不再可比！）。正确做法（PARAFAC 投影/评分固定模型）是固定训练得到的 `B`（激发载荷）与 `C`（发射载荷）以及前处理参数、散射掩码参数、吸光度校正曲线，只对新样品解非负样品得分 `A_new`（非负最小二乘 `X_new(i) ≈ B * diag(A_new[i]) * C^T`）。本实现 `mode='project'` 强制要求 `model_coefficients` 输入（`MISSING_MODEL_FOR_PROJECTION`）并使用冻结模型 JSON 中保存的 `B/C`、预处理参数（含 IFE 设置与训练集平均吸光度冻结曲线 `frozen_abs_spectrum`，按 `np.interp` 在训练原始吸光度波长轴范围内取值且**禁止范围外插**）、散射掩码半宽，且核验新数据 Ex/Em 波长网格与训练波长轴匹配（越界范围拒绝而非悄悄截断或外推）。输出列名固定为 `F1..FR`（训练因子顺序），并通过了**样本行置换等变测试**（打乱新样品输入行顺序，输出的每个样品行得分向量与列顺序保持严格对应不变——`test_spectra__eem__parafac_project_property_frozen_column_order_equivariance`）。
- **当前状态**：`spectra.eem.parafac` 为 `implemented`（fit 与 project 两模式全部真机通过：散射 `W=0` 权重极性测试、非负性与列范数归一、多起点匈牙利匹配、拆半 TCC 指标齐全、IFE 缺吸光度阻断、project 冻结与行置换等变）。
#### 3.4.3 光谱化学计量学校准（PLS/PCR/SNV 预处理与泄漏）

- **典型定量流程**：紫外/近红外/中红外漫反射或荧光光谱矩阵 `X (n_samples × p_wavelengths)` → 光谱预处理（SNV 标准正态变量变换消除颗粒散射尺度差异、MSC 多元散射校正以平均谱为基准回归基线与斜率、Savitzky–Golay 一阶/二阶导数消除基线漂移、波段选择/截噪）→ 潜变量回归（PLS-DA/PLS 回归或 PCR）→ 交叉验证选主成分数 `n_components` → 独立外部测试集验证 → 报告 `RMSECV`/`RMSEP`/`R²_pred` 与 `RPD = SD(y)/RMSEP`（`RPD` 的经验分档如 >2.0 粗筛、>2.5 良好、>3.0 高精均为领域经验启发值而非统一法定阈值）。
- **核心卡点：预处理与特征选择的交叉验证泄漏**。SNV 对**单行光谱自身**做均值标准差归一化，本身不跨样本学习参数；但 **MSC 的平均参考谱、导数前的波长平滑滤波全局参数、波段选择（如按全数据与 y 的相关性/VIP 值挑 20 个波长）、异常样本剔除**都是**从训练数据学出来的变换**！如果在交叉验证划分之前先对全部样本（含测试折）算平均参考谱做 MSC 或挑波长，测试折的光谱分布信息（甚至 y 标签信息）就已经泄漏进预处理模型——导致 `R²_cv` 看起来高达 0.98 而到新批次样品上掉到 0.3（典型仪器模型上线即失效惨案）。任何预处理和特征选择都必须封装为 sklearn `Transformer` 放进 `Pipeline` 在**每个训练折内部 fit**、在测试折仅 `transform`（本实现 `stat.ml` 已对所有分类器强制 sklearn `Pipeline`+`ColumnTransformer` 折内 fit 架构，并有置换标签 y 阳性对照测试验证模型在无真实信号数据上 OOF 表现回落到基线附近；光谱定量专属预处理算子封装在 `spectra.chemometrics_calibrate` `planned` 中按同一规范设计）。
- **当前状态**：`spectra.chemometrics_calibrate` 为 `planned`（`spectra` 类 `spectra.uvvis.qc_index`、`spectra.eem.parafac` 与 2026-12-20 新增的 `spectra.plate_fluor.enzyme_kinetics` 共 3 个均已 `implemented`）。

#### 3.4.4 酶标仪荧光动力学土壤酶活测定专题调研（新增 `spectra.plate_fluor.enzyme_kinetics`，`implemented`）

> 调研背景（2026-12-20 用户新增需求）：酶标仪内对加入土壤溶液（悬液或提取液）后的微孔板各孔定时检测荧光强度变化，需要**自动选择合适线性区间**做线性拟合、以斜率代表酶活性；进一步由荧光强度换算酶活时，需要**同一样品在抑制剂存在下的背景**与**荧光标记物–浓度标准曲线**。用户原话同时提到“以 t 时刻的荧光强度为横轴，荧光强度的变化为纵轴”，本节给出量纲辨析、文献核验的需求与卡点调研，以及已落地的对应分析方法设计（实现规范全文见 SPEC 8.8 节与卡片 `C-46`）。

**（1）荧光底物化学、酶种与测定原理（为什么荧光会随时间上升）**

- 土壤胞外酶微孔板荧光法把游离荧光团（最常用 **4-甲基伞形酮 MUB / 4-MU**，其底物常写作 MUB 衍生物如 MUB-β-D-glucopyranoside）通过可被目标酶水解的化学键（糖苷键、磷酸酯键等）连接到特异性底物基团上。未裂解的结合态底物荧光很弱或被猝灭，目标酶催化水解后释放游离 4-MU，在匹配激发/发射波长下产生随产物累积而增强的荧光。Bell 等 2013 在 *Journal of Visualized Experiments* 的高通量荧光土壤胞外酶方案（DOI `10.3791/50961`）明确阐明了这一机制，并强调测得的本质是**潜在酶活性（potential enzyme activities）**——因为方案在 pH 缓冲液中以**非限制浓度底物**加入，以控制底物限制、扩散差异与土壤 pH 差异，读数按干土质量与时间归一。
- **典型酶与标记物并非全部共用一条标曲**：常见 C 获取水解酶 BG（β-葡萄糖苷酶）、AG（α-葡萄糖苷酶）、CB（纤维二糖苷酶/纤维二糖水解酶）、XYL（β-木糖苷酶），N 获取相关的 NAG（N-乙酰-β-氨基葡萄糖苷酶），P 获取 PHOS（磷酸酶，pH 敏感需区分酸性/碱性缓冲体系）常用 4-MU 连接底物与 **4-MU 标曲**（如 Ex 365 nm / Em 450 nm 附近）；而肽酶 LAP（亮氨酸氨基肽酶）常用 **7-氨基-4-甲基香豆素 AMC** 底物与 **AMC 标曲**；总非特异性酯酶/水解活性可用 **FDA（荧光素二乙酸酯）**生成荧光素（fluorescein）测定（Adam & Duncan 2001，DOI `10.1016/s0038-0717(00)00244-3`）。**不同荧光团的摩尔消光/量子产率与波长不同，标曲绝不能跨标记物混用**：本预设不硬编码理论消光系数，而要求输入实测 `standard_curve` 并用 `enzyme_label`、`fluorophore_label` 记录体系标签。
- **缓冲与温度**：Bell 2013 摘要指出土壤悬液典型使用 **50 mM 乙酸钠缓冲液或 50 mM Tris 缓冲液**（pKa/缓冲区间匹配土壤 pH）。微孔板光学上常用**黑色 96 孔板**减少孔壁反射杂散光与相邻孔串光，板底读数与恒温控温减少液面弯月面和蒸发/温差影响。荧光法灵敏度高于比色法，但 Bell 2013 同时警示土壤杂质干扰（猝灭/浊度散射）和**荧光化合物的光不稳定性/光漂白**风险，操作需避光。Saiya-Cork、Sinsabaugh、Zak 2002（DOI `10.1016/s0038-0717(02)00074-3`）是 MUB 微孔板土壤胞外酶生态应用的代表文献。German 等 2011 方法优化研究（DOI `10.1016/j.soilbio.2011.03.017`）及其后续正式勘误（DOI `10.1016/j.soilbio.2011.11.002`）与公开评论（DOI `10.1016/j.soilbio.2011.12.020`）说明土壤酶微孔板方法在缓冲、底物浓度、格式选择上存在持续的优化与学术讨论，引用 SOP 数值时须核对勘误而不应凭印象固定魔法数。Deng、Popova、Dick 2013（DOI `10.1016/j.apsoil.2012.11.002`）比较了台式与微孔板格式的吸光/荧光土壤酶活测定，提示板格式与台式结果不可无条件等同互换。

**（2）端点孵育范式 vs 用户场景的连续动力学范式**

- **文献主流端点（endpoint）方案实例**（Frontiers in Climate 2026 蔬菜地酶指示物方法段 2.2.1，DOI `10.3389/fclim.2026.1973949`，已逐段读取全文核对）：
  - 6 种水解酶底物 BG、NAG、AG、CB、PHOS、XYL（底物储备液以去离子水配为 200 μM；文中指出完整 N 获取酶还常含 LAP，该文未测 LAP 故酶化学计量简化使用 NAG）；
  - 土样 **1.2 g（±0.03 g）+ 40 mL 50 mM 乙酸钠缓冲液**制成悬液；**分设标曲板（土壤悬液 + 系列 MUB 标准液）与底物板（土壤悬液 + 各底物）**——标曲板加入相同土壤悬液，属于**土壤基质匹配标准曲线（soil-matrix-matched standard curve）**；
  - MUB 钠盐标准品设 **12 个浓度 `0, 2, 4, 8, 12, 16, 20, 30, 40, 55, 75, 100 μM`**；注意单位恒等 **`1 μM = 1 μmol/L = 1 nmol/mL`**，所以这套标曲数值恰好就是 `0–100 nmol/mL`；
  - **35 °C 孵育 90 min** → `3800 rpm` 离心 1 min 去土粒 → 取 **250 μL** 上清转入**黑色 96 孔板** → 酶标仪 **Ex 365 nm / Em 450 nm**（Synergy H1，Gen5 软件）读一次荧光；
  - **标曲 `R² < 0.99` 拒收**；酶活以 **`μmol MUB/(kg 干土·h)`** 报告，土壤含水率由 **105 °C 24 h** 烘干重确定。
- **端点法的固有盲区与连续动力学法的补偿**：端点法只在固定孵育终点测一次荧光，把整段时间平均成速率——它无法知道孵育前几分钟是否还没混匀/到温、后半程底物是否已大量消耗或产物已积累到标曲非线性区、光漂白是否随时间改变了斜率。用户在酶标仪内**定时连续读数**的动力学法直接记录完整轨迹 `F(t)`，能显式剔除初始非线性段与后期弯曲段，但也引入了新的数据分析卡点（下文逐条拆解）。连续微孔板动力学测量在一般酶学中也已有专门方法学实践（如 Smith 等 2009 连续微孔板酶测定，DOI `10.1016/j.ab.2009.07.019`）。

**（3）坐标轴表述的量纲澄清（必须最先向用户讲清的一件事）**

用户提出“以 t 时刻的荧光强度为横轴，荧光强度的变化为纵轴……斜率代表酶活性……从荧光强度换算为酶活”。严格按酶动力学定义推导：

```text
产物浓度标曲（线性段）:   F(t) = a_cal + b_cal * C(t)   =>   C(t) = (F(t) - a_cal) / b_cal
酶促速率（浓度时间变化率）: v_C = dC/dt = (1 / b_cal) * dF/dt
斜率-截距平移恒等式:       设 ΔF(t) = F(t) - F(t0)，则 OLS 下 slope(ΔF ~ t) ≡ slope(F ~ t)
反之若真把横轴设为 x = F(t):
  情形 A：纵轴 y = F(t) - F(t0)  -> y = x - F(t0)，是一条斜率恒等于 1.0 的直线，与酶活大小完全无关；
  情形 B：纵轴 y = 相邻步荧光增量 ΔF_step = F(t_i) - F(t_{i-1})  -> 拟合斜率衡量“相对荧光比值随强度如何变化”，
          单位是 RFU/RFU（无量纲比值/间隔），量纲不是 RFU/min，也不是 (nmol/mL)/min，不能经 b_cal 换算酶活。
```

因此本方法采用**安全且信息无损**的处理：主酶活永远来自**横轴 = 时间 `t`、纵轴 = 荧光强度 `F(t)` 或 `ΔF(t)`** 的线性窗斜率（参数 `x_axis_mode="time"` 默认）。同时保留显式选项 `x_axis_mode="intensity_change_vs_intensity"`：开启后主酶活照常计算，另附 `relative_fluor_change_slope` 指标满足用户对字面坐标指标的查看需求，但指标级与文档级均强制标明 `is_time_rate=false, convertible_to_enzyme_activity=false` 并列入 `forbidden_claims`，从机制上阻断错误量纲换算。

**（4）十大实际需求与卡点深度拆解及本方法对策**

**卡点 1：加样–混匀–进板–首次读数延迟、热平衡滞后，与整板逐孔扫描的相位差**
- **实际表现**：土壤悬液/底物注入孔后需要振荡混匀、孔内液体升到设定孵育温度才达到准稳态酶促速率；前几到十几个读数点的瞬时斜率往往偏低或不稳定（混合/扩散/温度梯度滞后）。此外酶标仪在一个读数循环内是逐孔顺序扫描的，第 1 列孔与第 12 列孔在同一 cycle 标签下的真实采样时刻相差数十秒甚至分钟；中途开盖/振荡读数还会产生时间戳抖动。
- **典型错误**：① 机械地把“前 5 个点”或整段第 1 个点拟进去，混入滞后段拉低斜率；② 按 DataFrame 行号或 cycle 序号把样品孔 `F_S` 与抑制剂孔 `F_I` 直接逐行相减再拟合——时间戳错位会把基线斜率的一部分误算成差值。ICEKAT 专门设置参数 `Enter Time Between Mixing and First Read` 记录混匀到首次读数的时间延迟，正说明混匀延迟是酶动力学软件的公认处理项。
- **本方法对策**：① 显式参数 `search_t_min`/`search_t_max`（单位随 `time_unit`）允许用户基于预实验明确跳过混合/预热窗口；② 自动候选窗门控（二次曲率 p 与曲率比）也会淘汰仍带强非线性的早段爬升窗；③ **背景斜率在样品选中窗的真实时间区间 `[t_lo, t_hi]` 内用背景孔自己的时间戳分别拟合 OLS 斜率，再做斜率相减**（OLS 对平移不变，时间网格错开甚至整体平移 +0.37 min 也不改变线性速率差），天然规避逐行相减伪差。

**卡点 2：底物消耗/产物累积使曲线弯曲，手选窗主观、最大化斜率自动法追伪峰**
- **文献证据**：ICEKAT（Olp、Kalous、Smith 2020，DOI `10.1186/s12859-020-3513-y`，开放全文）直指酶动力学研究普遍在 Excel/Prism 里人工框选线性段，费时且易受主观偏差影响。其默认自动策略 `"Maximize Slope Magnitude"` 对三次样条平滑轨迹求一阶导数并最大化斜率幅度——在噪声尖峰、气泡散射突跳或局部波动时容易选中并非真实初始速率的陡段。文章同时给出更尖锐的警告：**选取初始段之后的时间窗会低估初速度**，用于 Michaelis–Menten 拟合时会**高估表观 `K_M`、甚至把米氏曲线伪造成 S 形**（类似协同效应假象）。
- **本方法对策（与 ICEKAT 默认最大斜率策略明确区分）**：不追求单窗斜率最大值，而是枚举满足最小点数与最小时间跨度的连续时间窗，联合要求：① `R² >= window_min_r2`（默认 0.98，启发值）；② 二次项 `b2` 双侧 t 检验 `p >= curvature_alpha`（默认 0.10）且无量纲曲率幅度 `|b2|*span/|b1| <= max_abs_curvature_ratio`（默认 0.05）；③ 残差 Durbin–Watson `DW >= min_durbin_watson`（默认 0.8）抑制未建模系统弯曲/漂移；④ 可选斜率平台一致性门（与前后等点数相邻窗斜率相对差 `<= slope_stability_tol`，默认 0.15，至少一侧通过，全序列窗无邻窗时豁免并记录）。排序默认 `initial_preferred_longest`：在最大跨度容差带（`span_tie_tolerance_frac` 默认 5%）内**优先最早 `t_start`**，再按 R² 与索引确定性决胜——既取长平台，又不漂移到后期底物消耗段。所有规则无随机并列歧义、完全可复现。
- **反 p-hacking 硬约束**：ICEKAT 原文明确警告不得为了让 Michaelis–Menten 拟合更漂亮而反向操纵初速拟合时间窗。本预设把“禁止为使底物浓度–速率关系更符合 Michaelis–Menten 而回挑时间窗；手动改窗必须改参数重新生成 RunPlan 并经批准（`plan_sha256` 绑定）”写进 manifest `forbidden_claims`。`manual_fixed` 手动窗允许用户复核指定区间，但强制标注 `window_selection_source=user_manual_fixed` 并如实计算 `manual_window_gates_passed`（未过门时 postcheck WARN、不冒充自动选优）。
- **R² 阈值的信噪比局限诚实告知**：`R²` 同时受噪声水平与斜率大小影响，极低活性近平直轨迹即使几何上完全线性，`R²` 也可能低于 0.98。因此 SPEC 与文档明确：低活性研究可调低 `window_min_r2` 并主要依赖曲率 p/曲率比/DW 把关几何线性，或用 `manual_fixed`；默认 `R²` 门适合常规有明显信号累积的酶活区间，绝不把 `R²` 低简单解释为“样品坏了”。
- **找不到合格窗绝不硬塞数值**：默认 `allow_fallback_window=false` 时该样品孔活性输出 `None` 并标 `NOT_EVALUABLE`（`NO_LINEAR_WINDOW_PASSED_GATES` 或 `INSUFFICIENT_POINTS_IN_SEARCH_DOMAIN`），同时输出 `failure_diagnostics_json` 给出最接近候选窗为何未过门（哪个门挂了、最佳候选 R²/曲率/DW 各是多少）和全轨迹滑动斜率剖面，方便用户判断是延长读数、稀释样品还是改变缓冲条件。全轨迹非线性 ODE 进程曲线建模（Schnell–Mendoza/Lambert W 闭式解、Duggleby 1985 非线性回归、Lu & Fei 2003 对数近似 `y=y0+b·ln(1+t/t0)` 求导初速）作为未来独立预设扩展方向保留文献定位（DOI `10.1042/bj2280055`、`10.1016/s0003-2697(03)00034-4`，方法学比较另见 DOI `10.1016/j.procbio.2025.01.029` 摘要所述初始斜率法与数值进程曲线法对比），本轮不混入初速线性窗主结果。

**卡点 3：静态本底荧光 vs 动态背景斜率、光漂白与蒸发漂移**
- **被普遍误解的数学事实**：土壤提取物/腐殖质初始荧光、底物/缓冲液本身荧光是一个常数偏移 `F_bg0`，模型 `F(t) = F_bg0 + k*t` 的常数项**只改变截距，完全不改变 OLS 时间斜率**。把静态空白 RFU 从每个时间点减去再拟合斜率，结果与原斜率一模一样（只是截距变了）。真正扭曲酶活斜率的是**随时间变化的背景成分**：底物非酶促自发水解（尤在高温/高 pH 下）、土壤胶体沉降/散射随时间变化、蒸发导致溶液体积缩小浓度上升（正漂移）、以及**光漂白导致荧光团随光照次数衰减（负漂移，负背景斜率）**——Bell 2013 明确提示光漂白风险，ICEKAT 的背景扣除实现也是**扣除所选空白轨迹导出的直线（即扣背景斜率）**。
- **本方法对策**：不预减常数 RFU（保留原始基线可读性），直接对样品与抑制剂/对照轨迹分别拟合时间斜率并在浓度速率域相减 `(rC_S − rC_I)`。负背景斜率（光漂白）会被如实扣除——例如样品净斜率 4.0、抑制剂光漂白斜率 −1.0 时，扣背景后净酶促荧光速率为 `4 − (−1) = 5.0`（本预设测试专门验证光漂白负背景还原）。对 `well_map` 中可选的 `abiotic_control`、`substrate_blank`、`reagent_blank` 仅做斜率诊断展示而**不叠加扣除**，避免抑制剂孔已含的非酶水解背景被重复扣除。

**卡点 4：抑制剂背景的物理化学假设——η 不完全抑制与抑制剂猝灭荧光团**
- **问题机理**：用户提出以“同一个样品在加入抑制剂存在下的读数”作背景，这是扣除土壤内源非酶水解/基质漂移的常用设计。但抑制剂对照孔并非纯粹的“零酶活空白”：
  1. **抑制不完全（η < 1）**：化学抑制剂受浓度、底物竞争、pH、土壤有机质吸附影响，残余酶活 `(1−η)*v_true` 仍在抑制剂孔中释放荧光。抑制常数与表观抑制强度的关系本身条件依赖（Cheng & Prusoff 1973 经典关系，DOI `10.1016/0006-2952(73)90196-2`；IC50 依赖底物浓度与机制的讨论亦见 ICEKAT 全文）。设非酶背景浓度速率为 `rC_bg`、真实目标酶浓度速率为 `rC_true`：样品孔 `rC_S = rC_bg + rC_true`，抑制剂孔 `rC_I = rC_bg + (1−η)*rC_true`，于是 `rC_S − rC_I = η*rC_true` —— **朴素斜率差会系统性低估真实酶活，低估比例恰为 `(1−η)`**。若用户已知抑制效率 η（例如通过灭活土平行对照或加标回收标定），应除以 η 还原；若默认 η=1（完全抑制），必须把“完全抑制未独立验证”写为未评估前提。
  2. **抑制剂本身可能猝灭荧光团或改变非酶水解**：某些抑制剂是芳香环/金属螯合剂或表面活性剂，可能与游离 4-MU 发生碰撞/静态猝灭，使抑制剂孔相同产物浓度下的荧光增量变小（局部 `b_cal` 变小），那么斜率差 `k_S − k_I` 就混入了“抑制剂猝灭差”伪信号。另外抑制剂若同时改变底物非酶水解速率，也会影响 `rC_bg` 抵消假设。
  3. **灭活/热灭菌土对照不等同化学抑制剂**：热灭活使蛋白变性（残余酶活 η≈1），但高温高压会改变土壤有机质溶出荧光本底与颗粒状态——用户可用同一 `inhibitor_control` 角色承载，但应在实验元数据注明对照类型（本方法按统一斜率背景模型处理并把猝灭前提显式列出）。
- **本方法对策**：① 严格公式 `rC_net = (rC_S − rC_I)/η`（`η = inhibition_efficiency`，`null` 时取 1 但前提未验证，数值范围 `(0,1]`）；② 双参数区分“数值给定”与“独立验证”：`inhibition_efficiency` + `inhibition_efficiency_verified`（仅两者同时满足才把 η 前提放入 `assumptions.passed`，否则进 `not_evaluable` 触发 `review` `WARN_HUMAN` 与证据包 confidence 自动下调到 `tentative`）；③ 单独参数 `inhibitor_quenching_checked`（默认 `false`）记录是否做过“抑制剂 + 已知浓度游离荧光团”的加标猝灭检查，未做则前提 `not_evaluable`；④ 背景孔与样品孔按同一标曲 `b_cal` 先在浓度速率域转换再相减，**即使抑制剂孔反应体积与样品孔不同也严格成立**（浓度速率是强度量，乘样品孔自身反应体积还原摩尔速率）；⑤ 多背景孔支持 `mean`/`median` 汇总并报告背景孔间斜率 SD 与窗区间 R²（背景区间 R² 过低给出 `BACKGROUND_INTERVAL_NONLINEAR_HEURISTIC` 提示）。
- **默认禁跨样品借背景**：`inhibitor_control` 的 `sample_id` 必须指向对应土壤样品，默认 `allow_unsubtracted_fallback=false` 时任何样品缺同样品抑制剂孔在技能 preflight 与 runner preflight 双重阻断 `INHIBITOR_BACKGROUND_MISSING`；只有用户显式授权回退才输出未扣背景结果，且强制 `background_corrected=false`、WARN 旗标与结论降级。配对层面还支持可选 `pair_id_column` 做 1:1 同批同板位置配对（指定 pair 缺匹配孔时不跨 pair 偷借其他抑制剂孔）。

**卡点 5：土壤基质猝灭、内滤效应（IFE）与“双重校正”陷阱**
- **物理机理**：荧光定量受两个乘性/非线性因素干扰：① **静态/碰撞猝灭与土壤有机质基质效应**——相同浓度的游离 4-MU 在清亮缓冲液里和在深色土壤悬液里发出的荧光不同（所以“基质匹配标曲”灵敏度高）；② **内滤效应（Inner Filter Effect, IFE）**——溶液在激发波长或发射波长有显著吸光度时，入射激发光在液层内被衰减（原级 IFE），或发射荧光在到达检测器前被吸收（次级 IFE），使高浓度端荧光增量低于线性比例（表观标曲向下弯曲）。Lakowicz 教材（DOI `10.1007/978-0-387-46312-4`）给出经典吸光度域衰减校正近似 `F_corr = F_obs · 10^((A_ex + A_em)/2)`（本仓库 `spectra.eem.parafac` 已用同类乘性校正并通过真值测试）。而 Weitner 等 2022（DOI `10.1021/acs.analchem.2c01031`）专门针对微孔板研究“用可变垂直轴聚焦校正微孔板荧光内滤效应”，说明微孔板内液层光程、弯月面与聚焦高度会改变 IFE 表现，不能直接照搬 1 cm 比色皿常数而不加验证。
- **最容易踩的工程/实验坑——双重校正或校正错对象**：
  - 如果用**土壤基质匹配标曲**（标曲液本身含相同土壤悬液，像 Frontiers 2026 方案那样标曲板加土壤悬液），那么猝灭与基质 IFE **已经体现在该标曲的 `b_cal` 斜率里了**。此时若再对样品动力学信号单独乘一次 `10^((A_ex+A_em)/2)` 校正因子，而标曲不乘，就把猝灭“纠正”了两遍，导致活性系统性高估！
  - 反过来，如果用**纯缓冲液外部标曲**（`external_buffer`），标曲斜率是“无猝灭溶液”的真实灵敏度，而样品处在有猝灭基质里，必须靠基质校正或独立 IFE 校正弥合灵敏度差——只靠“斜率相减扣背景”只能消除**非酶促荧光增量速率**，**消除不了样品孔基质把 `b_cal` 变小造成的比例灵敏度偏差**！
- **本方法对策**：用互斥参数 `calibration_matrix_mode` 明确两条合法路径：
  1. `matrix_matched`（默认）：标曲按样品/基质分组（`cal_sample_id_column` 指定 `sample_id` 列做样品专属基质匹配标曲，或用 `curve_group` 命名分组），样品斜率直接除以对应基质标曲 `b_cal`；**不再对动力学孔乘 `m_ife`**。若配置了分组但某样品缺专属组，默认回退公共 `"global"` 组并标 `calibration_scope=fallback_global_not_sample_matched` 且写入 `assumptions.not_evaluable`（提示基质匹配未闭环）；用户可设 `require_sample_matched_cal=true` 强制无专属标曲即拒绝运行（`SAMPLE_MATCHED_CAL_MISSING`）。
  2. `external_buffer`：标曲为外部标曲，要求提供 `ife_absorbance_table`（`well, a_ex, a_em`）对样品与抑制剂动力学轨迹统一做 `F_corr = F_obs*10^((a_ex+a_em)/2)`（标曲若有 `a_ex/a_em` 列也按各自吸光度乘同一公式）；对未提供 IFE 吸光度的定量孔在 `assumptions.not_evaluable` 中如实记录“外部标曲未完整 IFE 校正”。本预设测试用人工正演衰减因子验证：衰减后的样品轨迹经 IFE 校正除以未衰减标曲 `b_cal` 后精确还原真实活性，而在 `matrix_matched` 下衰减标曲配衰减样品不额外乘 IFE 也得到同一真实活性（证明无双重校正）。

**卡点 6：标曲高浓度弯曲截断、两点假 R²=1 与 `1/x`/`1/x²` 加权的零浓度除零**
- **实际卡点**：MUB 标曲在低端受仪器背景噪声影响、高端受自猝灭/IFE 影响向下弯，研究者常在 Excel 里“删掉最上面两三个点让 R² 过 0.99”——手工删点容易跳着删（破坏单调性检查）或删掉某浓度的一半重复孔，造成选择偏差。分析化学加权线性回归常用 `1/x` 或 `1/x²` 补偿异方差（低浓度误差方差小、高浓度绝对误差大），但标曲几乎必有 `C=0` 空白点，`1/0` 直接溢出。另外若某操作者只拿 2 个浓度点做标曲，`R²` 数学上恒等于 `1`（两点决定一条直线），这种“完美标曲”毫无线性验证意义。
- **本方法对策**：① 只允许**从最低浓度开始连续向高浓度扩展的水平前缀**（`cal_auto_prefix=true`），按浓度水平聚合全部重复孔后整水平进出，从高到低枚举取满足 `b_cal>0` 与 `R² >= cal_min_r2`（默认 0.99，`literature` 参考来源 DOI `10.3389/fclim.2026.1973949`）的**最长**前缀；不支持跳点删中间浓度；`cal_auto_prefix=false` 时全点不过门即标 `NOT_EVALUABLE` 且样品不换算。② 强制候选至少 **`n_conc_levels >= 3` 个不同浓度水平**且总行数 `>= min_cal_points`（默认 4），杜绝两点伪 `R²=1`。③ WLS 权重显式定义 `C_floor = 0.5*min(正浓度)`，`w = 1/max(C, C_floor)` 或 `1/(max(C,C_floor))²`，一旦零点触发 floor 替代，在 `calibration_report_json` 写 `zero_concentration_weight_floor_applied=true` 与 `weight_c_floor` 公开替代值，绝不暗中把 `1/0` 变成无穷权重。④ 标曲失败时宁可全部依赖样品活性标 `NOT_EVALUABLE`，绝不退而求其次拿弯曲标曲硬算浓度。

**卡点 7：量纲与干土归一化链条长、单位换算与含水率基准高发错误**
- **高发事故点**：
  1. **斜率换算方向颠倒**：`F = a_cal + b_cal*C` 中 `b_cal` 单位是 `RFU/(nmol/mL)`，所以 `RFU/min` 的时间斜率要**除以** `b_cal` 才得到 `(nmol/mL)/min`；不少表格公式误写成乘 `b_cal`（差 `b_cal²` 倍！）。
  2. **体积单位 μL↔mL 与浓度单位混用**：`nmol/mL × mL = nmol`；若反应体积给 `200 μL` 忘除 1000，摩尔速率直接放大 **1000 倍**。浓度单位方面 `1 nmol/mL = 1 μmol/L = 1 μM = 1 pmol/μL`，而 `1 nmol/L = 0.001 nmol/mL`，`1 μmol/mL = 1000 nmol/mL`——标曲单位声明错一个前缀就差 1000 倍。
  3. **干土/湿土与含水率基准**：土壤学烘干含水率通常是**干重基** `w_dry = m_water / m_dry`（湿土重 `m_wet = m_dry + m_water = m_dry*(1+w_dry)`，故 `m_dry = m_wet/(1+w_dry)`），但很多人直接乘 `(1 − w)`（那是**湿重基** `w_wet = m_water/m_wet` 的公式！）。例如湿土 `1.2 g`、烘干后干土 `1.0 g`：干重基含水率是 `0.2`（20%），湿重基含水率是 `1/6`（16.67%），两种基准公式混用会把干土质量算错。105 °C 24 h 烘干重量法（Frontiers 方案同此）是干重基的标准物理来源。
  4. **从母液提取体积到单孔分取体积的干土当量**：土壤悬液法（如 1 g 干土对应 40 mL 提取/悬液体积，孔内只加 `200 μL` 即 `0.2 mL`）中，每孔实际代表的干土当量是 `m_dry_eq = M_dry_total * (V_aliquot_ml / V_extract_ml)` = `1.0 g × (0.2/40) = 0.005 g`（5 mg 干土/孔），**不能直接把整个提取瓶的干土质量当每孔土重**（那会低估 200 倍！）。未澄清悬液分取还隐含固含均一假设，离心取上清的提取液则代表溶解态酶，二者应在方法中说明。
  5. **预稀释倍数 D 方向与最终单位互转**：孔内溶液若是原悬液稀释 D 倍后加样，孔内测得的浓度速率是原液的 `1/D`，应**乘回 `D`**。活性单位上 **`1 nmol/g = 1 μmol/kg`**（因为 `1 g` 到 `1 kg` 乘 1000，而 `1 nmol` 到 `1 μmol` 除 1000，恰好抵消！），所以 `1 nmol/(g·min)` 恰好等于 `1 μmol/(kg·min)`，乘 `60 min/h` 得 `60 μmol/(kg·h)`（或 `60 nmol/(g·h)`）。
- **本方法对策**：所有参数名带明确单位后缀（`_ul`, `_ml`, `_g`, `_min`），内部统一基准单位 `activity_nmol_per_g_per_min` 与 `rC_net`（`(nmol/mL)/min`），固定同时输出 `activity_nmol_per_g_per_min` 与 `activity_umol_per_kg_per_h` 列；显式参数 `moisture_basis`（`dry_weight`/`wet_weight`）区分两个含水率公式；`well_map` 行级 `reaction_volume_ul`、`soil_dry_mass_g` 可覆盖标量默认以适配不同孔加液量；并设**量纲逆换算自检 postcheck**（把最终输出的活性值按逆公式推回浓度净速率与原 `rC_net` 比，最大相对误差 `<1e-9` 才 PASS），从机器层面锁死单位乘除错误。

**卡点 8：读板机厂商导出格式千差万别、缺失值与重复时间戳脏数据**
- **实际卡点**：BioTek Gen5、Molecular Devices SoftMax、Thermo SkanIt、Tecan Spark 等导出的动力学表可能是长表（每行一次读数）、宽表（每列一孔、首列时间）或矩阵排布（每行一孔 A01..H12、各列列名是时间点或 `T_0` 等标签），还可能是多 sheet Excel（说明 sheet + 读数 sheet）、Parquet 或 JSON。直接假定列顺序会把 A01 的信号配到 B01 的角色上。荧光强度中常有超量程饱和值、`NA`、仪器错误码或孔内气泡导致的单点极端离群，若把缺失当 `0` 填会把轨迹拉成深坑；导出软件按四舍五入时间合并或多次导出拼表还可能产生重复时间戳。
- **本方法对策**：显式 `input_layout`（`long` / `wide_time_rows` / `wide_time_cols`）+ 显式列名映射参数（不盲猜列序）+ `input_sheet` 指定 Excel sheet + `wide_time_cols` 显式 `time_header_prefix` 解析数值时间列（非时间文本列记入 `ignored_non_time_columns` 而不当孔当时间）；非有限时间/荧光点**剔除并精确计数**（`exclusions` 报告剔除数），重复时间戳默认 `error` 阻断（`DUPLICATE_TIME_POINT`），用户显式选 `duplicate_time_policy="mean"` 才聚合且记录聚合点数；未在 `well_map` 声明角色的动力学孔默认阻断 `WELL_ROLE_UNDECLARED`（防把背景孔当样品分析），显式 `ignore_with_log` 才忽略并逐孔记入排除日志。

**卡点 9：孔内斜率标准误、技术重复与生物学重复的混淆（反伪重复）**
- **统计陷阱**：一块 96 孔板上同一样品做 3 个复孔，并不自动意味着 3 个独立生物学重复（它们可能来自同一瓶土壤悬液/同一份土样分装）。把 3 个技术孔当 n=3 生物学样本做处理组间 t 检验会人为放大自由度、产生假阳性。另一方面，单个孔内线性拟合的 `slope_se` 是“该回归线在固定时间点上的拟合精度”，**不是**样品间或处理间的变异——用 `slope_se` 去代表组内 SD 同样属于偷换变异来源。此外 `n_bootstrap` 重抽样得到的窗内 pairs CI 主要反映窗内拟合与背景抽样波动，不包含标曲参数协方差与生物个体变异。
- **本方法对策**：先单孔拟合再按 `sample_id` 汇总：每个样品孔一行完整结果与 `slope_se_rfu_per_min`，样品汇总行给技术重复间样本标准差 `sd_between_technical_wells`（`n_quantified_wells>=2` 才给，否则 `None` 并标 `between_well_sd_status=NOT_EVALUABLE_SINGLE_OR_NO_WELL`）、`n_quantified_wells` 与 `n_sample_wells_total` 分开展示；`diagnostics.n_experimental_units` 取独立 `sample_id` 数（并在 `method_facts.counting_convention_zh` 明确写出实验单元口径）；**不自动做跨组显著性检验**，`diagnostics.effects` 仅列描述性活性估计与单位，`claim_summary_zh` 与 `candidate_claims` 只用描述性措辞，`forbidden_claims` 禁止技术重复冒充生物学重复。

**卡点 10：测定条件元数据缺失与结论越界（潜在酶活 ≠ 原位速率）**
- **科学边界**：Bell 2013 强调该方法测量的是 **potential soil extracellular enzyme activities（潜在胞外酶活性）**——在非限制底物、人工缓冲 pH 与设定温度下反映酶库的最大/近最大催化潜力，受底物浓度、缓冲液种类（乙酸盐对磷酸酶等可能有特异效应）、土壤悬液稀释与基质猝灭影响；它不能直接表述为土壤原位实际呼吸/碳氮矿化速率，更不能从一次测定直接宣称某处理“显著导致”田间生态过程改变。STRENDA 酶学数据报告规范（由 ICEKAT 全文引用强调）要求完整记录温度、pH、底物浓度、缓冲体系、波长等测定条件——缺少这些元数据时结果很难被他人复现或跨实验室比较。
- **本方法对策**：显式参数 `enzyme_label`、`fluorophore_label`、`excitation_nm`（默认 365）、`emission_nm`（默认 450）、`temperature_c`、`buffer_ph`、`substrate_conc_um` 写入 `method_report.assay_conditions_strenda_style`；未提供的 `temperature_c`/`buffer_ph`/`substrate_conc_um` 如实为 `null` 并注明“用户未提供（未编造默认值）”。`limitations_zh` 固定声明“潜在酶活非原位实际速率”“技术重复不构成独立生物学重复”“η 与猝灭未验证限制”，`forbidden_claims` 写入全部科学边界；审查端由技能 `review.py` 纯 JSON 规则（不解析文本）根据 `assumptions`/`postchecks`/`sensitivity_consistency` 自动给出 `PASS` 或 `WARN_HUMAN` 并调整证据包置信度。

**（5）已落地的方法流水线与真值测试证据（非纸面空谈）**

本专题不是仅写 planned 契约，而是已按 SPEC 13.2 全部 8 条准入门禁实现为真实插件 `PlateFluorEnzymeKineticsPlugin`（`preset-runner/src/tanli_preset_runner/plugins/plate_fluor_plugins.py`）并注册进 `get_plugin_registry()`（runner 键数 20→21）：
- 运行环境：完全使用仓库外已锁定的 uv Python 3.12 环境（numpy/pandas/scipy/matplotlib），**未新增任何第三方依赖、未改 `uv.lock`、未调用 R 或 QIIME、无网络访问**；测试由 `conftest.py` 的离线 socket 出站守卫与不可达代理保护。
- 技能端预检：在 `skills/tanli-preset-analyst/src/preflight.py` 增加领域门禁分支（纯标准库、通过 Python 3.8 AST 与禁 `BitOr`/海象运算符检查），覆盖参数边界、手动窗必填边界、授权未扣背景模式、同样品抑制剂背景缺失阻断、长表未声明孔阻断，并对 `.xlsx` 等非分隔文本输入优雅跳过 stdlib 行预览（交由 runner 全量解析校验）。
- 测试证据（`preset-runner/tests/test_plate_fluor.py` 12 个测试函数 + 技能新增 1 个测试函数，本地定向运行已 100% 通过、0 skipped）：
  - `test_spectra__plate_fluor__enzyme_kinetics_positive`：2 个样品（不同基质匹配标曲斜率 `b_cal=2` 与 `b_cal=1`）、3 个样品孔、S1 两个抑制剂孔取均值、每孔不同反应体积/干土质量、预稀释 D=2、非有限 NaN 与末端突跳剔除、辅助底物空白不叠扣——精确断言 `A01/A02/A03` 活性分别为 `3000 / 4200 / 6000 μmol/(kg·h)`，S1 技术重复均值 `3600` 与样本 SD `600√2`，全部 postchecks `PASS`、`assumptions` 无 failed/not_evaluable、量纲往返 `<1e-9`、8 个输出文件与 `quality-metric-v1`/`run-result-v1` 全过 Schema。
  - 抑制不完全自洽模型（`k_bg=1, k_true=8, η=0.5`）精确还原 `k_true`（对比朴素差值低估 50%），抑制剂时间轴整体平移 `+0.37 min` 结果不变。
  - 三种布局（long/wide_time_rows/wide_time_cols）跨 CSV/TSV/XLSX 多 sheet、秒/分钟单位、干/湿重基含水率等价、提取液干土当量两种质量来源、四种标曲浓度单位等价全部数值闭合。
  - 外部标曲 + IFE 校正与基质匹配标曲不重复校正两条路径都还原同一真实活性；弯曲+滞后合成轨迹上自动窗净斜率误差显著小于全段朴素 OLS 拟合。
  - 拒绝与性质测试覆盖：缺背景默认阻断与授权降级、跨样品借背景拒绝、未声明孔阻断/忽略日志、负斜率标曲与高端弯曲标曲整水平前缀截断/整曲线拒收、`require_sample_matched_cal` 阻断、纯弯曲无平台默认 `NOT_EVALUABLE` 与显式回退 WARN、手动窗参数缺失/点数不足阻断、重复时间默认拒绝与 mean 聚合、负净速率保留 `-450` 不截 0、光漂白负背景斜率扣除、字面横轴非速率指标隔离；以及时间/零点平移、信号增益缩放、`signal` vs `concentration` 空间、行置换与 bootstrap 可复现、稀释互逆等不变量。
  - 真实技能 CLI 子进程 E2E（在 runner 离线 pytest 内运行，因此每次全量 `verify_goal.py` 都会重跑验证）：对新预设完整执行 `preflight → plan → 未审批 run 拒绝（HUMAN_APPROVAL_REQUIRED_OR_INVALID）→ approve G1 → run → review → export-evidence`，断言产物 `review-report-v1`、`evidence-bundle-v1`、`provenance-bundle-v1` 全部通过 Schema：前提闭环组 `review.outcome == PASS`，默认未验证 η/未做猝灭检查组 `review.outcome == WARN_HUMAN` 且证据包结论置信度自动降为 `tentative`。

**（6）本专题已 Crossref 核验文献与核验深度透明清单**

以下 15 篇 DOI 均已在本轮通过 Crossref REST `/works/<doi>` 实时返回核对精确标题、期刊与年份（随后统一按仓库惯例列于第 8.3 节 DOI 总表；`10.1007/978-0-387-46312-4` 为原报告已收录教材）。每条明确标注**实际读取深度**（区分“全文已读”“摘要已读”“仅书目元数据核验”），绝不把标题级核验包装成全文精读：

1. **High-throughput Fluorometric Measurement of Potential Soil Extracellular Enzyme Activities** — *Journal of Visualized Experiments*（2013），DOI `10.3791/50961`，链接 https://doi.org/10.3791/50961。证据层级 `[L2]`，核验深度说明：开放获取摘要与书目信息核验（PMC3991303 / OpenAlex 摘要）；土壤缓冲液浓度、非限制底物、潜在酶活、光漂白与杂质干扰事实取自其公开摘要。
2. **Management-sensitive enzymatic indicators of carbon and nutrient cycling in vegetable soils: implications for climate-resilient production systems** — *Frontiers in Climate*（2026），DOI `10.3389/fclim.2026.1973949`，链接 https://doi.org/10.3389/fclim.2026.1973949。证据层级 `[L2]`，核验深度说明：期刊官网方法段 2.2.1 全文已读取核对：MUB 底物清单、1.2 g 土+40 mL 50 mM 乙酸钠、标曲板/底物板分离的基质匹配标曲、12 个 MUB 浓度（0–100 μM）、35 °C 90 min、离心与 250 μL 上清黑色板、Ex 365/Em 450、R²<0.99 拒收、μmol MUB/(kg 干土·h)、105 °C 24 h 含水率。
3. **ICEKAT: an interactive online tool for calculating initial rates from continuous enzyme kinetic traces** — *BMC Bioinformatics*（2020），DOI `10.1186/s12859-020-3513-y`，链接 https://doi.org/10.1186/s12859-020-3513-y。证据层级 `[L2]`，核验深度说明：PMC7222511 CC-BY 开放全文已读取核对：自动最大化斜率法、手动时间窗调整、残差图检查、扣空白直线（背景斜率）、混匀到首读延迟参数、选后段低估初速/高估 K_M/假 S 形警示、对数近似与 Lambert W 备选、STRENDA 与 Cheng–Prusoff 引文及反 p-hacking 警告。
4. **The effects of long term nitrogen deposition on extracellular enzyme activity in an Acer saccharum forest soil** — *Soil Biology and Biochemistry*（2002），DOI `10.1016/s0038-0717(02)00074-3`，链接 https://doi.org/10.1016/s0038-0717(02)00074-3。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验（长期氮沉降下森林土壤胞外酶活性经典研究）；作为土壤荧光微孔板胞外酶测定应用背景文献。
5. **Optimization of hydrolytic and oxidative enzyme methods for ecosystem studies** — *Soil Biology and Biochemistry*（2011），DOI `10.1016/j.soilbio.2011.03.017`，链接 https://doi.org/10.1016/j.soilbio.2011.03.017。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验（水解与氧化土壤酶生态方法优化综述/方法研究），并结合下列正式勘误与评论条目客观说明该领域存在方法学优化与讨论。
6. **Corrigendum to “Optimization of hydrolytic and oxidative enzyme methods for ecosystem studies” [Soil Biol. Biochem. 43 (2011) 1387–1397]** — *Soil Biology and Biochemistry*（2012），DOI `10.1016/j.soilbio.2011.11.002`，链接 https://doi.org/10.1016/j.soilbio.2011.11.002。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验（上述 German 等 2011 方法优化文献的官方 Corrigendum，Crossref 年期为 2012 卷期）；用于诚实呈现方法学文献存在正式勘误，提示引用 SOP 细节须核对勘误。
7. **Comment on the review by German et al. (2011) “Optimization of hydrolytic and oxidative enzyme methods for ecosystem studies” [Soil Biology &amp; Biochemistry 43: 1387–1397]** — *Soil Biology and Biochemistry*（2012），DOI `10.1016/j.soilbio.2011.12.020`，链接 https://doi.org/10.1016/j.soilbio.2011.12.020。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验（针对 German 等 2011 的公开 Comment，Crossref 年期为 2012 卷期）；不臆造评论中的具体数字，仅陈述土壤酶方法选择存在公开学术讨论。
8. **Bench scale and microplate format assay of soil enzyme activities using spectroscopic and fluorometric approaches** — *Applied Soil Ecology*（2013），DOI `10.1016/j.apsoil.2012.11.002`，链接 https://doi.org/10.1016/j.apsoil.2012.11.002。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验（标题明确比较台式与微孔板规格下吸光/荧光土壤酶活测定）；支撑“微孔板格式结果不可无条件等同于台式比色/荧光基准”的边界。
9. **Development of a sensitive and rapid method for the measurement of total microbial activity using fluorescein diacetate (FDA) in a range of soils** — *Soil Biology and Biochemistry*（2001），DOI `10.1016/s0038-0717(00)00244-3`，链接 https://doi.org/10.1016/s0038-0717(00)00244-3。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验（FDA 水解测土壤总微生物/非特异性水解活性经典方法）；用于说明不同底物体系（FDA→荧光素）与单酶 MUB 体系的荧光标记物和动力学差异。
10. **A continuous microplate assay for sirtuins and nicotinamide-producing enzymes** — *Analytical Biochemistry*（2009），DOI `10.1016/j.ab.2009.07.019`，链接 https://doi.org/10.1016/j.ab.2009.07.019。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验（标题确认连续微孔板酶测定体系）；用于说明连续微孔板动力学测量在酶学中的方法学背景，未引用未读取的具体数值阈值。
11. **A logarithmic approximation to initial rates of enzyme reactions** — *Analytical Biochemistry*（2003），DOI `10.1016/s0003-2697(03)00034-4`，链接 https://doi.org/10.1016/s0003-2697(03)00034-4。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验，且其方法（对数近似求初速度）经 ICEKAT 开放全文转述核对（`y = y0 + b*ln(1 + t/t0)`，初速取拟合导数）；作为未来非线性扩展定位。
12. **Estimation of the initial velocity of enzyme-catalysed reactions by non-linear regression analysis of progress curves** — *Biochemical Journal*（1985），DOI `10.1042/bj2280055`，链接 https://doi.org/10.1042/bj2280055。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验（标题确认进程曲线非线性回归估计初速度）；作为进程曲线方法对照文献定位，未引用未读取的具体常数。
13. **Analytical and numerical approaches to the analysis of progress curves: A methodological comparison** — *Process Biochemistry*（2025），DOI `10.1016/j.procbio.2025.01.029`，链接 https://doi.org/10.1016/j.procbio.2025.01.029。证据层级 `[L2]`，核验深度说明：Crossref 书目与 OpenAlex 公开摘要核验：比较初始斜率分析与数值/解析进程曲线 ODE 建模，支撑把全轨迹非线性建模列为后续扩展而非本轮默认。
14. **Relationship between the inhibition constant (KI) and the concentration of inhibitor which causes 50 per cent inhibition (I50) of an enzymatic reaction** — *Biochemical Pharmacology*（1973），DOI `10.1016/0006-2952(73)90196-2`，链接 https://doi.org/10.1016/0006-2952(73)90196-2。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验，且经 ICEKAT 参考文献与正文引用核对：经验 IC50/I50 与 Ki 的换算依赖底物浓度与抑制机制，支撑“抑制剂背景/抑制效率不可无条件假定”的边界。
15. **Inner Filter Effect Correction for Fluorescence Measurements in Microplates Using Variable Vertical Axis Focus** — *Analytical Chemistry*（2022），DOI `10.1021/acs.analchem.2c01031`，链接 https://doi.org/10.1021/acs.analchem.2c01031。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验（标题确认微孔板荧光内滤校正与可变垂直轴聚焦相关）；支撑微孔板几何/液层高度影响 IFE 的判断，具体吸光度乘性近似式来自 Lakowicz 教材与本仓库 PARAFAC 已验证公式。
16. **Principles of Fluorescence Spectroscopy** — *Springer（教材）*（2006），DOI `10.1007/978-0-387-46312-4`，链接 https://doi.org/10.1007/978-0-387-46312-4。证据层级 `[L2]`，核验深度说明：Crossref 精确书目核验且已在本仓库 EEM PARAFAC 内滤校正源码中使用同一公式；用于吸光度域衰减校正近似 `F_corr = F_obs·10^((A_ex+A_em)/2)`。

**3.4.5 光谱领域全部 4 个原子预设状态汇总（`category = spectra`）预设状态清单**

| 预设 ID | 中文名称 | 状态 | 执行引擎 | entry_stage |
|---|---|---|---|---|
| `spectra.chemometrics_calibrate` | 光谱化学计量学 PLS 回归/分类嵌套交叉验证校准与波长区间选择 | `planned` | `python-uv` | `planned_preflight` |
| `spectra.eem.parafac` | EEM 内滤/散射 mask 加权非负 PARAFAC（多起点、Hungarian 拆半对齐与投影） | `implemented` | `python-uv` | `eem_tensor` |
| `spectra.plate_fluor.enzyme_kinetics` | 酶标仪荧光动力学土壤酶活初速度线性窗拟合与基质标曲换算 | `implemented` | `python-uv` | `plate_fluor_kinetics_table` |
| `spectra.uvvis.qc_index` | UV-Vis 空白扣除、%T↔A、光程/稀释归一与 decadic SUVA254/斜率/比值 | `implemented` | `python-uv` | `uvvis_spectra_table` |

### 3.5 领域五：常用统计分析（结构方程模型、GLM/GAM、机器学习模型等）

统计分析领域最大的卡点不是“不会调用 `glm`/`sklearn` 函数”，而是**把模型调用动作误当成统计推断质量保证**：样本量口径（观测行数 vs 独立实验单元）、参考水平默认排序、分布假设与残差诊断、数据泄漏、多重检验、因果措辞越界。本系统将统计模型拆成两层：**`core.*` 通用接入与验证设计底座**（3 个 `implemented`）+ **`stat.*` 具体模型预设**（5 个 `implemented` + 2 个 `planned`）。

#### 3.5.1 通用建模设计底座：`core.ingest_profile`、`core.crossmodal_align`、`core.cv_design`

- **`core.ingest_profile`（数据摄入画像与质量基线，`implemented`）**：与 trail-blazer `data_profile.py` 的简易画像不同，本预设定位为**治理与统计前置的结构化摄入审计**：识别列角色与物理量纲（配合 `units.py` 单位注册表与 `censoring.py` 删失解析）、区分缺失与删失、检查非有限值/重复键/整型计数合法性、生成哈希清单和 `quality-metric` 质量分级（`quality_grade_code` 0/1/2 编码附带 label 文本与 `threshold_source` 标注），并拒绝读取 `.env`（`FORBIDDEN_SECRET_INPUT`）。所有质量阈值标明来源（`heuristic`、`lab_sop` 或 `not_applicable`），绝不把描述性计数伪装成统计假设检验通过。行置换性质测试保证行重排不改变列级画像结论。
- **`core.crossmodal_align`（跨模态实验单元显式对齐，`implemented`）**：多组学/环境-代谢联合分析最常犯的数据事故是**按 CSV 行顺序直接把两张表拼在一起**——两个仪器导出的样品顺序只要差一行，后面所有相关和因果模型都在分析错误配对！本实现铁律：**禁止盲猜行序连接**——未提供 `id_map` 输入且无显式 `join_keys` 时 preflight 阻断 `CROSSMODAL_KEY_MAPPING_REQUIRED`，`n_to_m_policy='row_order'` 未获显式确认参数时阻断 `ROW_ORDER_JOIN_FORBIDDEN`。
  关键机制（源码 `core_plugins.py` 核对）：通过 `id_map`（自动识别 `alias_id` 与 `canonical_id` 列或前两列）把左右两侧别名统一映射到实验单元主键 `_canonical_id`；同一 alias 映射到两个不同 canonical ID 抛 `ID_MAP_CONFLICT`；`fraction_spec`（如土壤/水体相态或粒级分数）若在左右两表同一 ID 下标签冲突且 `fraction_spec_policy='strict_error'`（默认）抛 `FRACTION_SPEC_CONFLICT` 拒绝合并（只有显式选 `explicit_fraction_column` 复合键策略才按 `(canonical_id, fraction)` 联合连接）；连接前检查键重数，若出现 1:n 或 n:m 膨胀而 `n_to_m_policy='error'`（默认）抛 `CROSSMODAL_N_TO_M_UNDECLARED_AGGREGATION`（附前 10 个膨胀键示例）——防笛卡尔积把样本量偷偷翻倍；显式给 `aggregate_mean/sum/median` 时才按声明策略聚合到键级再做 `merge(validate='1:1')` 一对一连接。未匹配左侧 ID 与右侧 ID **分别计数并列出清单**（`left_only_ids`/`right_only_ids` 及示例）而不静默丢弃，后验检查 `cartesian_fanout_ratio_after_join` 验证每个 canonical_id 行数比为 1.0；跨模态采样时间差若给 `time_col`/`time_tolerance_hours` 可核查超容差对数，未给时间容差标 `NOT_EVALUABLE`（因此审查常为 `WARN_HUMAN` 提醒确认时间配准假设，诚实不冒充完美对齐）。产物含 CSV 与 Parquet 双格式 `aligned_table` 与对齐报告 JSON。
- **`core.cv_design`（防泄漏交叉验证划分设计器，`implemented`）**：模型过拟合往往发生在**折划分阶段**而不是拟合阶段。本预设输出结构化的折划分文件 `folds_json`（供 `stat.ml` 直接消费）与折摘要表 `fold_summary_csv`：策略支持 `group`（按 `group_column` 整组分配，保证同一受试者/同一地块的技术重复不跨训练测试折）与空间分组/空间缓冲概念（`spatial`/`spatial_block`/`spatial_group` 要求 `group_column` 且若给 `buffer_m` 必须 `> 0`，否则 `INVALID_SPATIAL_BUFFER`）；`group` 或 `spatial_group` 策略未给 `group_column` 直接阻断 `CV_GROUP_COLUMN_REQUIRED`；随机种子固定且通过**种子确定性性质测试**（同参数同种子两次产出逐字节/同折分配，不同种子或不同 group 结构产生相应差异）。`folds.json` 自带自哈希指纹供下游核验未被篡改。

#### 3.5.2 广义线性模型 GLM（`stat.glm`，`implemented`）

- **物理统计基础**：GLM 由三要素组成——随机分量（响应分布族 family：正态 `gaussian`、二项 `binomial`、泊松 `poisson`、`Gamma`、`negativebinomial` 等）、系统分量（线性预测子 `η = Xβ`）与连接函数（link：恒等 `identity`、对数 `log`、logit `logit`、probit `probit`、互补重对数 `cloglog`、倒数 `inverse` 等）。`η` 的允许范围必须与连接函数匹配（例如 Poisson 配 `identity` link 允许预测出负均值 λ<0，在物理上无意义且 IRLS 易发散）。本实现 `_statsmodels_family_and_r_link`（`stat_plugins.py` L38–64）对照认证 family 表与链接映射表校验（不支持组合抛 `UNSUPPORTED_PARAMETER`），并通过 ModelSpec 安全别名编译设计矩阵（`terms` 支持主效应、交互项等）。
- **参考水平编码与解释尺度陷阱**：分类自变量参考水平若交给软件“按字母顺序默认选第一个”，两个只差一行字符串排列的数据集就会换参考水平导致 β 符号翻转。本实现用显式参考水平编码（`reference_levels` 与显式分类编码），系数解释标签严格按链接尺度区分（源码 L217–219）：`binomial+logit` 标 `odds_ratio (OR)`、`poisson+log` 标 `rate_ratio (IRR)`、`log` 链接标 `mean_ratio`、其他非 log/logit 链接明确标注 **`link_scale_effect (非 log/logit 链接，exp(β) 非比值尺度，勿误用)`**——在恒等链接下 β 是加减量而非倍数，很多论文把 `exp(β)` 在无脑套在所有 GLM 上输出“效应比”正是这类错。
- **样本量口径与排除项诚实（`n_observations == model.nobs`）**：含缺失值的数据框有 500 行，但模型拟合剔除缺失行后 `nobs = 485`——如果报告写 `n = 500` 就属于虚报样本量！本实现 `n_observations` 直接取模型实际拟合观测数 `model.nobs`（测试验证 500 行含 15 缺失 → `n_observations == 485` 且排除的 15 行信息进入 `exclusions` 记录）。行置换性质测试确保打乱行顺序后系数与标准误在数值容差内不变（`test_stat__glm_property_row_permutation_and_firth_separation`）。
- **完全/准完全分离（Separation）与 Firth 惩罚 Logistic**：二项 Logistic 中若某预测变量把两类结局完全分开（如暴露组全发病、非暴露组全不发病），极大似然估计 MLE 的 β 会趋向无穷大（拟合发散或收敛到天文数字如 `|β|_MLE = 110.56`），常规 Wald 标准误爆炸、Wald p 值反而接近 1（“Hauck–Donner 效应”——越显著越算不出 p）。本实现：① 启发式分离标志 `separation_flag_heuristic` 显式置真并给出提示；② 默认提供 **Firth 惩罚似然 Logistic 敏感性对照**（在似然对数上加 Jeffreys 先验信息矩阵对数行列式的一半 `0.5*log|X'WX|`，纯 numpy Newton-Raphson + 步长折半（backtracking）保证目标函数每步上升）：实测完全分离数据下 Firth **`converged=True`**，且 **` |β|_Firth = 10.24 < |β|_MLE = 110.56 `**，把发散系数拉回有限合理区间；③ 在分离数据下 statsmodels MLE 本身触发 `PerfectSeparationWarning`（全量 pytest 输出中唯一的 warning 正是这个分离测试故意制造的！），而 R MLE 交叉核对在分离数据上 `r_crosscheck.passed=False` **如实报告为 False 而不伪报通过**；非分离数据 Python statsmodels 显式设计矩阵与 R `glm_ref_checks.R`（`design_csv` 模式读同一设计矩阵核对）系数最大绝对差 **`<1e-6`** 通过。
- **残差诊断 DHARMa 与多重检验**：普通 Pearson 残差对二项/泊松 GLM 呈离散锯齿状且高度依赖均值，肉眼 qq 图经常误导；本实现用 R **DHARMa `0.5.1`** 包做模拟分位数残差检验（随机化分位数模拟下均匀性 KS、过离散与离群检验输出**真实计算 p 值**，`dharma_crosscheck` 控制开关，`simulation_residual_b` 控制模拟次数），并输出排除截距项后的效应系数 BH 多重校正 `multiple_testing_family`（方法名与检验族大小 m 明示）。Firth 系数尺度与 MLE 并列展示供判断敏感性。

#### 3.5.3 广义加性模型 GAM（`stat.gam`，`implemented`）

- **模型机制与平滑参数选择**：GAM 形式为 `g(E[y]) = β0 + Σ f_j(x_j) + 线性项`，其中 `f_j` 为惩罚平滑函数（mgcv 用样条基函数展开加二阶差分粗糙度惩罚，惩罚参数 λ 由 `REML`（限制最大似然，默认）或 GCV/UBRE 等准则估计）。`method='REML'` 相比普通 GCV 在零假设（真实效应为线性/零平滑）下更少过拟合假非线性（mgcv 方法论共识，本实现默认 REML）。
- **基维度 `k` 与平滑充分性**：每个 `smooth` term 的 `k`（基函数维度，上限自由度 `k-1`）限制了函数能有多弯——`k` 太小会把真实复杂曲线强行压成近似直线（欠拟合假线性）；mgcv 用 `edf`（有效自由度）与 `k-1` 之比诊断基维度是否用满（若 `edf/(k-1)` 接近 1 提示 `k` 不够大）。本实现参数 `edfratio_threshold`（默认 `0.8`，范围 `(0, 2]`）与 `k_doubling_rounds`（默认 2 轮，上限 2）在 `gam_mgcv.R`（QIIME 自带 Rscript 的 **mgcv `1.9.4`**，已实测 `library(mgcv)` 退出码 0）中执行有界的 `k` 倍增检查并如实记录实际 `k` 与最终 `edf`。
- **共曲率（concurvity）vs 共线性（conlinearity）**：线性回归里有 VIF 衡量共线性；GAM 中即便两个变量线性相关系数很低，其**非线性曲面**仍可能彼此嵌套（如 `x2 = sin(x1)` 或空间两个平滑场高度重合）导致平滑项不可区分、置信区间膨胀——这叫共曲率（concurvity）。mgcv `1.9.4` 的 `concurvity(model, full=TRUE)` 实测返回 **3×N 矩阵**（行名为 `worst`（最坏情况共曲率上界）、`observed`（观测数据下共曲率）、`estimate`（可估计部分估计），列名为各平滑项），其行/维度布局与部分旧版 mgcv 直觉不同（曾按简单向量/不同维度解析会错位）。本实现 R 脚本与 Python 解析均已按真实 3×N 矩阵适配，高共曲率测试 `test_stat__gam_reject_simultaneous_and_high_concurvity_warn` 实测触发 `WARN` 而非 `PASS`。
- **点态区间 vs 同时区间的诚实边界**：平滑曲线默认置信带是**逐点（pointwise）置信区间**（每个波长/温度点上覆盖真值的概率为 95%，整条曲线同时落在带内的概率低于 95%！）；要画整条曲线的联合置信带需同时区间（simultaneous confidence band，需额外模拟推导）。本实现 `interval='simultaneous'` 在 `preflight` 直接以 `UNSUPPORTED_PARAMETER` 阻断（退出码 2）并在报告中显式标注区间为 `pointwise`，**绝不拿逐点置信带冒充“同时置信区间”**。
- **基准比较与空间自相关残差**：插件同时拟合同变量集线性基准模型，报告 `dev_explained`（解释偏差比例）优于线性基准的程度（`dev_explained` 优于线性基准已在正向测试验证），并通过 `coord_cols`（可选坐标列）计算残差 **Moran's I** 检验是否仍有未建模的空间自相关（若有空间自相关，标准误偏小、有效样本量虚高）；未给 `coord_cols` 时 Moran's I 如实标 `NOT_EVALUABLE`（`test_stat__gam_property_coord_moran_evaluated_and_row_permutation` 验证给坐标有值、缺坐标不伪造 PASS）。
#### 3.5.4 机器学习模型与验证科学（`stat.ml`，`implemented`）

- **REFORMS 共识框架（文献 `[L]`）**：Kapoor et al. 2024（*Science Advances*，`REFORMS: Consensus-based Recommendations for Machine-learning-based Science`，[10.1126/sciadv.adk3452](https://doi.org/10.1126/sciadv.adk3452)）针对机器学习驱动的科学研究中普遍存在的可重复性与数据泄漏危机，提出了涵盖数据整理、模型训练、调参、评估、结论报告五大环节的共识建议。本实现把 REFORMS 清单**机器可判定项**（如是否训练折内 fit 预处理、OOF 覆盖完整性、基线模型对比、超参搜索是否嵌套在训练集内、组别跨折泄漏检查、随机种子记录）真正执行计算并给出 `PASS`/`FAIL`；而**只能由研究者声明的责任事项**（如是否事先注册假设、外部数据独立来源、非选择性感知汇报全部模型）一律标 **`HUMAN_ATTESTATION_REQUIRED`**，绝不替人类伪造 PASS。
- **无泄漏管道与嵌套交叉验证（全部按源码核对）**：
  - 使用 sklearn **`Pipeline` + `ColumnTransformer`** 把预处理与估计器绑在一起，**只在每个外层训练折上 `.fit()`**（StandardScaler/OneHotEncoder 等统计量绝不见测试折数据）；超参数搜索 `GridSearchCV` 在**训练折内部再做内层交叉验证**，外层测试折不参与选超参（非嵌套 CV 选超参直接拿同一测试折报分，相当于“把考试答案拿去划重点再考同一张卷”）。
  - **外部折划分消费与防篡改**：当提供 `core.cv_design` 产出的 `folds_json` 输入端口时，`stat.ml` 严格核验：① `folds_sha256` 自哈希复算一致（篡改折文件拒绝 `FOLDS_JSON_INVALID` 或哈希不匹配拒绝——`test_stat__ml_reject_group_random_and_tampered_folds` 覆盖）；② 每个样本测试集位置在所有折中**恰好被测试一次**（不多不少）；③ 每一折 `train` 与 `test` 行索引**零重叠**；④ 若声明了分组（group），**同一个 group 的所有行绝不跨出现在不同折的 train 与 test 中**（跨折 group 重叠立即拒绝）。输出 `cv.external_folds_json_used: True` 与 `cv.folds_sha256_verified: True`（已在 E2E 场景 3 断言通过）。
  - **分组与随机 CV 冲突预检**：声明了 `group_column`（如患者 ID、地块 ID）却设置 `cv_strategy='random'`，若未显式豁免会触发技能 preflight `GROUP_LEAKAGE_RANDOM_CV_REJECTED`；即使用户显式给 `allow_random_cv_override=True` 也强制附加 **G2 人类审批** 并在报告中说明泄漏豁免理由。
  - **OOF 指标精确命名与不被美化的数值**：每个样本的外层测试预测（out-of-fold, OOF）汇总后算全局 OOF 指标（避免把各折指标简单平均掩盖折间类别不平衡/分布不均），OOF 行数与每行出现次数核对（每行恰出现一次）；二分类平均精确率命名严格写 **`average_precision`**（sklearn `average_precision_score` 阶梯近似积分，明确区别于梯形法则下采样曲线积分 `auc`），**R² 允许为负值绝不截断到 0**（`test_stat__ml_property_permutation_and_negative_r2_unclamped` 验证）——R²<0 是“模型比直接用均值预测还差”的诚实信号，截断成 0 会掩盖完全失败的模型。始终对比 `dummy` 基线（`best_model_by_primary_oof_metric` 与 `dummy_baseline_primary_score` 并列报告）。
  - **不确定性量化与可解释性（明确简化算法边界）**：① **折内 split-conformal 预测区间/集合**：在训练折内部再划分校准子集用非一致性分数（nonconformity score）分位数构建 conformal 区间/分类集合，报告折外 OOF 经验覆盖率——诚实地依赖交换性（exchangeability）假设（时间非平稳/强分布漂移下覆盖率不保证），标明 split-conformal 而非伪称任意分布精确有限样本保证（经典 split-conformal 有限样本边际覆盖定理在交换性下成立，条件覆盖不保证）；② **置换重要性在留出测试折上计算**（`permutation_importance` 对测试折原始特征列打乱 `permutation_importance_repeats` 次计算性能下降量——在训练集上算重要性会把纯噪声过拟合特征评成“重要特征”）；③ **适用范围（AOA）简化近似**：报告显式声明这是基于训练特征标准化/距离阈值的**简化 AOA 公式实现而非 CAST 包 exact 实现**（不冒充完整领域特定相似度几何精确解）；④ **先验依赖的贝叶斯 PPV/NPV 表**：临床/生态筛查模型常被高 AUC 误导而忽视阳性预测值（PPV）随患病率（prevalence）暴跌——插件输出不同先验患病率情景下由灵敏度/特异度（或混淆矩阵推得的预测概率校准情景）贝叶斯换算的 PPV/NPV 对照表，展示先验改变对预测可信度的影响。

#### 3.5.5 协方差结构方程模型 CB-SEM（`stat.sem.cb`，`implemented`）与偏最小二乘 PLS-SEM（`stat.sem.pls`，`planned`）

- **测量与结构两层分离**：CB-SEM（Rosseel 2012 *Journal of Statistical Software*，`lavaan` 论文，[10.18637/jss.v048.i02](https://doi.org/10.18637/jss.v048.i02)）分两部分：**测量模型（CFA，潜变量 `=~` 观测指标）**回答“我测的量表/指标群是否真在测同一个潜构念（构念效度）”；**结构模型（`~` 潜变量间或潜变量与观测变量间路径回归）**回答“构念间假设路径强度多大”。若跳过测量模型直接拿指标均分相加跑回归（“打包/parcel 或原始均值合成”而不检验），当指标间测量误差大或跨组量表含义不同时会严重偏倚路径系数。
- **估计量与数据测量水平兼容**：连续指标可用 ML / 稳健 MLR（均值方差校正标准误与 Satorra-Bentler 类缩放卡方，配合 `missing='fiml'` 全信息最大似然处理 MAR 缺失）；**有序分类指标**（如 5 级李克特量表）用 DWLS/WLSMV（对角加权最小二乘+均值方差校正）时，lavaan **不支持 `missing='fiml'`**（WLSMV 的 FIML 只对连续正态似然定义）——本实现技能 preflight 与 runner 插件 preflight 双层阻断 `ESTIMATOR_MISSING_INCOMPATIBLE`（已测拒绝），建议 WLSMV 搭配兼容缺失策略或连续指标用 MLR+FIML。
- **中介间接效应 `a*b` 的非对称分布与置信区间**：中介效应 `X → M → Y` 的间接效应是两条斜率系数的**乘积 `a*b`**——即便 `a` 和 `b` 各自服从正态分布，`a*b` 的抽样分布也是偏态、有峰度的（乘积正态分布非正态！），传统 Sobel z 检验（`ab / sqrt(b²SE_a² + a²SE_b²)`）假设乘积正态导致低检验力与错误置信区间。本实现用 `mvtnorm` 从拟合估计的参数协方差矩阵做 **多元正态（MVN）参数模拟抽样**（`indirect_mc_draws` 次，默认 R 侧 2000 次，固定种子）计算路径乘积经验分布的 Monte Carlo 置信区间（或贝叶斯分位区间——本实现是参数 MC 经验分位 CI）：合成已知真值测试中间接真值 `0.7 × 0.5 = 0.35` 落在计算出的 CI 内（实测覆盖）。
- **测量不变性（Measurement Invariance）是跨组比较潜均值的前提**：直接拿两组样本算出的潜均值做比较，默认了一个强假设——两组人对量表题目（指标）的回答刻度含义相同（measurement equivalence）。若不成立，观测到的“组间潜均值差”可能只是某些题目在 A 组理解偏轻、B 组理解偏重（测量偏差，differential item functioning）而非真实构念差异！本实现 `run_invariance_ladder` 真实运行三级阶梯：
  1. `configural`（形态不变性：`group.equal = character(0), meanstructure = TRUE`，各组各自自由估计因子载荷与截距，仅要求因子结构模式相同）；
  2. `metric`（弱/载荷不变性：`group.equal = c('loadings')`，约束因子载荷跨组相等——是**比较回归路径/斜率**的最低要求）；
  3. `scalar`（强/截距不变性：`group.equal = c('loadings', 'intercepts')`，在载荷相等之上再约束指标截距跨组相等——是**比较潜变量均值（latent means）**的必要统计前提）。
  拟合指标比较使用 `pick_common` 保护：只有 `cfi.scaled`/`rmsea.scaled` 在三个模型中都存在且有限时才统一使用 scaled 版本，否则统一用普通 `cfi`/`rmsea`（避免一组 MLR 缩放指标和另一组普通指标混比）。门禁函数 `evaluate_invariance_gates` 按 `ΔCFI = CFI_嵌套约束 - CFI_较松约束 >= -0.01` 且 `ΔRMSEA = RMSEA_嵌套 - RMSEA_较松 <= 0.015`（Cheung & Rensvold 2002 [10.1207/s15328007sem0902_5](https://doi.org/10.1207/s15328007sem0902_5) 与 Chen 2007 [10.1080/10705510701301834](https://doi.org/10.1080/10705510701301834) 的常用拟合指标变化量经验阈值——代码 `threshold_source` 明确标注 `literature_heuristic ... 非绝对定律`）逐级判定：**只要 metric 不通过或 scalar 不通过（或不可评估/未收敛/组数 <2 跳过），`latent_mean_comparison_allowed` 一律为 `False`** 并写明阻断原因（`METRIC_INVARIANCE_FAILED_OR_NOT_EVALUABLE` 或 `SCALAR_INVARIANCE_FAILED_OR_NOT_EVALUABLE`）。`evaluate_invariance_gates` 在 scalar 失败时禁止潜均值比较的单元测试已通过。
- **纵向 CLPM 与 RI-CLPM 区分（跨时因果方向陷阱）**：传统交叉滞后模型（CLPM, Cross-Lagged Panel Model）直接在观测分数上回归上一期得分，**混淆了“个体之间稳定的特质差异”（trait-like between-person difference）与“同一个体随时间偏离自身均值的状态波动”（within-person state change）**——两个变量若各自有个体固定高/低水平且相关，CLPM 会跑出虚假的“交叉滞后预测因果”。随机截距交叉滞后模型（RI-CLPM）给每个个体加一个随机截距潜变量把稳定的个体间差异剥离，再用残差化的个体内波动估计交叉滞后路径。本实现 `longitudinal`/`waves` 参数支持纵向 CLPM/RI-CLPM 结构并已完成真实 lavaan 拟合冒烟测试（`[E2]`）；报告中提醒横断面单波 SEM 的路径系数本身**不能证明时间因果方向**（横断面相关等价拟合模型通常不唯一，`competing_specs` 支持拟合竞争等价模型做 AIC/拟合对比）。
- **拟合异常 Heywood case 与非递归边界**：负残差方差（variance < 0，Heywood case）、标准化载荷绝对值 >1 会被显式计数并触发告警/前提检查而非当作正常解报告；潜变量名称若与观测数据列名冲突抛 `SEM_LATENT_NAME_COLLIDES_WITH_COLUMN` 防语法混叠；每个潜变量至少 2 个指标（`SEM_LATENT_TOO_FEW_INDICATORS`），避免单指标无误差模型不可识别（单指标需显式设定测量误差）。线性路径回归白名单化 `compile_sem_spec_to_lavaan` 已详述于 SPEC 第 8.6 节。
- **PLS-SEM（偏最小二乘路径建模，`stat.sem.pls`）为何列为 `planned`**：PLS-SEM 基于方差最大化分块迭代估计潜变量得分，适合形成性测量（formative indicators 因果指向构念而非反映性反映构念——两者箭头的因果方向完全不同！把形成性指标塞进反映性 CFA 算 Cronbach α 是概念错误）和复杂探索模型，但其参数估计目标与 CB-SEM 协方差拟合不同，不能用 ML 拟合优度 χ² 的标准直接套，且常用 R 包（`seminr`/`plspm`）尚未在本机扩展 R 前缀中锁定安装。为严守“不往锁定环境乱装包、不 mock SEM 结果”原则，`stat.sem.pls` 保持 `planned`，SPEC 写明 Mode A/Mode B 显式声明、 bootstrap CI 覆盖与形成/反映不混用的验收标准。
#### 3.5.6 分段结构方程模型 Piecewise SEM（`stat.sem.piecewise`，`implemented`）

- **适用场景**：自然生态/环境系统中样本量往往只有几十到几百，变量间关系非正态、非线性或存在随机效应（不同样地/年份随机截距）——lavaan CB-SEM 要求协方差整体多元正态和较大样本量且难直接塞复杂混合效应，而 piecewise SEM（Lefcheck 2016 *Methods in Ecology and Evolution*，[10.1111/2041-210x.12512](https://doi.org/10.1111/2041-210x.12512)；R 包 `piecewiseSEM 2.3.2` 已锁定实测 `library()` 通过）把整体因果图拆成**一组可独立拟合的局部子模型（local models，可以是 OLS/GLM/混合效应模型 lme4）**，用**有向分离（d-separation）检验**检验整体因果图蕴含的条件独立假设是否被数据支持。
- **Fisher's C 统计量与 d-separation 基础集**：若因果图 DAG 蕴含一组 k 个条件独立声明（ independence claims ），在零假设（模型图正确、这些变量间在给定条件下确实独立）下，对应的 k 个局部独立性检验 p 值近似服从均匀分布，`C = -2 Σ_{i=1}^{k} ln(p_i)` 渐近服从 **自由度 `df = 2k`** 的卡方分布（chi-square）。**关键陷阱：`df = 2k`，当 k = 0（图饱和或局部结构没有可独立检验的非相邻节点对）时 `df = 0`，Fisher's C 检验在数学上不可检验（not testable / saturated）**——很多脚本或粗心封装在 `df=0` 或 NaN 时写 `p = 1.0` 冒充“完美通过”！本实现遇到饱和/不可检验情况返回 `not_testable_saturated = True` 且 **`p_value = None`**（绝不填 1.0），测试 `test_stat__sem__piecewise_reject_cycle_and_saturated_not_faked_p1` 实测通过。
- **有向因果环（reciprocal / feedback loops）非递归模型不支持**：piecewiseSEM 的 d-separation 基础集建立在**有向无环图（DAG）**上——若 A→B 同时 B→A（互惠因果反馈环），标准 d-separation 基础集不可直接应用（处理互惠因果需工具变量/2SLS 等专门计量方法，未认证前严禁伪装支持）。本实现技能 preflight 与 runner 双层用 DFS 三色/拓扑排序检查 `predictor -> response` 有向图，发现环立即拒绝 `RECIPROCAL_LOOP_UNSUPPORTED` 并给出 `cycle_nodes`（已测通过）。
- **双向相关误差 `%~~%` 与伪重复边界**：两个变量之间若存在未建模的共同外生驱动（遗漏共同原因）或双向相关误差，piecewiseSEM 用 `%~~%` 声明**对称相关误差协方差**——声明 `x1 %~~% x2` 会**移除相应的非相邻条件独立检验声明（basis set 变小，Fisher C 的 df 减少）**并估计两者残差相关。注意源码中构造方式：用 `as.call(list(as.symbol('%~~%'), as.symbol(v1), as.symbol(v2)))` 直接构造 R 语言调用对象（而非 `eval(parse(text=...))` 拼接字符串），既安全又保证 piecewiseSEM 的 `as.formula`/更新机制识别 `%~~%` 符号；实测加入相关误差后 Fisher C 的 `df` 确实比无相关误差模型减少（`test_stat__sem__piecewise_property_correlated_errors_reduces_df`）。报告专门提醒：`%~~%` **不能替代**对重复测量/空间聚类的层级随机效应建模——重复测量非独立性必须用 `local_models[*].random_effects` 显式建模（对应 lme4 随机截距），否则 `p` 值因伪重复而偏小。同时局部模型完整案例数 `< 20` 拒绝（`INSUFFICIENT_COMPLETE_CASES_FOR_PIECEWISE_SEM`），完整案例筛选在全部涉及变量上统一进行以保证 d-separation 比较基于同一组观测。
- **模型选择与局部多重检验**：整体拟合除了 Fisher's C 与 `p` 值，还报告与**饱和基线模型**对比的小样本修正信息准则差 `dAICc_vs_saturated_baseline`（避免只看 C 的 p>0.05 就说“图是对的”——p 不显著只代表未拒绝而非证明等价，AICc 衡量简洁拟合权衡）；局部路径斜率系数表跨全部局部子模型统一做 **Benjamini–Hochberg FDR 校正**（列 `q_value_BH_across_all_local_slopes`），而不是每个子模型各算各的 p 值挑显著的讲故事。`standardize`（默认 `'scale'`）对非随机效应/offset 的数值结构变量做 z-score 标准化使路径系数可比。

#### 3.5.7 多元生态统计（RDA/CCA/dbRDA/距离与排序，`stat.multivariate_eco`）

- **群落多变量数据特性**：群落物种矩阵 `Y`（n 样点 × p 物种）通常极度稀疏（大量结构零）、右偏且**非欧几里得距离关系**（物种组成相异度 Bray-Curtis 不满足欧氏嵌入的所有性质）。直接用原始计数欧氏距离 RDA 会被 1–2 个高丰度优势种完全支配（双零值问题 double-zero：两个都没有某物种的样点在欧氏距离下显得“相似”其实毫无共同物种证据）——因此群落生态常先做 **Hellinger 转换**（先算相对丰度再开平方 `sqrt(y_ij / y_i+)`，使 Hellinger 距离具有良好欧氏性质）再用 RDA（线性约束排序），或对 Bray-Curtis/Jaccard/UniFrac 距离矩阵直接做距离型冗余分析 **dbRDA / 距离约束排序（vegan `capscale`）** 与 **CCA**（单峰响应模型）。PERMANOVA（`adonis2`）与 PERMDISP（`betadisper`）同样是非参数多元比较主力，已在 `seq.amplicon.diversity` 中通过 `vegan_diversity_checks.R` 实现并交叉核对。
- **核心卡点**：① **距离矩阵的欧氏可嵌入性与负特征根**：Bray-Curtis 距离矩阵作主坐标分析（PCoA/MDS）常出现**负特征值（negative eigenvalues）**，直接截掉负轴做线性回归会改变距离几何；是否加常数校正（Lingoes / Cailliez additive constant）需显式声明并报告负特征根比例。② **解释变量筛选与多重共线/前向选择假阳性**：把几十上百个环境变量全扔进 `ordiR2step` 或逐步回归，不做双停止规则（显著性 α 与调整 R² 上限双约束）会把调整 R² 越筛越大、产出高度过拟合的环境驱动解释；群落解释度必须同时报告**未校正 R² 与调整 R²（adjusted R²）**。③ **置换设计与伪重复**：存在重复测量样地/空间区组时，无限制自由打乱标签做 `adonis2` 违反置换零假设（exchangeability 破坏）——必须声明 `strata`/区组限制置换，与本技能 `core.cv_design` 组泄漏防控同一原则。④ **Mantel 检验滥用**：Mantel 检验（两个距离矩阵的相关系数置换检验）被大量生态论文用来证明“环境距离驱动群落距离”，但统计学界已多次指出其在偏相关推广和复杂设计下功效低、错误率控制问题多，能用直接回归/多元约束模型（dbRDA/partial dbRDA）时不应只给一个 Mantel r。

- **当前状态**：`stat.multivariate_eco` 为 `planned`（QIIME 环境 Rscript 已带 `vegan 2.7.3` 可支撑真实 RDA/dbRDA/vegan 脚本扩展，列入 SPEC M2 第一批优先实现项）；**`stat` 类整体状态**：5 个 `implemented`（`stat.glm`、`stat.gam`、`stat.ml`、`stat.sem.cb`、`stat.sem.piecewise`）+ 2 个 `planned`（`stat.sem.pls`、`stat.multivariate_eco`），外加 `core` 类 3 个 `implemented` 建模设计底座。

**3.5.8 常用统计（`category=stat`）7 个原子预设状态汇总（另附 `core` 3 个底座）（`category = stat`）预设状态清单**

| 预设 ID | 中文名称 | 状态 | 执行引擎 | entry_stage |
|---|---|---|---|---|
| `stat.gam` | mgcv GAM（REML、choose.k/gam.check、共曲率、模拟残差与偏效应网格） | `implemented` | `r-qiime-env` | `tabular_smooth_model` |
| `stat.glm` | GLM 主模型（statsmodels + R glm 核对）+ Firth 分离敏感性与模拟/DHARMa 残差 | `implemented` | `mixed` | `tabular_model_data` |
| `stat.ml` | 防泄漏 Pipeline 折外 ML（REFORMS 机器核查、conformal、AOA 与先验 PPV） | `implemented` | `python-uv` | `supervised_ml` |
| `stat.multivariate_eco` | 生态多元 RDA/dbRDA/CCA、条件 PERMANOVA 与 Mantel 替代分析 | `planned` | `r-ext-env` | `planned_preflight` |
| `stat.sem.cb` | lavaan 协方差结构 SEM（ML/MLR/WLSMV、中介 MC CI、测量不变性阶梯与 CLPM/RI-CLPM） | `implemented` | `r-ext-env` | `sem_data` |
| `stat.sem.piecewise` | piecewiseSEM 局部方程 Fisher's C / dAIC 与随机效应结构方程 | `implemented` | `r-ext-env` | `piecewise_sem_data` |
| `stat.sem.pls` | PLS-SEM 复合模型、HTMT 与 PLSpredict 预测力评估契约 | `planned` | `r-ext-env` | `planned_preflight` |

**建模设计底座（`core`）3 个原子预设状态（`category = core`）预设状态清单**

| 预设 ID | 中文名称 | 状态 | 执行引擎 | entry_stage |
|---|---|---|---|---|
| `core.crossmodal_align` | 跨模态实验单元/ID 显式映射对齐与深度/时间/fraction 冲突检查 | `implemented` | `python-uv` | `preflight` |
| `core.cv_design` | 分组/空间块缓冲/时间前推/留研究交叉验证折设计 | `implemented` | `python-uv` | `plan` |
| `core.ingest_profile` | 多格式数据接入画像与删失/方向/污染感知预检 | `implemented` | `python-uv` | `preflight` |

### 3.6 领域六：数据治理框架（元数据管理、数据湖/湖仓、血缘与访问政策）

**先明确本领域的状态分层（诚实原则）**：治理相关的**底层代码能力已经真实实现并测试通过**——包括 SQLite WAL 数据目录与不可变哈希冲突检测、内容寻址存储 CAS、撤回墓碑与受影响运行 BFS 血缘闭包、许可/隐私/坐标政策引擎 `policy.py`、ISA-Tab 图解析 `isa_tab.py`、哈希清单本地适配器与 `sample-metadata-v1`/`dataset-manifest-v1` Schema；但是 `presets/catalog.json` 中 **`gov.metadata_isa_mixs` 与 `gov.datalake_lakehouse_plan` 这两个原子预设当前的 `status` 是 `planned`**（`CLI run` 返回 `PRESET_NOT_IMPLEMENTED`）。下面把领域需求与已实现底座一一对应说明，绝不把“底座代码能调用”偷换成“原子预设已上线”。

#### 3.6.1 元数据管理：ISA-Tab、MIxS、本体与实验单元角色

- **为什么自由格式 CSV 元数据是分析失败的头号温床**：数据分析脚本最常见的报错不是算法错误，而是元数据表格的列名拼写不一致（`Sample_ID` vs `sample-id` vs `sample id`）、样品顺序与数据矩阵错位、把技术重复当成生物学重复（伪重复）、单位只写在论文方法段而不在数据表里、坐标列分不清经度纬度顺序。元数据治理的首要目标是把“隐含在研究员脑子里的实验设计”变成**机器可校验的显式声明**。
- **ISA 框架（Investigation–Study–Assay，ISA-Tab）标准结构**：ISA-Tab 由三张 TSV 表组成——`i_*.txt`（Investigation 调查整体、人员、项目、实验因素声明）、`s_*.txt`（Study 研究：从 Source 来源到 Sample 样本的材料谱系）、`a_*.txt`（Assay 测定：从 Sample 到 Extract、Labeled Extract、Assay、Scan 等仪器测定节点）。节点由特定列名标识（`Source Name`、`Sample Name`、`Extract Name`、`Labeled Extract Name`、`Assay Name`、`Scan Name`、`Hybridization Assay Name`、`Pool Name` 等），每个节点后可跟随属性列：`Characteristics[...]`（样本固有特征，如 `Characteristics[organism]`）、`Factor Value[...]`（实验处理因素水平，如 `Factor Value[dose]`）、`Parameter Value[...]`（协议参数值，如离心温度）、`Comment[...]` 与紧随的 `Unit` 单位列。
- **卡点：ISA-Tab 不能按“行号对齐”机械 merge 成一张平表**！在真实生物学实验中，1 个 Sample 可能提取 2 份 Extract，每份 Extract 又上机测定 3 次 Assay（技术重复）——`s_*.txt` 有 N 行，`a_*.txt` 可能有 6N 行甚至非均匀分叉；如果程序员图省事用 pandas 按行位置拼接 `s_df` 和 `a_df`，或者盲目按 `Sample Name` 做笛卡尔内连接，就会把某个 Sample 的 `Factor Value` 贴到别的 Sample 的 Assay 上（**系统性错配且不报错**）！
  本实现 `isa_tab.py` 的真实解法（源码核对）：
  1. 解析每个 TSV 时按 header 识别各节点列的位置区间，把紧跟其后的 `Characteristics[`、`Factor Value[`、`Parameter Value[`、`Comment[`、`Unit` 列归入前一个节点的属性槽，提取非空节点名为图节点（key = `kind:name`，如 `Sample:S01`），并把同一数据行中出现的节点序列 `zip(seq, seq[1:])` 连接成有向边；
  2. 合并所有 `s_*.txt` 与 `a_*.txt` 的节点表与去重边集（节点属性跨表合并时若同一属性字段出现两个不同值记 `ATTRIBUTE_VALUE_CONFLICT` anomaly，空节点名单元格记 `EMPTY_NODE_NAME` anomaly）；
  3. 构建正向邻接表 `adj` 与反向邻接表 `rev_adj`，通过 **BFS 图可达性（`connection_method = 'isa_node_name_graph_reachability_not_row_merge'`）** 计算 `sample_to_assays`（每个 Sample 沿有向边可达的全部 Assay）与 `assay_to_samples`（每个 Assay 反向可达的全部 Sample）——**多分叉样本-测定拓扑准确还原，1 Sample ↔ 多个 Assay 完整映射**；
  4. 输出孤立 Assay 告警 `ISOLATED_ASSAY_WITHOUT_REACHABLE_SAMPLE:<name>` 与无下游 Assay 的样本告警 `SAMPLE_WITHOUT_DOWNSTREAM_ASSAY:<name>`。已有离线单元测试构造分叉 ISA 目录验证图可达性正确。

- **MIxS（Minimum Information about any (x) Sequence）与生态/环境元数据最小信息包**：由 GSC（Genomic Standards Consortium）维护的 MIxS 标准（MIMS 针对宏基因组/基因组序列、MIxS-B 针对生物样本环境，按环境分包 `soil`、`water`、`sediment`、`human-gut`、`host-associated` 等扩展包）规定每个测序样本必须报告的元数据字段（采样经纬度与海拔/深度、采样时间、环境包必填的物理化学参数如 pH/温度/盐度、采样方法、储存条件、提取与扩增协议）。MIxS 的核心痛点是**各环境扩展包必填字段不同**、部分历史项目很多字段填 `not collected`/`missing`（MIxS 允许特定缺失占位词但需在元数据中区分“未采集”与“采集了未填”）以及环境本体 ENVO term 映射不一致（自由文本如 `'forest soil'`/`'林地土'`/`'soil'` 没映射到统一 `ENVO:` term 就无法跨研究合并）。此外公共仓库 BioSample 字段名与 MIxS 字段名存在映射关系（如 NCBI BioSample 的 `lat_lon` 与 MIxS `latitude`/`longitude` 拆分格式差异、`collection_date` 日期粒度与时区精度）。
- **本系统的元数据角色 Schema `sample-metadata-v1`**：把元数据列统一映射到 **15 种受控角色枚举**（直接来自 Schema `enum`）：`sample_id`、`experimental_unit`（独立实验单元！）、`group`（分组因子）、`covariate`（连续/分类协变量）、`batch`（批次）、`run_order`（上机/进样顺序）、`concentration`（DNA/样品浓度）、`control_flag`（阴性/阳性对照标记）、`coordinate`（空间坐标）、`time`（时间）、`depth`（采样/测序深度）、`fraction`（组分/相态/粒级）、`technical_replicate`（技术重复标识）、`outcome`（结局变量）、`weight`（样本权重）；每列显式声明 `value_type`（`string/integer/float/boolean/datetime`）、可选 `unit`、`qiime_type`（`categorical`/`numeric`）、`missing_tokens`、`reference_level`（显式参考水平）以及 `experimental_unit_column` 与 `metadata_sha256`。**这 15 种角色正是把“实验设计语义”和“数据列名”解耦的关键**：`stat.ml` 泄漏检查找 `group_column`、`core.crossmodal_align` 找实验单元键、GLM 找参考水平、QIIME 找 `#q2:types` categorical/numeric，全都基于显式声明而不是正则猜列名。

#### 3.6.2 数据湖与湖仓一体（Data Lake / Lakehouse）：从“一堆文件夹”到可治理数据资产

- **数据湖（Data Lake）的经典失败模式——“数据沼泽”（Data Swamp）**：早期企业/实验室把原始测序 FASTQ、质谱 mzML、仪器导出 Excel、R 临时 RDS、地理 TIF 一股脑扔进对象存储（S3/OSS/HDFS）或共享 NAS 分文件夹堆放，三个月后没人知道：`final_v3_use_this(1).csv` 到底对应哪批样品？谁改过里面的数？为什么有 5 个同名 `sample_table.tsv`？为什么删了一个目录后有 20 个下游报告失效？根因是**缺少不可变快照、Schema 强约束、事务原子提交、数据血缘与数据目录（Data Catalog）**。
- **湖仓一体（Lakehouse）核心技术栈及其解决与残留的卡点**：
| 层/机制 | 解决的问题 | 实操卡点与易错细节 |
|---|---|---|
| **存储格式层 Parquet / ORC** | 列式存储、压缩编码（Snappy/ZSTD/Delta 编码）、按列读取与谓词下推（predicate pushdown）、内嵌 schema（类型明确） | 1) 小文件爆炸（small files problem）：每次小批量追加写产生几千个小 Parquet 文件，元数据规划开销远超数据读取本身（list 操作慢、Parquet footer 解析占 80% 时间）→ 必须定期 compaction 合并与合理分桶；2) **分区裁剪与分区基数权衡**：按高基数列（如 `sample_id` 有百万级不同值）做目录分区会产生百万级小目录与小文件（灾难），按过低基数列（如 `year` 只有 2 个值）分区则裁剪效果微弱；3) Parquet 列统计（min/max/null_count）在数据页未排序或高随机分布时无法跳过 row-group，导致假下推失效 |
| **表格式 / 事务元数据层：Apache Iceberg、Delta Lake、Apache Hudi** | 在数据湖文件之上提供 **ACID 事务快照隔离**（读者要么看到完整提交前的快照要么看到提交后的快照，绝不会读到写了一半的文件集）、**time travel（按 snapshot_id 或时间戳回溯任意历史版本）**、Schema 演进（加列、改列名——Iceberg 用列 ID 追踪字段身份，按列名追踪格式改名会错读旧数据）与分区演进 | 1) **快照膨胀与 `vacuum`/孤儿文件清理风险**：表持续追加 commit/删除文件后，旧快照引用的数据文件仍留在对象存储中占空间（可达当前活跃数据数十倍）；执行 `expire_snapshots` / `VACUUM` 物理删除旧文件时，若保留窗口（retention window）**短于当前正在运行的最长读事务时长**，会**误删正在读取的快照文件导致线上查询崩溃或结果错乱**！安全窗口必须大于最大并发读作业运行时间并留足余量；2) Schema 演进类型提升约束（如 `int -> long` 可提升，`float -> double` 可提升，但 `int -> string` 或改嵌套结构语义在严格表格式下受限或破坏旧读者）；3) 并发乐观锁冲突（optimistic concurrency control）在元数据 catalog 提交阶段冲突需有界重试而非无限重试 |
| **元数据目录与 Catalog（Hive Metastore、REST Catalog、Nessie、Glue 等）** | 统一命名空间（namespace.table 而非硬编码文件路径）、记录当前 snapshot 指针、授权与审计入口 | 不同引擎直接绕过 Catalog 读写底层 Parquet 目录会破坏一致性（“旁路写入 bypass”导致 Catalog 元数据与实际文件不一致）；多表事务与跨 catalog 一致性需要专门协调 |
| **分层架构 Bronze/Raw → Silver → Gold（Medallion）** | Raw 层保存不可变原始摄入（只增不改或快照追加），Silver 层做清洗、类型/单位统一、去重与实验单元对齐，Gold 层面向特定分析模型产出宽表/特征表 | 常见反模式是把 Gold 汇总表回写覆盖 Raw 层（破坏原始证据）或在 Silver 层直接做会破坏行粒度的聚合后还叫 Silver（下游 join 时行数膨胀）；每一层转换都必须记录上游快照 ID 与转换代码哈希（血缘 lineage） |
| **对象存储 S3 语义与一致性** | 弹性扩展、低成本、按内容寻址（ETag） | 对象存储路径**没有目录概念**（`a/b/` 前缀删除与 rename 不是原子目录操作——rename 一个“目录”在对象存储里是 copy N 个对象再 delete N 个对象！在 rename 中途崩溃会留下一半新一半旧的文件）；因此湖仓表格式用“写新不可变文件 + 原子提交元数据清单（manifest list 文件指针原子替换）”来解决，绝不靠目录 rename；`ETag` 在 multipart upload 或加密模式下**不等于文件 MD5**（不能拿 ETag 当内容哈希校验，必须自己算 SHA-256——本系统 `sha256_file` 全部自算 SHA-256） |

- **本系统已实现的可运行治理底座（单节点本地版本，代码边界如实描述）**：
  1. **不可变原始清单与快照哈希**：`dataset-manifest-v1` 记录每个文件相对路径、SHA-256、`size_bytes` 与角色 `role`，`files_manifest_sha256` 为整个文件描述列表的 canonical SHA-256；`catalog_store.register_dataset` 若同一 `dataset_id` 试图写入不同 `manifest_sha256` 直接抛 `IMMUTABLE_DATASET_CONFLICT`（拒绝原地篡改数据集身份）。
  2. **内容寻址存储（CAS）与快照表**：`put_cas_bytes` 以内容 SHA-256 作为存储键（`cas/<前2位>/<sha256>`），写临时文件 `fsync` 后 `os.replace` 原子落盘——相同内容写入 100 次也只占 1 份物理存储且天然去重；不同内容哈希绝不指向同一地址（内容寻址天然防“同名文件不同内容覆盖”）。`register_snapshot` 校验 `snapshot.items_sha256` 与真实 `items` 列表哈希一致（不符 `SNAPSHOT_ITEMS_HASH_MISMATCH`）后把 canonical JSON 字节写进 CAS 并在 SQLite 记录 `cas_path`——这就是“数据湖 Bronze/Silver 不可变快照”的最小可用原型，且读取时 `get_snapshot` 直接返回反序列化的 `items` 与 `tombstoned` 状态。
  3. **墓碑（tombstone）机制与血缘影响闭包（不用物理删除换取审计可追溯）**：当某个公共数据源撤回（如论文撤稿、数据仓库因伦理原因撤回样本）或某批次样本被证明标签标错时，直接 `rm` 删除原始文件会让历史分析报告失去重放依据、也无法追查哪些报告受影响。本实现 `add_tombstone(store_dir, target_id, reason_zh, created_at)` 在 `tombstones` 表记录原因并把对应 snapshot 的 `tombstoned` 标志置 1（**保留 CAS 原始字节供审计重算**），返回沿 `run_inputs` BFS 闭包计算出的 `impacted_run_ids`（所有直接或间接消费了该目标快照/数据集的运行 ID）；随后 `policy.evaluate_policy` 一旦看到 `context.tombstoned=True` 立即 `DENY`（错误码 `SOURCE_WITHDRAWN_TOMBSTONE`），阻止下游继续使用被撤回快照缓存的结果。
  4. **PROV 血缘与运行血缘图**：`provenance.py` 生成标准命名空间的 PROV 关系（Entity/Activity/Agent、`used`、`wasGeneratedBy`、`wasDerivedFrom`、`wasAttributedTo`）且带自哈希，链接输入内容哈希、父 QIIME `.qza` UUID 与导出文件哈希；`catalog_store.register_run` 记录 `run_id`、`plan_id`、`plan_sha256`、`preset_id`、`status`、`evolution_version` 和 `run_inputs` 上游引用（同 `run_id` 改换 `plan_sha256` 抛 `IMMUTABLE_RUN_CONFLICT`）。演化回滚时正是利用这张运行血缘图查出 `evolution_version == old_version` 的直接运行 + 消费其输出的传递下游运行清单写入 `rollback_report.json`。
  - **明确未实现的湖仓高级能力（不虚报）**：本地底座未实现分布式 Iceberg/Delta 事务提交服务、REST Catalog 服务端、对象存储 S3 的乐观锁多写者并发控制与自动 Parquet compaction 守护进程；这些属于 `gov.datalake_lakehouse_plan`（`planned`）在 M3/M4 的扩展目标（SPEC 第 2 节 `gov.datalake_lakehouse_plan` 卡片已给出小文件基数审计与孤儿文件零误删的验收不变量）。
#### 3.6.3 数据安全、许可与隐私政策（`policy.py` 已实现）

- **未发表数据与外部 LLM 披露风险**：把未发表论文的原始行数据或未公开坐标直接贴给外部商业 LLM API 可能违反资助协议、期刊 embargo 或合作单位保密条款——而用户可能不知道宿主 Agent 默认开启云端推理。本实现 `policy.evaluate_policy` 对 `action='external_llm_disclosure'`/`'external_upload'` 在 `classification ∈ ('confidential', 'unpublished')` 且未获显式 G3 审批（`human_g3_external_disclosure_approved`）时返回 `DENY`（`UNPUBLISHED_CONFIDENTIAL_EXTERNAL_DISCLOSURE_DENIED`），获批后也只允许附加条件输出：`only_deidentified_aggregate_summary_to_external_llm`、`no_raw_rows_no_identifiers`、`record_external_service_terms`。
- **许可协议（SPDX）机器判定**：数据许可不是法律装饰而是使用边界——CC0/CC-BY 开放可再分发（CC-BY 需署名 attribution）、ODbL（OpenStreetMap/部分地理数据使用）具有相同方式共享与派生数据库开放义务（当 `odbl_derivative_share_open is False` 时政策判 `LICENSE_PROHIBITS_REDISTRIBUTION`）、CC-BY-NC 系列含 `NonCommercial` 或 `redistribution_policy='noncommercial_only'` 只能 `ALLOW_WITH_CONDITIONS` 并强制带条件 `noncommercial_use_only` + `must_attribute_original_source`（商业公司 R&D 环境若触发此条件必须停下来找人工确认能否使用！）、ShareAlike 强制 `share_alike_derivative_under_compatible_license` 条件、`redistribution_policy='restricted'` 必须经 G3 人类批准否则 `RESTRICTED_REDISTRIBUTION_NEEDS_HUMAN_G3`。OpenAlex 虽然元数据主体 CC0，但本实现连接器 `redistribution_policy` 仍注明“由倒排索引重建的摘要可能带出版商版权条款，需查上游”，Crossref 也注明“部分摘要受出版商版权保护不可批量再发布”——这种细节区分避免了“API 免费所以内容全可商用再发布”的常见误解。
- **敏感坐标保护与小单元抑制**：物种保育地点（极危物种巢址）、受保护人群样点坐标属于 `classification='sensitive_coordinates'` 或含坐标数据：政策对原始坐标外发要求空间网格泛化条件（`spatial_generalization_grid_required_before_export`）与小于 `min_cell_n`（默认 5）的格子抑制条件（`suppress_small_cells`）。辅助函数 `generalize_coordinates` 把经纬点四舍五入/floor 到指定 `grid_deg` 网格中心并注明高纬度经度米距变短的精度效应；`suppress_small_cells` 丢弃/屏蔽样本数 `< min_cell_n` 的格子并在结果中明确标注 `rule_source`：该阈值只是**启发式抑制，不等同完备的统计披露控制保证**（不做差分隐私声称）。
### 3.7 领域七：公共数据挖掘渠道（公共组学/文献/环境元数据的跨库发现、映射与合规利用）

公共数据挖掘的价值在于把分散在多个国际公共库中的数据关联起来做元分析、多组学整合或文献证据图谱；其最大卡点在于**“Accession 编号体系五花八门、跨库层级不对齐、API 协议在 2025–2026 年频繁改版、HTTP 200 返回非数据内容”**。第 4 章给出逐条带 wire 时间戳与行号的 2026-12-19 实测大表；本节聚焦数据挖掘的方法论、跨库关联模型与渠道生态分层。

#### 3.7.1 国际核酸序列库（INSDC）层级与跨库 Accession 图谱

- **INSDC（International Nucleotide Sequence Database Collaboration）三方同步体系**：NCBI GenBank/SRA（美国）、ENA（欧洲 EMBL-EBI）、DDBJ（日本）按日交换序列与项目元数据，但不同库的 Web API 字段命名和查询语法不同：
| 层级粒度（生物学含义） | NCBI 常见 Accession 前缀 | ENA 字段/Accession 对应 | 常见错配坑 |
|---|---|---|---|
| **BioProject / Study（研究项目）**：一个资助课题/一项研究计划 | `PRJNA...`（也可见 `PRJEB...` 源自 ENA 的二级项目、`PRJDB...` 源自 DDBJ） | `study_accession`（常为 `PRJNA...` 或 `ERP...`）、`secondary_study_accession`（常为 `SRP...`） | 把 `SRP...`（SRA Study）与 `PRJNA...`（BioProject）当成两个不同研究去重计数，导致同一研究在跨库合并时被重复计入两次！需要同时保留主、副 study accession 做等价键归一 |
| **BioSample / Sample（生物样本）**：一份物理/生物来源样品 | `SAMN...`（NCBI BioSample；部分早期为 `SRS...` 是 SRA Sample） | `sample_accession`（ENA 可能显示 `SAMEA...` 或 `SAMN...` 或 `ERS...`）、`secondary_sample_accession` | `SRS...` 是 SRA 内部样本记录号，而 `SAMN...` 是 BioSample 编号；跨库 join 时必须显式选对接口字段（如 ENA `sample_accession` 与 BioSample 映射），不能拿 `SAMN` 字符串去匹配 `SRS` |
| **Experiment（测序实验设计）**：某样品的一次测序文库/实验设计 | `SRX...` | `experiment_accession` | 一个 Experiment 因 Illumina 多 lane 拆分或多次重测序会产生**多个 Run** |
| **Run（单次测序运行产生的读段文件）**：实际下载的 `.fastq.gz` / 读段单位 | `SRR...`（或 `DRR...` DDBJ、`ERR...` ENA） | `run_accession`（`ERR...`/`SRR...`/`DRR...`） | **伪重复重灾区**：若用户以为“一个样本一行”，把同一 BioSample 的 4 个 lane Run 直接当 4 个独立生物学样本进统计模型，样本量 n 虚增 4 倍、p 值虚小！必须先声明目标分析单元是 `run`、`experiment` 还是 `sample`，在更高层级统计时必须合并读数或设随机效应并记录合并映射 |
| **ENA 元数据关联 BioSample/项目**：ENA `result=read_run` 返回字段 | — | `run_accession`、`sample_accession`、`study_accession`、`experiment_accession`（以及 `scientific_name`/`tax_id`） | 实测正确参数 `result=read_run` 下 `SRR000001` 返回 `{'run_accession': 'SRR000001', 'sample_accession': 'SAMN00001583', 'study_accession': 'PRJNA33627'}`（wire 469）——一条记录同时给出三级 accession，是跨库 ID 映射桥的核心数据源 |

- **NCBI Entrez UID ≠ SRA Accession（2026-12-19 wire 469 实测）**：调用 NCBI E-utilities `esearch.fcgi?db=sra&term=SRR000001&retmode=json` 返回 HTTP 200（耗时 0.75s），响应中 `count='1'`，但 **`idlist` 里是 `['8']`（Entrez 内部整数 UID）**，根本不是字符串 `'SRR000001'`！如果下游代码直接把 `esearch` 的 `idlist` 当 SRA run accession 拼下载 URL 或当样本 ID 关联表格，全部关联失败或错配到别的样本。正确路径是：ESearch（`usehistory=y` 获取 `WebEnv` + `QueryKey` 与 `count`）→ ESummary（带 `WebEnv`/`query_key`/`retstart`/`retmax` 分页拉摘要文档）或 EFetch → 从摘要字段（如 `runs`/`RunAccession` 或 `expxml`/`accession`）提取真正的 `SRR`/`SRX`/`SRS`/`SRP` 编号。同时无 API key 时 NCBI 限流为每秒 3 次（实测响应头 `X-Ratelimit-Limit: 3`, `X-Ratelimit-Remaining: 2`）——客户端必须解析限流头与退避，不能暴力并发。
- **MGnify（EBI 宏基因组分析平台）桥接价值**：MGnify 不仅提供研究/样本目录，还预跑了标准组装与分类/功能管线（`pipeline_versions` 如 `V6`），并通过 `ena_accessions` 与 ENA run/study 编号互相关联——因此 **MGnify 是把“公共宏基因组已分析功能表”与“ENA/SRA 原始读段”桥接起来的关键枢纽**。但实测发现其 API 版本迭代差异巨大（详见 4.1 实测表）：v1/root 多次超时、v2 list 返回 `{count, items}` 而非 v1 的 `data` 结构、部分 v2 study 对象 `features.pipeline_versions` 为空数组 `[]`（异常/未跑标准管线的研究条目混入列表——代码不能假定所有 study 都有 `V6`）。
#### 3.7.2 代谢组、蛋白质组与化学公共库生态

- **代谢组公共库**：**MetaboLights**（EBI，`https://www.ebi.ac.uk/metabolights/`）与 **Metabolomics Workbench（MW）**（美国 NIH 资助）是两大主要代谢组原始谱与代谢物数据公共库。二者 accession 前缀不同（MetaboLights 研究号 `MTBLS...`，MW 研究号 `ST...` 与项目号 `PR...`）。
  - **MW 的键空间与 HTTP 200 伪成功陷阱（本报告最重要的实测发现之一 `[E3]`）**：2026-12-19 03:41–03:43 UTC 的连续探测（wire 476、484、523、530、545、579）揭示 MW REST 接口存在极不友好的多种失败伪装：① 查询 `ST000001` 的 `summary` 返回 HTTP 200、`Content-Type: application/json`，body 却是 **`b'[]'`**（空数组！而查询 `available` 端点能列出合法输出项名）；② 查询 `ST000001` 不存在的输出项（如默认路径用了不存在的 item 名）返回 HTTP 200 但 Content-Type 是 `text/html`（或未显式正确标注）的 body：**`b"This output item does not exist<br> Chose from: 'available','summary','factors',..."`**——**HTTP 200 状态码配一段 HTML 报错文本**；③ 换用 `PR...` 键访问不存在的输入项时返回 HTTP 200 `text/html`：`b"This input item does not exist<br> Chose from: 'study_id','analysis_id',..."`（wire 579）——说明 MW 内部对输入键类型（`ST` study 键、`PR` project 键等）区分严格，拿错键类型或 item 名时会以不同格式报错；④ 对 `mwtab` 输出项请求返回 HTTP 200 `application/json`，实际 body 只有 **2 个字节 `b'[\n'`（未闭合的 JSON 残片！）**，而 `txt` 后缀请求返回 HTTP 200 `text/plain` body 为 `b''`（空体，`Content-Length: 0`，wire 538/545）。
  这一组实测直接教会系统一条铁律：**HTTP 200 状态码绝不等于拿到了有效数据**——必须经过 UTF-8 解码、HTML 开头检测、严格 JSON 解析（拒绝 NaN/Infinity）、顶层类型检查、非空数组业务语义检查五道关，并把每种失败模式映射到稳定错误码（`UPSTREAM_EMPTY_BODY`、`UPSTREAM_HTML_BODY`、`UPSTREAM_INVALID_JSON` 带 `truncated_suspected`），绝不把 HTML 错误页存成 `.json` 快照入库。也正因为如此审慎，本轮**没有把 MW 上线为第 7 个在线连接器**（避免交付一个会把错误 HTML 当数据写入快照的伪适配器），而是实现了专门的离线异常分类器 `diagnose_metabolomics_workbench_response` 并在连接器测试中用 FakeTransport 重放所有这 4 类真实 200 异常体验证拦截逻辑。
  
  - **MetaboLights 与 PRIDE（蛋白质组）**：MetaboLights `ws/studies/MTBLS1` 实测 HTTP 200（4.57s）返回正常 JSON 对象 `{'mtblsStudy': {'studyStatus': 'Public', ...}}`（wire 469）；PRIDE Archive（蛋白质组学公共库）`ws/archive/v2/projects/PXD000001` 实测 HTTP 200（3.26s）返回 `accession: 'PXD000001'` 与项目描述 JSON（wire 469）——这两类 EBI 服务结构清晰但响应时间波动较大（实测 3–4.6s 级别），客户端超时不宜设得太极端（5s 超时容易误杀正常慢响应，建议默认 30s 并限制小请求量）。本轮保持连接器聚焦在测序元数据、空间 STAC 与文献 DOI 6 个最核心接口，MetaboLights/PRIDE 作为后续代谢/蛋白组公共挖掘连接器扩展候选（遵循同一 HTTP 严格解析契约）。
- **PubChem 与化学物质标识**：PubChem PUG REST 实测（wire 469）对 CID 2244（阿司匹林）返回 HTTP 200 与正确分子式 `C9H8O4`，并带有特征性节流响应头 **`X-Throttling-Control: Request Count status: Green (0%), Request Time status: Green (0%), Service status: Green (30%)`**——不同服务限流协议差异很大（PubChem 不用 `Retry-After` 而用 Green/Yellow/Red 百分比状态自报负载），本实现 `parse_rate_limit_headers` 专门内置了对 `x-throttling-control` 的百分比与服务状态标签解析器。
#### 3.7.3 文献元数据与文献雪球挖掘（OpenAlex、Crossref、PubMed 等）

- **两大开放文献元数据 API 定位差异**：
  - **OpenAlex**（`https://api.openalex.org`）：开放学术图谱，覆盖 works（论文）、authors、institutions、sources、concepts/topics 实体及引文关系（`cited_by_api_url` 前向被引列表入口、`referenced_works` 后向参考文献 OpenAlex ID 列表）；元数据主体 **CC0 许可**（摘要由 `abstract_inverted_index` 倒排索引重建，倒排索引本身 CC0 但原文摘要版权仍建议留意，连接器 `redistribution_policy` 已注明）；游标分页使用 `cursor=*` 起步、每页响应 `meta.next_cursor` 取下一页（游标值本身必须原样回传，下一页游标为空即结束）。
    **2026-12-19 实测最重要的商业政策变化（wire 469）**：OpenAlex 响应头出现了美元计价的双轨预算限流头——`X-RateLimit-Limit: 1000`、`X-RateLimit-Limit-USD: 0.1`、`X-RateLimit-Cost-USD: 0.0001`、`X-RateLimit-Remaining: 993`、`X-RateLimit-Remaining-USD: 0.0993`，body `meta.notice` 明确写道：**无 API key 的请求与同网络 IP 共享每日 $0.10 的免费预算（“shares one free daily budget ($0.10) with everyone on your network's IP address”），获取免费 key 可拥有独立的 $1/天预算**！这对公共数据挖掘设计影响巨大：在高校/公司共享 NAT 出口下，即使你自己只发了 10 个请求，也可能因为同网段其他用户把 $0.10 美元预算耗尽而收到配额耗尽错误（OpenAlex 返回带配额说明的 403/429）——本实现专门处理这一点：`parse_rate_limit_headers` 检测 `-usd` 字段标 `budget_dual_track=True`，`classify_403` 在 body 未写 quota 时也会检查 `x-ratelimit-remaining-usd <= 0` 判为 `UPSTREAM_QUOTA_EXHAUSTED`（而非误判为 API key 无效），连接器 `credential_env_vars` 支持从环境变量读取用户自有 `OPENALEX_API_KEY`（绝不硬编码 key，日志/URL 显示时 key 自动 `REDACTED`）。同时 OpenAlex 连接器 `preflight` 拒绝无 `search` 也无 `filter` 的无界全库拉取（`OPENALEX_FILTER_OR_SEARCH_REQUIRED`），`per_page` 限制在 `1..200`。
  
  - **Crossref REST API**（`https://api.crossref.org`）：DOI 注册机构官方元数据（出版商 deposited 元数据），`message.total-results` 实测达 `1.9 亿+` 量级（`total-results: 190078628`，wire 469），`x-rate-limit-limit: 1`、`x-rate-limit-interval: 1s`（实测 2.28s 返回 1 条记录）指示其按 interval 配额管理速率（Crossref 还有公共 polite pool 惯例：建议带联系邮箱 `mailto` 参数——但**严禁为了进 polite pool 编造邮箱**！本实现连接器 `credential_env_vars` 与查询参数均不硬编码邮箱，缺省走标准公开池并严格遵守返回的 `x-rate-limit-*` 与 `Retry-After` 退避）；分页采用 cursor（`cursor=*` → `message.next-cursor`），`rows` 限制在 `1..100`（远小于服务端硬上限以控制响应体大小与超时）。摘要字段部分出版商受版权保护，连接器政策注明不可批量再发布摘要。
- **文献雪球挖掘（Citation Snowballing）与系统综述证据管理**：
  1. **种子文献 → 双向滚雪球**：给定一组种子 DOI（例如上述抽平争论 McMurdie 2014 与 Schloss 2024、DA 方法比较 Nearing 2022），后向雪球读取 `referenced_works`（OpenAlex 内部 `W...` ID 集合，需批量转成外部可引用 DOI 时注意部分内部 ID 对应文献无 DOI 或跨库映射缺失），前向雪球按 `cited_by_api_url` 分页拉取施引文献。每轮雪球必须设定 `max_rounds` 与 `max_items` 显式预算——引文网络在 3–4 轮后会指数膨胀到几十万篇，不设预算必然 OOM 或触发配额封禁；达到预算停止时**必须输出 `PARTIAL_TRUNCATED` 标记与截断原因**（本实现分页器统一执行），不能让用户误以为拿到的是完整文献全集。
  2. **DOI 规范化去重**：Crossref 与 OpenAlex 返回的 DOI 格式常不一致（OpenAlex 返回带 `https://doi.org/` 前缀的完整 URL 形式（后缀为 `10.xxxx/...`），Crossref 返回裸 `10.xxxx/...` 或带 `doi:` 前缀）——跨库合并前必须统一规范化：去除 `https://doi.org/`、`http://dx.doi.org/`、`doi:` 前缀、转小写、去首尾空白，并用正则 `^10\.\d{4,9}/\S+$` 校验语法（本实现 `local_sources.py` 手填 DOI 正是用此正则校验 `doi_syntax_valid`，非法时给 `INVALID_DOI_SYNTAX_AT_RECORD_<n>` 警告而非崩溃）。
  3. **预印本与正式发表版本去重、撤稿追踪**：bioRxiv/medRxiv 预印本 DOI（`10.1101/...`）与期刊正式版 DOI 是同一研究的两个版本——文献计量时直接当两篇独立论文计入会夸大证据数量；优先链接预印本 DOI 到正式发表 DOI 关系（Crossref `relation` 中的 `is-preprint-of`/`has-preprint` 字段或标题+作者+年份匹配，并标记关系来源）。撤稿文献（Retracted publications）必须显式标记并默认从正面证据中排除——可用 Crossref `update-to`/`update-type`（`retraction`）关系或 PubMed 撤稿状态字段识别，并在本地治理层通过 `catalog_store.add_tombstone` 打撤回墓碑联动下游 `SOURCE_WITHDRAWN_TOMBSTONE` 政策阻断——**这样一旦上游文献/数据集被撤稿，本系统能自动算出哪些历史分析报告受影响**！
  4. **检索透明度（PRISMA/PRISMA-S 思想）**：公共文献挖掘输出应记录检索日期、检索数据库与版本端点、完整规范化查询参数、命中总数（如 `total-results`）、实际抓取页数与条目数、去重前后数量、排除原因计数及 `PARTIAL_TRUNCATED` 状态——这些正是本实现 `source-snapshot-v1`（含 `query_canonical_sha256`、`request`、`pagination`、`item_count`、`duplicate_primary_keys`、`partial_truncated`、`items_sha256`）与 `public.literature_corpus_mining`（`planned`）配方目标的设计来源。
#### 3.7.4 2 个本地导入适配器与手填来源的诚实标记

公共数据下载现实中大量发生在浏览器手动点击下载（机构登录、大文件 HTTP 直链断点续传、手动下载补充材料 zip 后解压到本地文件夹）——没有 API 请求日志可以证明“这堆文件是从哪篇论文的哪个 URL 下载的”。对此本系统实现 2 个本地适配器（注意：**已实现且可调用**，区别于 `planned` 的 `public.*` 原子预设）：
| 适配器 ID | 输入与能力 | provenance 诚实标记与安全细节 |
|---|---|---|
| `source.local_dropzone` | 传入本地目录 `directory`（可选 `role_map` 指定文件角色、`recursive` 是否递归、`modality`、`classification`、`redistribution_policy`、`license_spdx`），调用 `build_file_manifest` 生成完整哈希清单 | 跳过所有符号链接并记录 `skipped_symlinks` 路径列表，跳过秘密文件名（`.env` 等）并计数 `skipped_secret_count`（不把秘密哈希或复制进清单）；按后缀推断默认角色（`.fastq.gz/.mzml/.pod5` 等 → `raw`，`.csv/.xlsx/.parquet` → `metadata`，`.qza/.qzv` → `reference`，`.json/.yaml/.txt` → `manifest`，其余 `other`，可被 `role_map` 显式覆盖）；目录为空或无合法文件抛 ValueError；输出过 `dataset-manifest/v1` Schema 的 `manifest` 并带 `files_manifest_sha256` |
| `source.manual_manifest_import` | 传入 `manifest_path`（支持 `.json`（数组或 `{"records": [...]}`）或 CSV（`csv.DictReader` UTF-8 BOM 兼容））或直接 `records` list，以及可选 `base_dir`；每条记录含 `filename`/`local_path`、`source_url`/`url`、`doi`、`expected_sha256`（可选）、`sample_id`、`role` | 若提供本地文件则实算 SHA-256 与大小：用户填写的 `expected_sha256` 与实际文件不符时**直接抛 `ValueError('CHECKSUM_MISMATCH: ...')` 拒绝导入**（防止把损坏/下错的文件贴上个正确标签混过去）；每条记录固定写入 **`provenance_origin = 'user_reported_manual_download'`** 与 **`api_verified = False`**（手填来源 URL 绝不冒充已由 API 自动核验过！），来源 URL 经 `redact_url` 脱敏（去掉 SAS/api_key），DOI 语法经正则校验给 `doi_syntax_valid`；区分两种核验状态：`local_hash_verified_source_url_user_reported`（本地文件哈希已核对，但来源 URL 仍是用户手报）与 `user_reported_only_no_local_file`（本地文件不存在且也没来源定位时给 `NO_SOURCE_LOCATOR_AT_RECORD_n` 警告） |

这两个适配器共同构成公共挖掘的“人工下载→证据固化”桥梁：研究员手动下载完公共数据后，系统不盲信其口头描述，而是固化本地内容哈希、标记“来源 URL 为用户手报未经 API 验证”，并生成可被 `catalog_store`、政策引擎与下游预设消费的标准 `dataset-manifest-v1`。

## 4. 公共 API 只读实测记录与跨时间复核

本章所有实测行均直接取自本会话事件日志 `wire.jsonl` 中的真实工具调用输出块（文件副本 `/tmp/real_api_probe_transcripts.txt` 按 `wire line N` 标记每个输出块）。生成脚本按行号读取 `wire.jsonl` 中该 `context.append_loop_event` 记录的真实 `timestamp`（Unix 毫秒）转成 UTC ISO 时间字符串，并**断言第 4.1 节每一行的时间戳都在 `2026-12-19`（UTC）日期内**——确保不把次日复测混进 12-19 基线表。所有请求均为小 `limit`/`rows` 只读查询，请求头仅带学术审计 User-Agent，未发送任何私密数据或凭证。

### 4.1 2026-12-19 公共 API 只读实测大表（39 个真实观测点，按 UTC 时间升序）

| UTC 时间（自 wire timestamp 换算） | 溯源位置 | 目标与请求摘要 | 观测结果分类 | 原始输出行摘录（原文截取） | 暴露的卡点与本系统设计响应 |
|---|---|---|---|---|---|
| 2026-12-19 03:40:48Z | wire `469` | OpenAlex `GET /works?per_page=1&select=id,doi`（无 API key） | 200 正常 JSON，但带美元双轨限流预算 | OpenAlex: HTTP 200 1.03s headers={'Content-Type': 'application/json', 'X-RateLimit-Cost-USD': '0.0001', 'X-RateLimit-Credits-Used': '1', 'X-RateLimit-Limit': '1000', 'X-RateLimit-Limit-USD': '0.1', 'X-RateLimit-Onetime-Remaining': '0', 'X-RateLimit-Prepaid-Remaining-USD': '0', 'X-RateLimit-Remaining': '993', 'X-RateLimit-Remaini | 无 key 与网络出口 IP 共享每日 $0.10 预算（`Remaining-USD` 0.0993）→ 限流头解析支持 `-usd` 预算轨，403 分类判 `UPSTREAM_QUOTA_EXHAUSTED` 不误判认证；支持环境变量读自有 key 并脱敏 |
| 2026-12-19 03:40:48Z | wire `469` | Crossref `GET /works?rows=1&select=DOI,title` | 200 正常 JSON，1.9 亿级 total-results | Crossref: HTTP 200 2.28s headers={'Content-Type': 'application/json', 'x-rate-limit-limit': '1', 'x-rate-limit-interval': '1s'} body=b'{"status":"ok","message-type":"work-list","message-version":"1.0.0","message":{"facets":{},"total-results":190078628,"items":[{"DOI":"10.15760\\/etd.6294","title":["A study of the n' | `x-rate-limit-limit: 1`、`x-rate-limit-interval: 1s` → 解析连字符限流族并尊重间隔；无 key 礼貌限速，不编造 mailto 邮箱 |
| 2026-12-19 03:40:48Z | wire `469` | NCBI ESearch `db=sra&term=SRR000001&retmode=json` | 200，`idlist=['8']` 为内部数值 UID | NCBI_ESearch: HTTP 200 0.75s headers={'Content-Type': 'application/json; charset=UTF-8', 'X-Ratelimit-Limit': '3', 'X-Ratelimit-Remaining': '2'} body=b'{"header":{"type":"esearch","version":"0.3"},"esearchresult":{"count":"1","retmax":"1","retstart":"0","idlist":["8"],"translationset":[],"translationstack":[{"term":"SRR000001[Al | SRA accession `SRR000001` 映射成 Entrez 内部 UID `'8'` → 必须经 history/ESummary 提取真实 accession；限流 `3/s`（`Remaining: 2`） |
| 2026-12-19 03:40:48Z | wire `469` | ENA Portal `/search?result=read_run&query=run_accession="SRR000001"` | 200 正常 JSON 数组，一次返回三级 accession | ENA_Portal: HTTP 200 1.66s headers={'Content-Type': 'application/json', 'X-Content-Type-Options': 'nosniff'} body=b'[\n{"run_accession":"SRR000001","sample_accession":"SAMN00001583","study_accession":"PRJNA33627"}\n]\n' | 返回 `run_accession=SRR000001, sample_accession=SAMN00001583, study_accession=PRJNA33627` → 跨库 ID 桥天然可用，`read_run` 为正确 result 类型 |
| 2026-12-19 03:40:48Z | wire `469` | GBIF `/v1/occurrence/search?limit=1` | 200，`count=3,921,353,741`，`endOfRecords=false` | GBIF: HTTP 200 1.05s headers={'X-Content-Type-Options': 'nosniff', 'Content-Type': 'application/json'} body=b'{"offset":0,"limit":1,"endOfRecords":false,"count":3921353741,"results":[{"key":182368733,"datasetKey":"857aa892-f762-11e1-a439-00145eb45e9a","publishingOrgKey":"6bcc0290-6e76-11db' | offset 分页总量近 40 亿条 → 深翻页必撞服务端 offset 硬上限，必须设预算与替代下载路径 |
| 2026-12-19 03:40:48Z | wire `469` | GBIF `/v1/occurrence/search?offset=100000&limit=2` | **HTTP 400** `text/plain` 报错 | GBIF_cap: HTTPError 400 headers={'X-Content-Type-Options': 'nosniff', 'Content-Type': 'text/plain'} body=b'Max offset of 100001 exceeded: 100000 + 2' | 原文 `Max offset of 100001 exceeded: 100000 + 2` → 服务端硬上限确为 100001；`paginate_offset_cap` 强制 `max_offset_cap <= 100000` 并返回 `OFFSET_CAP_REACHED_USE_DOWNLOAD_API` + `PARTIAL_TRUNCATED` + 建议 `async_download_with_doi` |
| 2026-12-19 03:40:48Z | wire `469` | PubChem PUG REST CID 2244 分子式查询 | 200 正常 JSON，自报节流状态头 | PubChem: HTTP 200 1.32s headers={'X-Throttling-Control': 'Request Count status: Green (0%), Request Time status: Green (0%), Service status: Green (30%)', 'Content-Type': 'application/json'} body=b'{\n  "PropertyTable": {\n    "Properties": [\n      {\n        "CID": 2244,\n        "MolecularFormula": "C9H8O4"\n      }\n    ]\n  | `X-Throttling-Control: ... Green (0%) ... Service status: Green (30%)` → 专门解析 `x-throttling-control` 百分比与状态标签 |
| 2026-12-19 03:40:48Z | wire `469` | MGnify `GET /api/v1/studies?page[size]=1`（v1 路径） | **ERROR `TimeoutError`** 读超时 | MGnify: ERROR TimeoutError: The read operation timed out | v1 API 在本网络下读超时不可依赖 → 转向实测 v2 端点；超时纳入有界退避重试（`NETWORK_ERROR_EXHAUSTED`） |
| 2026-12-19 03:40:48Z | wire `469` | MetaboLights `GET /metabolights/ws/studies/MTBLS1` | 200 正常 JSON（4.57s 较慢） | MetaboLights: HTTP 200 4.57s headers={'Content-Type': 'application/json'} body=b'{"mtblsStudy": {"studyStatus": "Public", "curationRequest": "MANUAL_CURATION", "modifiedTime": "2026-10-28T14:33:01.389899", "statusUpdateTime": "2024-05-28T11:03:22.407036", "read' | `mtblsStudy.studyStatus='Public'` 结构清晰；响应耗时长（4.57s）→ 超时设合理余量（默认 30s）不要 5s 一刀切误杀 |
| 2026-12-19 03:40:48Z | wire `469` | Metabolomics Workbench `study_id/ST000001/summary` | **HTTP 200 `application/json` 但 body `b'[]'`** | MW: HTTP 200 2.92s headers={'Content-Type': 'application/json'} body=b'[]' | HTTP 200 空数组伪成功 → 不能把 `[]` 当作研究元数据返回成功；`parse_json_strict` 顶层类型与业务非空检查 + MW 异常分类器 |
| 2026-12-19 03:40:48Z | wire `469` | PRIDE Archive `ws/archive/v2/projects/PXD000001` | 200 正常 JSON（3.26s） | PRIDE: HTTP 200 3.26s headers={'Content-Type': 'application/json;charset=UTF-8', 'X-Content-Type-Options': 'nosniff'} body=b'{\n  "accession" : "PXD000001",\n  "title" : "TMT spikes -  Using R and Bioconductor for proteomics data analysis",\n  "additionalAttributes" : [ ],\n  "projectDescription" : "Expected' | `accession='PXD000001'` 与项目标题正常返回，带 `X-Content-Type-Options: nosniff`；响应 3s 级需合理超时 |
| 2026-12-19 03:40:48Z | wire `469` | Copernicus Data Space STAC `/v1/collections` | 200 正常 GeoJSON Collection 列表 | CDSE_STAC: HTTP 200 1.13s headers={'Content-Type': 'application/json'} body=b'{"collections":[{"id":"ccm-atmospheric-ch4-hr","type":"Collection","links":[{"rel":"items","type":"application/geo+json","href":"https://stac.dataspace.copernicus.eu/v1/collections' | `collections` 列表结构正常 → 纳入 STAC 连接器 `allowed_hosts` 白名单 |
| 2026-12-19 03:40:48Z | wire `469` | NASA CMR `search/collections.json?keyword=MODIS&page_size=1` | 200 `application/json`，feed/entry 结构 | CMR: HTTP 200 0.89s headers={'Content-Type': 'application/json;charset=utf-8', 'x-content-type-options': 'nosniff'} body=b'{"feed":{"updated":"2026-12-19T03:40:46.299Z","id":"https://cmr.earthdata.nasa.gov:443/search/collections.json?keyword=MODIS&page_size=1","title":"ECHO dataset metadata","entry":[{' | CMR 是 **feed/entry** 非 GeoJSON `features` 结构且带内部 `cmr.earthdata.nasa.gov:443` 自链接 host → CMR 不在 STAC `/search` POST 通用 FeatureCollection 假设立场（如开放 CMR 需单独 feed 解析器，不能硬塞进 STAC FeatureCollection 校验） |
| 2026-12-19 03:40:48Z | wire `469` | Planetary Computer STAC `/api/stac/v1/collections` | 200 正常集合列表（1.29s） | PC_STAC: HTTP 200 1.29s headers={'Content-Type': 'application/json; charset=utf-8', 'x-content-type-options': 'nosniff'} body=b'{"collections":[{"id":"3dep-lidar-classification","type":"Collection","links":[{"rel":"items","type":"application/geo+json","href":"https://planetarycomputer.microsoft.com/api/stac' | `3dep-lidar-classification` 等集合正常列出 → 纳入 STAC 白名单主机 |
| 2026-12-19 03:41:26Z | wire `476` | MW `study_id/ST000001` 其他输出项探测 | **HTTP 200 但 body 为 HTML 错误文本** | MW_ST000001: HTTP 200 1.28s Content-Length=None body=b"This output item does not exist<br> Chose from: 'available','summary','factors','allfactors','analysis','metabolites','number_of_metabolites','data','mwtab','source','species','disease','datatable','untarg_studies','untarg_factors','untarg_data','lion','metaboanalyst','named | `This output item does not exist<br> Chose from: 'available','summary',...` → `parse_json_strict` 开头 `<`/文本 HTML 检测抛 `UPSTREAM_HTML_BODY`（alias `HTTP200_HTML_ERROR_BODY`） |
| 2026-12-19 03:41:26Z | wire `476` | MW 未知输出项探测 | **HTTP 200 HTML 错误文本** | MW_unknown: HTTP 200 1.67s Content-Length=None body=b"This output item does not exist<br> Chose from: 'available','summary','factors','allfactors','analysis','metabolites','number_of_metabolites','data','mwtab','source','species','disease','datatable','untarg_studies','untarg_factors','untarg_data','lion','metaboanalyst','named_ | 再次证实 200 状态码不可信；连接器测试用 FakeTransport 重放此类真实 body 验证拒绝 |
| 2026-12-19 03:41:26Z | wire `476` | MGnify v1 study detail 端点探测 | **ERROR `TimeoutError`** | MGnify_detail: ERROR TimeoutError: The read operation timed out | v1 detail 同样超时 → 进一步确认 v1 路径不可用，锁定 v2 路径探测 |
| 2026-12-19 03:41:26Z | wire `476` | GEE 公共 STAC 静态 `catalog.json` | 200 JSON 静态目录（`Content-Length=26235`） | GEE_STAC_catalog: HTTP 200 0.92s Content-Length=26235 body=b'{\n  "description": "The [Earth Engine](https://earthengine.google.com/) Public Data Catalog.\\n\\nSee also:\\n\\n- [HTML version of the catalog](https://developers.google.com/earth-engine/datasets/catalog)\\n- [STAC Browser version](https://radiantearth.github.io/stac | GEE Earth Engine Public Data Catalog 为静态 STAC JSON 目录（带 markdown 链接描述），**无 `POST /search`** → 连接器对 `storage.googleapis.com` 静态目录抛 `STAC_STATIC_CATALOG_NO_SEARCH` |
| 2026-12-19 03:41:50Z | wire `484` | MW `available` 与 `ST000001` 键组合 | 200 `application/json` body `b'[]'` | MW_available_ST000001: HTTP 200 1.19s ctype=application/json body=b'[]' | 同一 `ST000001` 在部分 item 组合下返回 `[]` → 空数组须结合具体 item/键类型解释，不当作有效研究对象 |
| 2026-12-19 03:41:50Z | wire `484` | MW `summary` 与 `PR000001` 键组合 | 200 `application/json` body `b'[]'` | MW_summary_PR000001: HTTP 200 1.54s ctype=application/json body=b'[]' | `PR` project 键与 `ST` study 键在端点间存在键空间歧义 → 这是未将 MW 直接上线为第 7 个在线连接器的核心审慎理由 |
| 2026-12-19 03:41:50Z | wire `484` | MGnify API v1 root 目录请求 | **ERROR `TimeoutError`** | MGnify_root: ERROR TimeoutError: The read operation timed out | v1 root 也超时 → 三次独立确认 v1 根/详情路径在本网络不可用 |
| 2026-12-19 03:42:26Z | wire `515` | MGnify **v2** study detail（`MGYS00010397`） | 200 `application/json`（1.86s） | MGnify_v2_detail: HTTP 200 1.86s ctype=application/json; charset=utf-8 body=b'{"features": {"has_prev6_analyses": false, "has_v6_analyses": true, "experiment_types": ["AMPLI"], "pipeline_versions": ["V6"]}, "accession": "MGYS00010397", "ena_accessions": ["PRJNA479721", "SRP152093"], "title": "Autonomous Reef Monitoring Structure | v2 detail 成功且 `features.pipeline_versions=['V6']` 并含 `ena_accessions` 桥接字段 → v2 端点可靠，替代 v1 |
| 2026-12-19 03:42:26Z | wire `515` | MGnify **v2** studies list | 200 `application/json`（4.14s）`{count, items}` | MGnify_v2_list: HTTP 200 4.14s ctype=application/json; charset=utf-8 body=b'{"count": 5834, "items": [{"features": {"has_prev6_analyses": false, "has_v6_analyses": false, "experiment_types": [], "pipeline_versions": []}, "accession": "MGYS00010701", "ena_accessions": ["PRJEB132046"], "title": "Metagenome assembly of PRJNA1047964 | `count: 5834, items: [...]`（**非 v1 `data` 分页结构**），且第 1 个 item `features.pipeline_versions: []` 为空数组、`experiment_types: []` → 分页器专门实现 `paginate_page_count_items` 按 `count` 校验完整性，调用方不假定每项必有 `V6` |
| 2026-12-19 03:42:26Z | wire `515` | MW JSON 后缀形式请求 | 200 `application/json` body `b''` | MW_json_suffix: HTTP 200 1.20s ctype=application/json body=b'' | 空体再观测 → `UPSTREAM_EMPTY_BODY`（`alias=HTTP200_EMPTY_BODY`） |
| 2026-12-19 03:42:33Z | wire `523` | MW `ST001179` 特定 item 探测 | 200 `application/json` 长度为 **0** 的 `b''` | ST001179 200 1.24s application/json 0 b'' | `Content-Length` 缺省或 0 但状态 200 → 严格按 `len(body)==0` 判 `UPSTREAM_EMPTY_BODY`，不信状态码 |
| 2026-12-19 03:42:33Z | wire `523` | MW `ST000001` 特定 item 探测 | 200 `application/json` 空 `b''` | ST000001 200 1.17s application/json 0 b'' | 不同研究号均复现空 body → 稳定复现的协议异常 |
| 2026-12-19 03:42:39Z | wire `530` | MW `summary` 输出项重测 | 200 `application/json` body `b'[]'` | summary 200 application/json b'[]' | 稳定复现 `[]` 空数组 |
| 2026-12-19 03:42:39Z | wire `530` | MW `mwtab` 输出项重测 | **200 `application/json` body `b'[\n'`（未闭合 JSON！）** | mwtab 200 application/json b'[\n' | 2 字节未闭合数组开头 → `json.loads` 失败且 `truncated_suspected=True`（`UPSTREAM_INVALID_JSON`），绝不吞成空列表 |
| 2026-12-19 03:42:46Z | wire `538` | MW `summary/txt` 文本格式请求 | 200 `text/plain` 空 `b''` | summary/txt 200 text/plain;charset=UTF-8 b'' | 文本格式同样返回 200 空体 → 非 JSON 格式也不能豁免空体检查 |
| 2026-12-19 03:42:46Z | wire `538` | MW `mwtab/txt` 文本格式请求 | 200 `text/plain` 空 `b''` | mwtab/txt 200 text/plain;charset=UTF-8 b'' | 同上，200 伪成功跨内容类型普遍存在 |
| 2026-12-19 03:42:55Z | wire `545` | MW 流式读取长度测量（`read_len`） | 200 chunked `application/json`，`read_len=2, tail=b'[]'` | summary 200 {'Connection': 'close', 'Transfer-Encoding': 'chunked', 'Content-Type': 'application/json'} read_len= 2 tail= b'[]' | 流式完整读确认真实字节就是 2 字节 `[]` 而非读取截断 → 排除我方读取器提前中断嫌疑 |
| 2026-12-19 03:42:55Z | wire `545` | MW `summary/txt` 流式读取长度 | 200 **`Content-Length: 0`**，`read_len=0` | summary/txt 200 {'Content-Length': '0', 'Connection': 'close', 'Content-Type': 'text/plain;charset=UTF-8'} read_len= 0 tail= b'' | 明确 `Content-Length: 0` → 上游确实发了 0 字节响应体 |
| 2026-12-19 03:42:55Z | wire `545` | MW `mwtab` 流式读取长度 | 200 chunked `application/json`，`read_len=2, tail=b'[\n'` | mwtab 200 {'Connection': 'close', 'Transfer-Encoding': 'chunked', 'Content-Type': 'application/json'} read_len= 2 tail= b'[\n' | 流式完整读确认上游确实只发了 2 字节未闭合 `[<br>` → 铁证级 HTTP 200 异常体证据 |
| 2026-12-19 04:25:43Z | wire `579` | Planetary Computer STAC `/search` 初始查询 | 200 但 `features=0, numberMatched=None, numberReturned=0` | PC_STAC_search: 200 features= 0 numberMatched= None numberReturned= 0 next_sample= [] | `numberMatched=None` 部分服务不返回 matched 计数 → 分页器不能只依赖 `numberMatched` 判断完整性，优先看 `links[rel=next]` 与游标 |
| 2026-12-19 04:25:43Z | wire `579` | Element84 Earth Search `/collections` | 200 GeoJSON 集合列表 | Element84_collections 200 application/json; charset=utf-8 300 b'{"collections":[{"type":"Collection","id":"sentinel-2-pre-c1-l2a","title":"Sentinel-2 Pre-Collection 1 Level-2A ","description":"Sentinel-2 Pre-Collection 1 Lev' | 集合返回 `sentinel-2-pre-c1-l2a` 等多个集合 → STAC 集合 ID 命名依服务而异 |
| 2026-12-19 04:25:43Z | wire `579` | MW 键空间错误用法（`PR` 键配错输入项） | **HTTP 200 `text/html` `This input item does not exist...`** | MW_PR_key 200 text/html; charset=UTF-8 149 b"This input item does not exist<br> Chose from: 'study_id','analysis_id','study_title','institute','last_name','metabolite_id','kegg_id','refmet_name'" | 报错文案从 `output item` 变成 `input item` 并列出 `'study_id','analysis_id',...` 合法输入键 → MW 把输入参数校验失败也用 HTTP 200 HTML 返回 |
| 2026-12-19 04:25:59Z | wire `594` | PC 含 `sentinel-2` 集合 ID 筛选 | PC 列表中为 `['sentinel-2-l2a']` | PC s2 collections: ['sentinel-2-l2a'] | 确认 PC 的集合 ID 命名集合 |
| 2026-12-19 04:25:59Z | wire `594` | E84 含 `sentinel-2` 集合 ID 筛选 | E84 列出 `['sentinel-2-pre-c1-l2a', 'sentinel-2-l2a', 'sentinel-2-l1c', 'sentinel-2-c1-l2a']` | E84 s2 collections: ['sentinel-2-pre-c1-l2a', 'sentinel-2-l2a', 'sentinel-2-l1c', 'sentinel-2-c1-l2a'] | E84 同时有多个 Sentinel-2 L2A 集合（含 pre-c1 与 c1）→ 用户用错 collection ID 会查 0 条或查错年代数据 |
| 2026-12-19 04:25:59Z | wire `594` | STAC `POST /search` 裸日期区间最小请求（PC） | **HTTPError 400 Bad Request** | PC_search_min HTTPError HTTP Error 400: Bad Request | PC 拒绝非完整 RFC3339 datetime 区间 → preflight 预检抛 `STAC_BARE_DATE_INTERVAL_REJECTED`（在发请求前阻断） |
| 2026-12-19 04:25:59Z | wire `594` | STAC `POST /search` 最小请求与 `next` 链接（E84） | 200，`matched=8, returned=2`，`next` 为 `method='POST'`、`merge=False` | E84_search_min n= 2 matched= 8 returned= 2 conforms_links_present= True next= [{'rel': 'next', 'method': 'POST', 'href': 'https://earth-search.aws.element84.com/v1/search', 'merge': False, 'body_sample': {'limit': 2, 'next': '2023-06-04T19:22:20.267000Z,S2A_10TEP_20230604_0_L2A,sentinel-2-l2a'}}] | `body` 内含游标键名 **`next`**（值为带逗号复合游标串）→ `paginate_stac_next` 原样保留 `next` 键与 `merge=False` 语义，绝不重命名为 `cursor` |

### 4.2 2026-12-20 跨日复核、上游契约修正与最新健康冒烟

次日对 12-19 结论做独立复核时发现 **1 处上游参数问题并完成了代码级根因修正**（不是把测试改松，而是修正连接器错误参数假设）：
| UTC 时间 | 溯源 | 复核项 | 原始观测 | 处置与验证结果 |
|---|---|---|---|---|
| 2026-12-20 02:25:52Z | wire `3913` | ENA Portal 查询使用 `result=run`（旧默认） | `ENA orig HTTP 400 body: {"message":"Result run is invalid.\nSupported types are analysis,assembly,coding,noncoding,sequence,read_experiment,read_run,sample,analysis_study,read_study,study,taxon,tls_set,tsa_set,wgs_set"}` | ENA 官方返回 400 并列出全部合法 `result` 类型白名单（含 `read_run` 而非 `run`）。根因：旧代码默认 `result='run'` 已不被 ENA Portal 当前部署接受。修正：`connectors_impl.py` 默认改为 **`result='read_run'`** 并设置与官方一致的支持类型白名单，非法 `result='run'` 在本地预检即抛 `ENA_INVALID_RESULT_KIND`；修正后技能 40 测试全过且下方 live 冒烟 ENA 200 成功 |
| 2026-12-20 02:25:52Z | wire `3913` | STAC 集合名与响应结构复核（`sentinel-2-l2a`/`sentinel-2-c1-l2a`/`landsat-c2-l2`） | `STAC sentinel-2-l2a features: 2 matched: None links rels: ['next', 'root']` 等 3 行（三个集合各返回 `features: 2`、`links rels: ['next', 'root']`） | 确认 E84 三个常用集合 ID 均有效且分页走 `links`（`next` link 存在） |

说明：`CMR` 在 4.1 表中展示为 `feed/entry` 结构——因此本实现 `source.stac.search` 虽在 `allowed_hosts` 预留了 `cmr.earthdata.nasa.gov` 主机名白名单，但通用分页请求体仍按 STAC API `FeatureCollection.features` 校验，若调用方用该端点取 CMR 专有 `/search/collections.json` 非 FeatureCollection 响应，会被 `UPSTREAM_SCHEMA_MISMATCH` 诚实拦截而非把结构错配当成功（SPEC 第 5 节如实给出 `validate_stac` 的 `features` 校验规则）。

**最新一次 `live_smoke_connectors.py` 在线只读冒烟结果**（脚本路径 `preset-runner/scripts/live_smoke_connectors.py`，输出文件 `preset-runner/outputs/goal_verification/upstream_health.json`，生成 UTC 时间见下；该脚本固定对 6 个连接器各发 `max_pages=1, max_items=2` 的极小只读探测，第三方限流/宕机记为 `degraded` 且脚本自身退出码恒为 0，绝不把上游临时故障传导成离线测试失败）：
- 报告生成时间：`2026-12-20 02:26:46Z`（UTC）；`mode = explicit_online_read_only_small_metadata_queries`；`n_connectors = 6`；`all_adapters_ok = True`；`summary_counts = {"ok": 6, "degraded": 0, "error": 0}`；总耗时 `1.936s`（6 线程并发探测）。
| 连接器 ID | `upstream_status` | `adapter_ok`（无意外适配器异常） | 返回 item 数 | `partial_truncated`（因探测限 2 条属预期截断） | 延迟 | 错误摘要（degraded 原因如实记录） |
|---|---|---|---|---|---|---|
| `source.crossref.works` | `ok` | True | 2 | True | 1.042s | — |
| `source.ena.metadata` | `ok` | True | 2 | True | 0.957s | — |
| `source.mgnify.v2_catalog` | `ok` | True | 2 | True | 1.934s | — |
| `source.ncbi_sra.metadata` | `ok` | True | 2 | True | 1.334s | — |
| `source.openalex.works` | `ok` | True | 2 | True | 1.718s | — |
| `source.stac.search` | `ok` | True | 2 | True | 0.751s | — |

解读：`partial_truncated=True` 是 `live_smoke_connectors.py` 刻意把 `max_items=2` 限制导致的预期分页预算截断（小探测只取 2 条元数据避免抓大数据集），不是数据损坏；`upstream_status='ok'` 表示端点可达且返回了非空合法元数据；若第三方返回空数组或抛出已分类 `ConnectorError`（如 403 配额耗尽、429 限流耗尽），脚本记录 `upstream_status='degraded'` 与 `error_summary` 并仍令 `adapter_ok=True`（因为适配器按契约正确处理了上游错误，未发生未捕获异常）。

## 5. QIIME 2 2026.10 默认扩增子契约、SILVA 144 GPG/sklearn 规范与基准核对

扩增子数据分析是本项目唯一默认采用**官方 QIIME 2 2026.10 原生 `.qza/.qzv` + provenance** 全链路的领域（`default_flow: qiime2-2026.10`）。本章给出经本机 `--help` 缓存（42 个 action/tool 条目）与真机运行双重核验的契约规范，不依赖过时的 QIIME 教程。

### 5.1 发行版命名时间线与 `qiime info` 实测真相

- **三条改名/重组时间线（AlterLab `version_notes.md` 准确总结 + 本机实测交叉验证）**：
  1. **2026.1**：QIIME 2 核心 Python 框架包名由 `qiime2` 改名为 **`rachis`**，但用户调用的命令行可执行文件**仍然叫 `qiime`**（`qiime feature-table ...` 不变）；与此同时 `feature-table` 的旧 visualizer `summarize` 改名为私有 `_summarize`，原 `summarize_plus` 改为公开的 **`summarize`**（AlterLab `version_notes.md:14`、L23 及 `pipeline_steps.md:85` 对此解释完全准确）。因此网上旧文档说“`qiime2` 框架导包”与 2026 年新代码 `import rachis`（框架 API）并存——写 QIIME Python 内部 helper（如读取 `ANCOMBC2SliceMapping`）时要用当前环境真实可 `import` 的模块名并经实机测试（本实现 `qiime_helpers/read_artifacts.py` 在 QIIME 前缀 Python 下实测通过）。
  2. **2026.4**：发行版名称由 **`amplicon`** 改名为 **`qiime2`**（所以 GPTomics `qiime2_16s.sh:11` 与 AlterLab `installation.md` 提到的“amplicon 发行版”概念在 2026.10 对应 **`qiime2` 发行版**），conda 环境 YAML 文件名变为 **`rachis-qiime2-<platform>-conda.yml`**（官方仓库路径 `qiime2/distributions/.../2026.10/qiime2/released/rachis-qiime2-linux-64-conda.yml`），YAML 内部顶层元包 conda 名为 **`qiime2=2026.10.0`**（框架包 `rachis=2026.10.1`、CLI 包 `rachis-cli=2026.10.0`）。
  3. **CLI 框架版本字段**：本机 `qiime info` 实测输出只有 `rachis release`、`rachis version`、`rachis-cli version`，**没有 `q2cli version` 这一行**——任何断言 `q2cli version` 必须存在的版本检查脚本在 QIIME 2026.10 上都会 100% 误报不兼容（下文 K-Dense 脚本即犯此错）。
- **本机 `qiime info` 完整 stdout（`[E2-真机实跑]`，来自缓存 `qiime_cli_contract.json.qiime_info_stdout`）**：
```text
System versions
Python version: 3.12.16
Parsl version: 2026.2.23
rachis release: 2026.10
rachis version: 2026.10.1
rachis-cli version: 2026.10.0

Installed plugins
alignment: 2026.10.0
boots: 2026.10.0
composition: 2026.10.0
cutadapt: 2026.10.0
dada2: 2026.10.1
deblur: 2026.10.0
demux: 2026.10.0
diversity: 2026.10.0
diversity-lib: 2026.10.0
emperor: 2026.10.0
fastp: 2026.10.0
feature-classifier: 2026.10.0
feature-table: 2026.10.1
fondue: 2026.10.1
fragment-insertion: 2026.10.0
kmerizer: 2026.10.0
longitudinal: 2026.10.0
metadata: 2026.10.0
phylogeny: 2026.10.0
quality-control: 2026.10.0
quality-filter: 2026.10.0
rescript: 2026.10.1
sample-classifier: 2026.10.0
stats: 2026.10.0
taxa: 2026.10.0
types: 2026.10.0
vizard: 2026.10.0
vsearch: 2026.10.0

Application config directory
/home/honghl/.local/share/tanli-preset-analyst/envs/qiime2-2026.10/var/rachis_cli

Config
Config Source: /home/honghl/.local/share/tanli-preset-analyst/envs/qiime2-2026.10/etc/qiime2_config.toml

Getting help
To find help and learning resources, visit https://qiime2.org.
To get help with configuring and/or understanding rachis parallelization, visit https://use.qiime2.org/en/stable/references/parallel-configuration.html
```

- **插件版本家族一致但 patch 版本混合（为什么不能 `re.fullmatch(r'2026\.10\.\d+')` 还要求所有插件同一 patch 相同）**：本机 `qiime info` 列出的所有官方插件（`cutadapt`、`dada2`、`demux`、`feature-table`、`feature-classifier`、`composition`、`diversity`、`phylogeny`、`taxa`、`quality-control`、`types` 等 28 个插件）版本字符串均以 **`2026.10.`** 开头（发行家族 `2026.10` 一致），但其中 `feature-table`、`dada2`、`fondue`、`rescript` 是 **`2026.10.1`**，其余多数插件是 **`2026.10.0`**——这是官方发行版的正常发布形态（个别插件有 patch 热修而其余保持 `.0`）。因此正确版本门禁是：**检查 `rachis` 核心版本与每个使用到的插件版本都属于目标发行家族前缀 `2026.10`（`startswith('2026.10.')`），并记录每个插件的真实 patch 版本号入报告**，而不是要求所有插件 patch 位完全相同（那会把官方原版环境误判为损坏）。
- **官方环境纯净性证明（`[E2-真机实跑]`）**：前缀路径 `qiime_prefix` 下 `conda-meta/*.json` 包记录数与锁文件 `qiime2-2026.10.lock.json` 完全一致（**724 个包**）；`conda-meta/history` 文件中 `==>` 事务头只有 **1 行**（时间戳 `2026-12-19 16:54:09`，即初始 YAML `micromamba create -f rachis-qiime2-linux-64-conda.yml` 那一次事务），**安装完成后没有任何后续 `conda install` 或 `pip install` 修改该前缀**！本机的其他 Python/R 分析包全部装在独立的 uv venv（Python 3.12）或独立的 `r45-extra` R 4.5 前缀，QIIME 前缀保持官方原样。`preset-runner/scripts/verify_goal.py` 每次运行都重跑 `tanli_preset_runner verify-locks` 做 7 字段逐包比对确认这一事实。
### 5.2 官方默认扩增子链路契约（精确 flag、端口名与语义类型）

下表中的 flag 全部经过 `qiime_cli_contract.json` 缓存的真实 `--help` `all_flags` 验证存在（生成 SPEC 时已自动核对），并由离线扩增子测试真机执行退出码 0：
| 链步骤 | 调用的 QIIME 原生命令 | 真实 `--help` 核验过的 flags（括号布尔为缓存存在性核对） | 契约细节与卡点防护 |
|---|---|---|---|
| 0. 样本配对与输入校验（技能/runner 前置） | 人类输入配对 CSV（`sample_id,forward,reverse`）与 metadata CSV → 生成 **V2 TSV manifest** | V2 TSV 表头 `sample-id\tforward-absolute-filepath\treverse-absolute-filepath` + `#q2:types` 行；不是 V1 的逗号 `sample-id,filename,direction`（AlterLab `import_and_manifest.md:16`、K-Dense `SKILL.md:45` 均正确指出 TSV V2） | 流式核对双端配对 ID、文件存在、Phred+33 质量字符范围、样本名不与 metadata 冲突 |
| 1. 导入 | `qiime tools import` | flags：`--type`, `--input-format`, `--input-path`, `--output-path`（`--type` 在缓存：`True`） | `--type SampleData[PairedEndSequencesWithQuality]`、`--input-format PairedEndFastqManifestPhred33V2` → `demux.qza` |
| 2. 去引物前原始质量基线 | `qiime demux summarize` | flags：`--i-data`(`True`), `--o-visualization`(`True`) | 对**原始 `demux.qza`** 生成去引物前基线 `.qzv`（对比 K-Dense 只对 cutadapt 后 trimmed 表跑 demux summarize，缺原始去引物前 QIIME `.qzv` 基线） |
| 3. 去引物（默认 Cutadapt 桥接） | `qiime cutadapt trim-paired` | `--i-demultiplexed-sequences`(`True`)、`--p-front-f`(`True`)、`--p-front-r`(`True`)、`--p-discard-untrimmed`(`True`)、`--p-times`(`True`)、`--p-cores`(`True`) | **输入 flag 是 `--i-demultiplexed-sequences`（完整 sequences 复数），而下一步 DADA2 是 `--i-demultiplexed-seqs`（缩写 seqs）——两者不同，极易抄错**！前端引物用 IUPAC 序列按 `--help` 匹配规则传参；`front_r` 按读段 5'→3' 序列传（不反向互补）；`--p-discard-untrimmed` 丢弃未匹配引物读段；**显式传 `--p-times 1`**；`trim_left` 在 DADA2 步设 0（引物已在 cutadapt 去净） |
| 4. DADA2 去噪与 ASV 推断 | `qiime dada2 denoise-paired` | `--i-demultiplexed-seqs`(`True`)、`--p-trunc-len-f/r`(`True`/`True`)、`--p-trim-left-f/r`、`--p-min-overlap`、`--p-n-threads`、`--o-table`、`--o-representative-sequences`、`--o-denoising-stats`（均在缓存） | 产出 `FeatureTable[Frequency]` ASV 表、`FeatureData[Sequence]` 代表序列、`SampleData[DADA2Stats]` 统计；断言统计 `input≥filtered≥denoised≥merged≥non-chimeric≥0` 单调非增与表总计数等于 non-chimeric 总和 |
| 5. 分类器验签与特征表汇总 | `qiime tools signature-verify` + `qiime feature-table summarize` | `signature-verify` flags `['--input-path', '--name']`（缓存核对：`True`）；`summarize` 用 `--i-table`、`--m-metadata-file`(`True`)、`--o-summary`、`--o-feature-frequencies`、`--o-sample-frequencies` | **`summarize` 的元数据 flag 是 `--m-metadata-file`，不是 `--m-sample-metadata-file`**（AlterLab `pipeline_steps.md:81` 误写后者，本机缓存 `all_flags` 证实 `summarize` 只有 `--m-metadata-file`）；分类器先 `tools validate --level max` 与 `signature-verify`（rc=0）再使用 |
| 6. 真实分类注释 | `qiime feature-classifier classify-sklearn` | `--i-classifier`(`True`)、`--i-reads`(`True`)、`--p-confidence`(`True`)、`--p-n-jobs`、`--o-classification`（在缓存） | 默认 SILVA 144 V4 区域特异分类器（详见 5.4 GPG/sklearn 规范）；confidence 默认取自参数默认（0.7 文献基准值，Bokulich 2018）；注意 `--p-n-jobs` 提高会倍增内存拷贝（每个 worker 加载一份分类器） |
| 7. 分类条形图 | `qiime taxa barplot` | `--i-table`、`--i-taxonomy`、`--m-metadata-file`、`--o-visualization`（均在缓存，`True`） | 本实现检查分类覆盖率：若 `taxonomy_coverage_fraction < 1.0`（存在未注释 ASV）则不静默丢弃未注释 ASV 去画图，而是**跳过 barplot 并在报告写明 `taxa_barplot_skipped_reason`**（原生未过滤表保留）；默认 SILVA 144 真机覆盖 17/17=1.0 故正常产出 `taxa-barplot.qzv` |
| 8. 特征质控与污染评分（`feature_qc`） | `qiime feature-table summarize` + `qiime quality-control decontam-identify` | `decontam-identify` flags `--i-table`、`--m-metadata-file`(`True`/`True`)、`--p-method`(`True`)、`--p-freq-concentration-column`(`True`)、`--p-prev-control-column`(`True`)、`--p-threshold` 是否存在：`False` | `decontam-identify` 只输出分数 `.qza`（不自动删特征），污染筛选由本插件按官方 `p < threshold`（默认阈值参数见 manifest，受控默认 cutoff `0.1` 与官方源码一致）在 Python 侧生成排序表并记录 `score_direction='lower_is_more_contaminant'`；`decontam-identify` **没有 `--p-threshold` flag**（阈值在官方下游 visualizer 里），本插件不误传该 flag；特征删除 `remove_feature_ids` 必须 G2 审批 |
| 9. 系统发育多样性与离散度（`diversity`） | `qiime phylogeny align-to-tree-mafft-fasttree`（de novo 默认树）→ `qiime diversity core-metrics-phylogenetic` → `alpha-group-significance`/`beta-group-significance`/`adonis` + R `vegan` betadisper/adonis2 | `core-metrics-phylogenetic` 17 个显式 `--o-*` 输出 flag 全部在缓存（见下方代码块列表）；`adonis` 用 `--p-formula`（RHS 不含 `~`）；分组显著性用 `--m-metadata-column`（按该 action 缓存 flag 传递） | 全部 17 个输出显式命名；`sampling_depth` 显式整数；显式计算 `dropped_samples`（库大小 `< depth` 样本列表）与 `dropped_samples_exactly_match_libsize_lt_depth_rule`；α 向量样本集核对；Shannon log2 手算核对（误差 0.0）与 `2^H` Hill q=1；R `betadisper`+`permutest` 与 `adonis2` R² 交叉核对；`unrarefied_sensitivity` 未抽平 α 敏感性 |
| 10. 差异丰度与敏感性（`diff_abund`） | `qiime composition ancombc2` + R `ALDEx2` 敏感性对照 | `ancombc2` flags `--p-fixed-effects-formula`、`--p-p-adjust-method`(`True`)、`--p-diff-robust`(`True`)、`--p-reference-levels`(`True`)、`--p-random-effects-formula` 存在性 `True` | **显式 `--p-p-adjust-method BH`**（覆盖 ANCOM-BC2 默认 Holm）、**`--p-diff-robust`**、`target_contrast`（variable/level/reference_level）精确选唯一系数列并绑定 provenance 记录；未抽平 `.qza` provenance 门禁拒绝 rarefy/core-metrics 来源表；全零库样本显式排除记录；ALDEx2 用 `we.eBH` 做组成性敏感性对照并计算 `sensitivity_consistency` |

`diversity core-metrics-phylogenetic` 在本机缓存中的全部 `17` 个 `--o-*` 输出 flag（生成时动态统计，期望 17 个）：
```text
--o-bray-curtis-distance-matrix, --o-bray-curtis-emperor, --o-bray-curtis-pcoa-results, --o-evenness-vector, --o-faith-pd-vector, --o-jaccard-distance-matrix, --o-jaccard-emperor, --o-jaccard-pcoa-results, --o-observed-features-vector, --o-rarefied-table, --o-shannon-vector, --o-unweighted-unifrac-distance-matrix, --o-unweighted-unifrac-emperor, --o-unweighted-unifrac-pcoa-results, --o-weighted-unifrac-distance-matrix, --o-weighted-unifrac-emperor, --o-weighted-unifrac-pcoa-results
```

### 5.3 真机实测纠偏案例：本系统在实现过程中发现并修正的 8 个隐蔽陷阱（证据优先自我演化）

本项目在开发过程中坚持“读源码和跑真机优先于背诵文档”，其中有几处是我们**自己早期实现或计划中写错、随后用真机证据纠正**的。诚实记录这些自我纠错过程比假装一次写对更能体现数据驱动与可审计精神（所有纠正均有当前源码与通过测试佐证）：

| 陷阱编号 | 早期假设 / 社区常见误传 | 本机源码 / `--help` 真机证据（可复核） | 最终修正与防回归测试 |
|---|---|---|---|
| **T-1：`--p-times` 默认值** | 早期调研笔记一度误写“QIIME 2026.10 cutadapt 的 `--p-times` 已无默认值/变为必填，必须显式传”（误以为上游移除了默认值） | 读取本机缓存 `cutadapt__trim-paired` 的 `--help` 原文（`qiime_cli_contract.json.actions['cutadapt/trim-paired'].param_lines` 及 `--help` 输出）：`--p-times INTEGER` 明确标注 **`[default: 1]`** 且 `Range(1, None)`（整数最小值 1，默认就是 1） | 全面修正 `SKILL.md`、`README.md`、`prompts/` 与 `THIRD_PARTY_NOTICES.md` 措辞：准确写明 **2026.10 默认值为 1**，我们**主动显式传 `--p-times 1` 是为了把参数显式锁进 provenance 参数与 `commands.json` 便于审计及防未来默认变更**，而不是因为默认不存在；测试断言 `commands.json` 的 cutadapt argv 含 `--p-times` 且值 `'1'` |
| **T-2：`--output-dir` 合法性** | 部分脚本把 `--output-dir` 当非 QIIME 官方参数而回避，或误以为每个输出只能手工 `--o-` | `--help` 缓存显示所有 action 均有 `--output-dir`（如 summarize 的 `all_flags` 含 `'--output-dir'`、`has_output_dir=True`），其作用是 `Output unspecified results to a directory` | 明确 `--output-dir` 合法；本实现策略是**显式给每个需要的 `--o-*` 输出路径**以便直接掌握确切文件位置，需要时搭配 `--output-dir` 接住未显式指定的辅助输出——两种方式都合法，选型理由是不猜自动文件名 |
| **T-3：`replay-provenance` 互斥 flag 报错** | 起初在 `replay_provenance` 里同时传 `--no-parse-metadata` 和 `--metadata-out-dir <dir>`（想顺便把重放元数据导出） | QIIME/rachis 原生抛出 `ValueError`（提示 `--no-parse-metadata` 开启时不解析元数据因而与 `--metadata-out-dir` 互斥） | 去掉 `--metadata-out-dir`，固定传 `--no-dump-recorded-metadata --no-parse-metadata --validate-checksums --usage-driver cli`；实测在 `table.qza`/`shannon_vector.qza` 生成约 4.7–5.2 KB 可执行 bash 脚本、`bash -n` 语法检查 rc=0，且 `passed=True`；同时显式声明 `executed_replay_script: false`（未二次重跑计算） |
| **T-4：`.qza` provenance `action.yaml` 解析失效险致抽平表混入 DA（安全级 bug）** | 初版 `_parse_qza_action_yaml` 只扫描**顶格无缩进**的 `action:`/`plugin:` 键，并且 `action:` 行取 `split(':',1)[1]` | QIIME 真实 `action.yaml` 格式是嵌套 YAML 块：顶格 `action:` 行冒号后为空值，下一层缩进 4 个子键（如 `    type: method`、`    plugin: !ref 'environment:plugins:feature-table'`、`    action: rarefy`）——`action:` 顶格行冒号后为空字符串，真实动作名在下一层缩进的子键 `action: rarefy` 中，而 `plugin` 值带 YAML 标签 `!ref 'environment:plugins:feature-table'`。只扫顶格键导致 `action` 读到空字符串 → 提取出的动作 tokens 为空列表 → **`feature-table rarefy` 抽平 provenance 门禁漏检（差点让抽平表通过 DA 门禁！）** | 技能 `fingerprint.py` 与 runner `qiime_bridge.py` **两侧统一**改为解析 `action` 块下缩进子键并正则剥离 `!ref 'environment:plugins:<name>'` 取纯插件名（同时兼容扁平 `action: rarefy` 测试格式）；实测 rarefied `.qza` 提取 tokens 含 `feature-table.rarefy`、`import`、`rarefy`；技能测试专门补充嵌套缩进 `action.yaml` 防回归用例，CLI preflight 对真实链上 rarefy `.qza` 返回 rc=2 `RAREFIED_TABLE_FOR_DA` |
| **T-5：pandas 3 `StringDtype` 把标签列误写成 numeric** | 传统 pandas `<3.0` 习惯用 `s.dtype == object` 判断字符串/分类列，遇 `dtype != object` 就当数值写进 `#q2:types numeric` | 本机 uv venv 使用 **pandas `3.1.2`**，其默认字符串列 dtype 是 `StringDtype`（`s.dtype == object` 为 **False**！）→ 把字符串 `group`/`batch` 误标成 `#q2:types numeric` → QIIME metadata 类型解析直接报错 | 新增 `is_categorical_series_dtype(s)`（`Categorical`、`bool` 或非数值 dtype 一律判 categorical），并统一 `cat_set`（显式分类集合）优先于 `num_set`，非全 float 值字符串默认 categorical；`qiime-metadata.tsv` 在真实 QIIME metadata 接口全链跑通（本坑也是后台全量测试暴露后第一时间定位根因修复的） |
| **T-6：decontam 污染分数方向与视觉器输入类型** | 初版把 decontam 分数当作“越高越像污染”按降序排并用 `>=0.5` 截断，还误调 `decontam-score-viz` 传单个 scores `.qza` | 直接阅读 QIIME 前缀内 `q2_quality_control/decontam.py`（默认 `--threshold 0.1`）和 `_threshold_graph/_visualizer.py:189`（源码 `contams = (p_vals < threshold)`，输出列 `['#OTU ID','freq','p']`），并用 QIIME 本地 `--help` 确认 `decontam-identify` **无 `--p-threshold` flag**、`decontam-score-viz` 输入语义是 `Collection` 非单表 | 改为升序排序、`score < 0.1`（官方 cutoff），字段注明 `score_direction='lower_is_more_contaminant'` 与 `n_features_scored`/`n_features_with_na_score`；去掉误用的 `decontam-score-viz` 调用并在报告说明原因；保留官方 scores `.qza` 与 summary `.qzv`，不自动删特征。受控 45 特征测试最低 p 的 5 个特征精确命中 5 个植入污染物 |
| **T-7：ANCOM-BC2 切片映射与多系数列混选** | 若按普通单表 `pd.read_csv` 导出后用第一列系数（常是截距 `(Intercept)` 或第一个协变量）作为差异丰度结果，多协变量公式下会拿错效应 | QIIME `composition ancombc2` 产物是 `ANCOMBC2SliceMapping`（多 slice 映射），不能当普通 FeatureTable 导；切片列名含 `variable::level` 形式或需借助 DataFrame `.attrs['variable'/'level'/'reference']` 识别，且含 `group + batch` 时实测 `n_coef_cols=3` | 在 QIIME 自带 Python 环境 helper（`read_ancombc2_slices`）中 `art.view(ANCOMBC2SliceMapping)` 读取切片、重命名并规范化分类列，Python 侧按 `target_contrast` 的 `variable`/`level` 精确选中唯一目标系数列（`group + batch` 下仍精确选中 `group::g2`），并把参考水平经 `--p-reference-levels` 显式传入并核验写入 `.qza` provenance（`provenance_p_adjust_method_BH_recorded_in_qza=True`） |
| **T-8：E2E 暴露未抽平敏感性分支对零库样本 Bray-Curtis `0/0=NaN` 崩溃** | 初版 `diversity` 在 `unrarefied_sensitivity=True` 时直接对整张原始 `table.qza` 跑未抽平 `diversity beta --p-metric braycurtis`。在合成正库夹具测试里全绿没暴露该问题，但真实官方 QIIME 扩增子链产出含 **3 个零非嵌合体库样本**（`BAQ3473.2`、`BAQ4166.2` 的 DADA2 non-chimeric 为 0，加上 `BLANK` 输入 0） | 真实 CLI E2E 场景 1 第 3 步实测运行至未抽平 beta 时报 QIIME 原生错误 `diversity beta failed (rc=1)`，stderr 明确为 `Plugin error from diversity: Data must be symmetric and cannot contain NaNs.`（两个全零样本的 Bray-Curtis 分子分母同为 0 → `0/0` 产生 NaN 破坏距离矩阵合法性）。同时第一次 E2E 选深度脚本曾从 `range(1, ...)` 取了最小可行深度 `sampling_depth=1` 导致每样本仅 1 条读长、所有样本 Shannon 全为 0 触发 Kruskal `All numbers are identical in kruskal` | ① 插件层面修复根因：未抽平敏感性分支当存在零库样本时，先用 QIIME 原生 `feature-table filter-samples --p-min-frequency 1` 生成带完整原生 provenance 的正库表（**原输入表不改**），在该正库表上计算未抽平 alpha/beta，并在 `unrarefied_info` 与 `exclusions` 中显式列出被排除零库样本 ID 与计数、新增后验检查 `unrarefied_positive_library_sample_set_match` 核验样本集精确相等。② E2E 选深度规则改为在 `>=10` 深度候选中优先最大化保留样本数再取更深值（本夹具得 `sampling_depth=11`、gA 保留 4、gB 保留 2、丢 5 个浅样本，不再出现 depth=1 熵坍缩）。修复后 diversity 定向 3 项离线测试复测 3 passed / 0 skip，场景 1 全链 E2E 实测通过（132 个保留 `.qza/.qzv` 独立 `validate --level max` 全过、独立 `replay-provenance` 通过、14 项链契约检查全 True） |

### 5.4 SILVA 144 V4 外部分类器、GPG 签名验证与 scikit-learn 版本兼容矩阵

#### 5.4.1 SILVA 资产来源、哈希与签名验证契约（全部真机核验通过）

| 项目 | 核验值（来自缓存 `silva_asset_info.json` 与实测） |
|---|---|
| 官方下载 URL | https://www.arb-silva.de/fileadmin/silva_databases/current/QIIME2/2026.7/SSU/V4-515f-806r/uniform/SILVA_144_SSURef_NR99_uniform_classifier_V4-515f-806r.qza |
| 官方 DOI（DataCite/SILVA 数据库） | `10.82364/144/SSU/Ref-NR99/QIIME2/2026.7/V4-515f-806r/uniform`（与期望 DOI 完全一致）——SILVA 官方分类器引用页 `https://www.arb-silva.de/documentation/classifiers/qiime-2` |
| 文件大小 / MD5 / SHA-256 | 大小 `79326205` 字节（约 79.3 MB）；MD5 `683a71dcd81ce90d724add22d2ad4d0f`（与官方 `.md5` sidecar `683a71dcd81ce90d724add22d2ad4d0f  SILVA_144_SSURef_NR99_uniform_classifier_V4-515f-806r.qza` 前缀一致）；SHA-256 `796ce01687375fe76a3b61fbafdb82d4da2be809c28bbac3ad16db462e8e7f86`（本地实算与记录一致） |
| 参考数据库与训练区域/引物 | SILVA 144，SSURef NR99，uniform 采样策略，区域 **`V4-515f-806r`**；分类器声明引物 `primers_declared` = `GTGYCAGCMGCCGCGGTAA-GGACTACNVGGGTWTCTAAT`（515F `GTGYCAGCMGCCGCGGTAA` / 806R `GGACTACNVGGGTWTCTAAT`，与默认 `primer_preset = SILVA_515F_806R` 完全一致） |
| 官方 README 声明训练 QIIME 版本 | `2026.7.0`（README 文件 SHA-256 `2f413a0b5b4a3d534da01bc1eb851fd51af5ed98d4c70cd4fa571741e038b5aa`） |
| GPG 公钥来源与哈希 | 来源 `https://www.arb-silva.de/documentation/classifiers/qiime-2 (inline PGP PUBLIC KEY BLOCK, HTML tags stripped)`（URL：`https://www.arb-silva.de/documentation/classifiers/qiime-2` 之外说明见 `silva_public_key.asc`）；公钥文件 SHA-256 `1af51c5104755f272ada6fc33eaaacefccd7cfd2edab0dc91c63e63917ac5029` |
| 导入公钥指纹（Fingerprint） | `01877A6A3933ED067EA5B8C3F3A26EDEDB5A4596`（长 Key ID `F3A26EDEDB5A4596`），预期签名名称 `SILVA-Pipeline-Official` |
| 隔离 `GNUPGHOME` 配置（防自动联网取钥） | `GNUPGHOME = /home/honghl/.local/share/tanli-preset-analyst/gnupg-silva`（目录权限 `0700`）；其 `gpg.conf` 内容两行：`no-auto-key-retrieve` 与 `keyserver hkps://127.0.0.1:9`——**既禁止 GnuPG 在验签失败时自动去 keyserver 拉取攻击者公钥（经典签名验证绕过），又把 keyserver 指向本机不可达端口作为第二道保险**；验签子进程 env 强制指向该 `GNUPGHOME` |
| 验签方式（QIIME 原生 Artifact 签名注解验证） | SILVA 144 的 `.qza` 不是配一个外部 `.sig` 文件，而是内含 QIIME 框架的 **`Signature` provenance 注解**（`qiime tools annotation-list` 实测输出：`ID: 9c4a66a5-7bab-4131-9fad-12c86ba3fbaf`、`name: SILVA-Pipeline-Official`、`type: Signature`）。用官方命令 `qiime tools signature-verify --input-path <classifier.qza> --name SILVA-Pipeline-Official` 验证内部 GPG 签名与签名后内容完整性 |
| 实测验签输出 | 退出码 `qiime_signature_verify_exit = 0`；stdout 原文：`Signature SILVA-Pipeline-Official on Result /home/honghl/.cache/tanli-preset-analyst/silva/SILVA_144_SSURef_NR99_uniform_classifier_V4-515f-806r.qza verified successfully.`；stderr 为空 |
| 存放位置（绝不入 Git 或发布包） | 仓库外缓存目录 `/home/honghl/.cache/tanli-preset-analyst/silva`（包体不进技能白名单，也不进 `preset-runner` git 追踪文件；测试直接读外部缓存路径） |

**验证链完整性逻辑**：SHA-256 校验确保下载/缓存文件未在传输中损坏（与记录指纹一致），GPG `signature-verify` 证明该 `.qza` 内容确实由持有 SILVA 官方私钥者签发且签名后未做任何改动（即便有人替换了 `.qza` 内的模型文件，QIIME 框架校验 checksums 与签名内容哈希都会失败）。因此**每次运行 `classify-sklearn` 前都重新执行 `signature-verify`（`silva_signature_verify` label 记录入 `commands.json`，测试断言 `returncode == 0`）**，而不是只在最初下载时验一次。
#### 5.4.2 跨版本 sklearn 兼容性矩阵：用实测修正社区“跨版必炸”绝对化说法

社区 QIIME 教程中普遍流传“预训练 sklearn 分类器必须和 QIIME 2 版本**一模一样**，跨发行版加载一定 `errors on load`”（AlterLab `classifiers.md:15` 标题 `#1 trap: classifier must match your QIIME 2 version`、GPTomics `usage-guide.md:25` “tied to the QIIME2 release that built it; a mismatched release errors out”与 `assign_qiime2_region.sh:25` `a classifier from another release errors on load`）。这些警告的**动机非常正确**（sklearn 模型 pickle 跨版本反序列化确实可能抛错或静默算错），但把约束归结为“QIIME 发行版版本号字符串相等”在技术上不够精确——因为真正决定 pickle 二进制兼容的是 **scikit-learn / joblib / Python 序列化格式版本**，而不是 QIIME 框架自己的发行号！本机实测给出了漂亮的反例验证：

| 兼容矩阵维度 | 分类器训练侧（SILVA 144 官方） | 本机运行侧（QIIME 2 2026.10） | 是否匹配与证据 |
|---|---|---|---|
| 官方声明的 QIIME 版本 | README 写 `2026.7.0` | 本机 `rachis release: 2026.10`（`rachis version: 2026.10.1`） | QIIME 发行版字符串不同（2026.7 vs 2026.10）——若按“QIIME 版本必须逐字相同”的绝对规则，会误判不能跑 |
| **scikit-learn 版本（决定 pickle/joblib 兼容的核心）** | 官方 2026.7 发行版 sklearn 锁定版本为 **`1.7.1`**（K-Dense `SKILL.md:33` 明确记载：`the official 2026.7 distribution pins 1.7.1`） | 本机 `qiime2-2026.10.lock.json` 中 `scikit-learn` = **`1.7.1`**（build `py312h4f0b9e3_0`，channel 包 URL `https://conda.anaconda.org/conda-forge/linux-64/scikit-learn-1.7.1-py312h4f0b9e3_0.conda`） | **完全一致：两边 sklearn 都是 `1.7.1`**——同一 sklearn 版本序列化类内部属性结构一致，不存在 sklearn `IncompatibleVersionWarning` 跨版本风险 |
| Python 主/次版本 | QIIME 2026.7 官方 Python 3.12 系列 | 本机 `qiime info`：`Python version: 3.12.16` | 同为 Python `3.12` 系列，字节码/对象 pickle 协议无跨大版本障碍 |
| QIIME Artifact 语义类型与格式 | QIIME `TaxonomicClassifier` Artifact 格式（`SklearnPipeline` 格式规范） | `qiime tools validate --input-path ... --level max` 与插件内 `tools validate --level max` 均通过 | QIIME 语义类型/format 契约独立校验通过（本插件强制 `validate`） |
| GPG 签名与哈希完整性 | SILVA 官方 GPG 签名 `SILVA-Pipeline-Official` | `signature-verify` rc=0，SHA-256/MD5 一致 | 密码学来源与完整性独立验证通过 |
| **真机实跑结果（终极裁决）** | — | `qiime feature-classifier classify-sklearn` 在 2026.10.1 上实跑 rc=0、stderr 无跨版本警告、17/17 ASV 获得分类（覆盖 1.0）、`taxa barplot` 正常产出 | **跨 QIIME 发行号（2026.7 训练模型 → 2026.10 运行）但在 sklearn 同为 1.7.1 的条件下 100% 成功运行**（`[E2-真机实跑]`） |

**提炼出的正确兼容性判定四原则（替代“QIIME 版本号必须相等”的过强口号）**：
1. **sklearn/joblib/Python 序列化兼容**：关键检查 sklearn 主.次版本（尤其 `IncompatibleVersionWarning` 风险来自 sklearn 版本不一致；sklearn 官方只保证同一版本生成的模型 pickle 可被加载，跨版本即便不报错也不保证内部估计器字段行为不变）。把分类器训练时的 sklearn 版本与运行环境 lock 中的 sklearn 版本核对一致，是最可靠条件。
2. **QIIME 语义类型与格式验证**：用 `qiime tools validate --level max` 与框架加载机制确认 `.qza` 的类型格式被当前 QIIME 支持。
3. **来源可信与完整性密码学验证**：加载 pickle 本质是执行潜在可构造任意代码的反序列化过程，**绝不是因为“版本兼容”就去加载来历不明的 `.qza` 分类器**——必须过 SHA-256 与官方 GPG `signature-verify`（未验签模型在 `policy.py` 被 `UNSIGNED_PICKLE_MODEL_BLOCKED` 阻断）。
4. **本机小样本实跑与结果合理性核验**：在目标环境上对已知代表序列（或少量测试 ASV）实际跑 `classify-sklearn`，确认 stderr 无 `IncompatibleVersionWarning`、输出 taxonomy 数量与输入代表序列数闭合（分类覆盖核对）、置信度分布合理——**用真实运行证据而非版本号迷信做最终裁决**。
- **区域特异分类器 vs 全长分类器（文献与社区表述张力并列 `[C]`）**：
  - Bokulich et al. 2018（[10.1186/s40168-018-0470-z](https://doi.org/10.1186/s40168-018-0470-z)）系统基准测试表明：用**与扩增子引物区域匹配（region-specific）**的参考序列训练的朴素贝叶斯分类器通常在目标区域的分类精度/置信度上优于直接使用全长参考分类器（尤其在高变异短扩增子区域）。因此本实现默认选用 SILVA 144 **V4-515f-806r 区域特异分类器**，并支持 `classifier_mode` 显式模式（预训练 sklearn 默认 vs 本地训练 `train_local_nb`——后者若参考集为测试小集则明确打 `test_reference_only_connectivity` WARN，只证明流程连通，不冒充真实生物分类准确率）。
  - 社区表述两端：K-Dense `SKILL.md:31` 写得比较平衡（`Full-length classifiers are supported; primer-region-specific training ... approach fit the assay`，全长分类器受支持、区域训练更贴合测定）；而 GPTomics `taxonomy-assignment/usage-guide.md:23` 说全长分类器用于 V4 会 `fabricates and erases calls`（“伪造并抹掉分类结果”）——**方向提醒（注意区域匹配偏差）正确，但动词 `fabricates`（伪造）是过强的修辞**（全长分类器对 V4 短序列不会故意造假，只是搜索特征空间与训练域不匹配导致某些短片段置信度低或为 0 弃权/低精度），引用时应并列 Bokulich 2018 的平衡基准结论。
- **ITS / 真核 marker 数据库边界**：18S 可考虑 PR2 或 SILVA，ITS 用 **UNITE**，GTDB 是原核基因组目录不含 Eukarya 不可用于真菌 ITS（GPTomics `usage-guide.md:22` 这条非常准确）；同一研究所有样品**只用一套选定的参考库+版本分类**，绝不把 SILVA、GTDB、Greengenes2 跑出来的属名标签拼在一张表里比较（同名不同义或分类阶元不一致，`usage-guide.md:26` 同条规则已吸收进预设说明）。
### 5.5 官方 `q2-dada2` paired 夹具：cutadapt 逐条还原与 DADA2 上游基准核对

#### 5.5.1 夹具来源、SHA-256 与许可（全部自包含于仓库内小型 JSON 夹具）

本项目的扩增子基准夹具保存在仓库内 `preset-runner/tests/fixtures/q2_dada2_paired_fixture.json`（符合合同“仓库内 JSON 夹具解码官方 q2-dada2 FASTQ 与期望表并核对 SHA-256”的要求，**测试运行期间绝不联网下载**）。关键属性：
| 属性 | 真实值 |
|---|---|
| 上游仓库与固定 commit | `https://github.com/qiime2/q2-dada2`，commit `8bbf5158d6c71b37b57a0e1f6e2b1cb69b9e96d7`（路径 `q2_dada2/tests/data/sample_seqs_paired/` 与 `expected/paired-default.*`） |
| 开源许可证 | `license_spdx = BSD-3-Clause`（BSD-3-Clause），版权行 `Copyright (c) 2016-2026, QIIME 2 development team.`（LICENSE 全文已存于 JSON `license_text` 字段并在附录 A 与 `preset-runner/THIRD_PARTY_NOTICES.md` 见证） |
| 夹具规模与格式 | `fastq_gz_files` 共 **22** 个 `.fastq.gz` 文件（11 个样本的双端 R1/R2，含 BLANK）；每个文件记录上游 `source_url`、`relative_path`、`size_bytes`、压缩字节 `sha256`、解压后 `decompressed_sha256` 与自包含 `base64_gz` 编码；另有 `metadata.yml`（`phred-offset: 33`）与期望 `stats.tsv`/`table.tsv`/`.fasta` 文本及其上游 URL 与 SHA-256 |
| 原始读段特征 | Official q2-dada2 paired-end test fixture. Reads are 151 bp and already primer-free; MANIFEST is authoritative for R1/R2 pairing (numeric middle indices differ between R1 and R2). Decode base64_gz into a temp directory and verify each sha256 before use.——原始读长 151 bp 且**本身已无引物**（因此要在原始读段前人为前置引物来真实考验 cutadapt 切除还原能力，而不是拿已无引物的读段假装 cutadapt 切了东西）；R1/R2 文件名中间数字编号不同，**配对关系以 MANIFEST 为准而非按文件名数字猜** |
| 一致性哈希 | `canonical_truth_sha256` = `c63554677f4639fc35da1e279e0c779de98d28a6d964eb49e6acf8e35bf6cdad`（对 `file_hashes`、`upstream_manifest_csv`、`expected_stats_tsv`、`expected_table_tsv` 规范化序列化后的 SHA-256） |

测试解码 `base64_gz` 到临时目录后，对每个文件实算压缩字节 SHA-256 并与 `info['sha256']` 断言一致；上游 golden 期望表被真实解析（断言 `up_total_nc == 243` 且 `up_asv_count == 18`，测试源码 L102 明确注释 `verify upstream golden parsed genuinely`）。
#### 5.5.2 人为前置引物 → cutadapt `--p-times 1` 还原测试设计（真 QIIME CLI）

为了验证 **cutadapt 确实做了去引物工作且参数正确**，测试/场景不是直接把无引物原 reads 塞进去（那样即使 cutadapt 参数写错什么都没切也能蒙混过关！），而是做受控加扰：用固定随机种子从引物简并 IUPAC 模式 `515F = GTGYCAGCMGCCGCGGTAA` 与 R2 的 5'→3' 引物模式 `806R = GGACTACNVGGGTWTCTAAT` 展开出具体碱基序列，前置拼到每个样本 R1/R2 读段序列前端（质量分用固定高分补齐，保持等长配对），再写入临时 FASTQ 与配对清单。随后由真实技能 CLI `run` 调用 runner 执行官方链：`manifest TSV → qiime tools import (PairedEndFastqManifestPhred33V2) → demux summarize → cutadapt trim-paired（显式 `--p-times 1`、`--p-discard-untrimmed` 等）→ dada2 denoise-paired → feature-table summarize（`--m-metadata-file`）→ SILVA `signature-verify` + `classify-sklearn` → `taxa barplot`。

**检验判据（`test_amplicon_qiime.py` L61–100 实测全过）**：
- `commands.json` 中 cutadapt 命令真实含 `--p-times` 且紧跟值 `'1'`；`silva_signature_verify` 与 `classify_sklearn_silva` 返回码均 `0`。
- 从 QIIME `cutadapt` 导出的 trimmed 序列目录 `MANIFEST` 读取每样本每方向导出的 `(sequence, quality)` 序列多重集（`collections.Counter`），与**未加引物的原始解码 FASTQ 的 `(seq, qual)` Counter** 逐一比较：结果 **11/11 样本 R1 完全相等、11/11 样本 R2 完全相等**（包含全零读样本 `BLANK` 的空 Counter 相等）——即被前置的 19+20 碱基引物/接头片段被 cutadapt 精确切除且**没有误删任何原始读段、没有剩余引物残留、碱基和质量分逐位不变**。同时 DADA2 统计中的 `input` 列逐样本等于上游 golden `input`（非 BLANK 样本各 100，BLANK 为 0）——两条独立证据共同证明进入 DADA2 的读段集合与上游原始读段完全一致。
- DADA2 统计单调非增与守恒：`input >= filtered >= denoised >= merged >= non_chimeric >= 0` 对每行样本成立；特征表总计数等于 `non_chimeric` 合计；后验检查 `denoising_monotone_non_increasing` 与 `table_counts_equal_nonchimeric_sum` 均 PASS。
#### 5.5.3 DADA2 版本差异：上游旧 golden 18 ASV / 243 读 vs QIIME 2 2026.10 实测 17 ASV / 241 读

我们**如实报告且没有篡改上游 golden 也没有硬编码凑数**的真机核对结果：上游期望文件来自旧 commit `8bbf5158d6c71b37b57a0e1f6e2b1cb69b9e96d7`（当时 DADA2/R 版本较老），而本机运行的是官方 QIIME 2 **2026.10**（`rachis 2026.10.1`、`q2-dada2` 插件 `2026.10.1`、conda 包 `bioconductor-dada2 1.38.0`、`r-base 4.5.2`）。下表直接读取 pytest 实跑落盘的 `preset-runner/outputs/dada2_upstream_benchmark_diff.json`（生成报告时读取真实 JSON）：
| 汇总指标 | 上游旧 commit 期望 golden | 本机 QIIME 2 2026.10 实测 | 差异 |
|---|---|---|---|
| ASV 特征数 | 18 | 17 | -1 |
| non-chimeric 读段合计 | 243 | 241 | -2 |

| sample_id | 实测 DADA2 input（==上游 input） | 实测 filtered | 实测 non-chimeric（2026.10） | 上游 golden non-chimeric | non-chimeric 差值（实测−上游） |
|---|---|---|---|---|---|
| `BAQ2420.2` | 100 | 92 | 11 | 15 | -4 |
| `BAQ3473.2` | 100 | 95 | 0 | 0 | 0 |
| `BAQ3473.3` | 100 | 92 | 11 | 16 | -5 |
| `BAQ4166.2` | 100 | 93 | 0 | 0 | 0 |
| `BAQ4166.3` | 100 | 88 | 9 | 9 | 0 |
| `BLANK` | 0 | 0 | 0 | 0 | 0 |
| `PAP130.2` | 100 | 88 | 5 | 5 | 0 |
| `YUN1005.3` | 100 | 95 | 68 | 68 | 0 |
| `YUN1242.1` | 100 | 87 | 50 | 49 | 1 |
| `YUN1242.3` | 100 | 93 | 50 | 50 | 0 |
| `YUN3153.3` | 100 | 89 | 37 | 31 | 6 |

**科学解释与测试口径**：① `input` 逐样本与上游完全一致，证明差异不来自 cutadapt 切错序列或配对错误，而来自 **DADA2 内部过滤（`filtered` 如 BAQ4166.2 实测 93 vs 上游 92、BAQ4166.3 实测 88 vs 上游 89）与后续合并/嵌合体去除阈值算法在跨版本间的正常演进**（少量边界读对在不同版本下过滤/合并判定差 1–6 条，导致样本 `BAQ2420.2`、`BAQ3473.3`、`YUN3153.3` 的非嵌合体计数减少、`YUN1242.1` 增加 1，总非嵌合体净差 −2，ASV 数 18→17）。② 强行要求跨大版本 DADA2 逐条复现 6 年前旧 commit 的 bit-for-bit 18/243 数字才是伪科学（那只能靠篡改输出或伪造 golden）。因此测试断言的是：cutadapt 精确还原（Counter 相等）+ `input` 与上游完全一致 + DADA2 单调非增 + 表计数闭合 + 结果处于合理邻域（ASV 数在 `[10, 30]` 内、实测总 non-chimeric 与上游 243 的相对偏差 `<= 20%`），并把**完整的逐样本差值表写入 `dada2_upstream_benchmark_diff.json`** 供人类审阅。这一原则与合同“DADA2 统计满足单调非增与上游基准核对、不手改 golden 凑数”完全一致。

## 6. GitHub 三个 QIIME 2 Skill 逐文件源码审计与吸收/纠偏（均 MIT）

### 6.1 审计范围完整性与开源许可官方见证

三个目标仓库为：`K-Dense-AI/scientific-agent-skills`、`AlterLab-IEU/AlterLab-Academic-Skills`、`GPTomics/bioSkills`。我们通过 GitHub 官方 REST API（`api.github.com`）固定到明确 commit 拉取 git tree 元数据（`recursive` 树查询响应中三个仓库的 `truncated` 字段均为 **`False`**，证明返回的树是该 commit 目录的完整列表未截断），再逐文件拉取 blob 内容与 LICENSE 文件。快照完整性验证：生成报告时对快照中每个文件的 UTF-8 字节内容按 Git blob 公式 `SHA1(b'blob <byte_len>\0' + raw_bytes)` 重算哈希，**34/34 个文件全部与 GitHub tree 返回的 `sha` 字段完全一致**。

| 仓库 | 简称 | 审计固定 commit SHA | 审计文件范围与数量 | 许可证验证 | 版权行（LICENSE 原文第 3 行） | 官方 LICENSE 固定链接（html_url） |
|---|---|---|---|---|---|---|
| `K-Dense-AI/scientific-agent-skills` | K-Dense | `157fc7be3a4b6784821be0b58fa19d69b26990e0` | 目录内 QIIME/扩增子相关文件 `skills/qiime2-amplicon` 下 **3** 个（`tree_truncated=False`） | SPDX `MIT`（GitHub `/license?ref=<commit>` API 返回） | Copyright (c) 2025 K-Dense Inc. | https://github.com/K-Dense-AI/scientific-agent-skills/blob/157fc7be3a4b6784821be0b58fa19d69b26990e0/LICENSE.md |
| `AlterLab-IEU/AlterLab-Academic-Skills` | AlterLab | `ef837de0630953922228d16e20f41ca160a8c187` | 目录内 QIIME/扩增子相关文件 `skills/bioinformatics/alterlab-qiime2-amplicon` 下 **9** 个（`tree_truncated=False`） | SPDX `MIT`（GitHub `/license?ref=<commit>` API 返回） | Copyright (c) 2026 AlterLab Creative Technologies Laboratory | https://github.com/AlterLab-IEU/AlterLab-Academic-Skills/blob/ef837de0630953922228d16e20f41ca160a8c187/LICENSE |
| `GPTomics/bioSkills` | GPTomics | `d91ed3d563019e649dc854c56ccd62551359488a` | 目录内 QIIME/扩增子相关文件 `microbiome` 下 **22** 个（`tree_truncated=False`） | SPDX `MIT`（GitHub `/license?ref=<commit>` API 返回） | Copyright (c) 2026 GPTomics | https://github.com/GPTomics/bioSkills/blob/d91ed3d563019e649dc854c56ccd62551359488a/LICENSE |

**合规使用与署名声明**：MIT 许可证允许使用、复制、修改、合并与再分发，条件是保留版权声明与许可声明。本项目的吸收方式是**学习并独立重实现其经验证的流程设计思想、参数禁忌与质量检查规则**（本系统 CLI 契约内核在技能内纯标准库自写、重型插件在 `preset-runner` 自写，未将上述仓库脚本文件原样复制进技能包），同时在仓库内 `preset-runner/THIRD_PARTY_NOTICES.md` 中完整附上了三家仓库的 commit、官方 URL、借鉴与修正说明及 **MIT LICENSE 全文与 BSD-3-Clause LICENSE 全文**。本报告附录 A 也附上 4 份许可证全文与官方链接以便离线审计。

### 6.2 34 个文件逐文件审计大表（行号引用全部经 `(line, token)` 机器断言）

#### 6.2.1 K-Dense-AI/scientific-agent-skills（3 个文件）

| 相对路径 | 字节 / 行数 / blob SHA-1 前缀 | 已核验引用行号（token 断言通过） | 经源码证实的优点 | 经源码证实的问题 / 边界 | 本实现的吸收或纠正 |
|---|---|---|---|---|---|
| `skills/qiime2-amplicon/SKILL.md` | 8648 B / 132 行 / blob SHA-1 `9b0847a056cf…` | `L5`、`L31`、`L33`、`L45`（commit `157fc7be3a4b`） | frontmatter 明确钉住目标 `2026.7` 版本与 `python 3.10+` 约束；正确指出全长分类器受支持而区域特异训练更贴合测定（L31 平衡表述）；记录官方 2026.7 sklearn pin 为 `1.7.1`（L33，后被我们用来精确解释跨 QIIME 发行号兼容）；正确写出 V2 manifest 是 `tab-separated` TSV（L45）。 | 版本假设锁在 `2026.7`（属其目标版本声明，非错误，但直接照搬到 2026.10 需重新探测契约）。 | 吸收：版本兼容性说明中 sklearn pin 思路、V2 TSV manifest 说明与全长/区域平衡表述；纠正/更新：默认目标升级到本机官方 2026.10 发行家族并以缓存 `--help` 与 sklearn 实跑为准。 |
| `skills/qiime2-amplicon/references/runtime-and-interpretation.md` | 13632 B / 180 行 / blob SHA-1 `a0ebd7bf7d7b…` | `L5`、`L35`、`L46`（commit `157fc7be3a4b`） | L46 对照表准确写出 `cutadapt trim-paired` 输入参数为 `demultiplexed_sequences` 且引物加 `^` 锚定、`discard_untrimmed`；强调保留率解释（为 DADA2 统计分母释义提供参考）。 | L35 写“helper checks the framework, q2cli and every used plugin's version line”——其配套脚本据此强制要求 `q2cli version`，在本机 2026.10 `qiime info`（只有 `rachis-cli version`）下必失败。 | 吸收：对 cutadapt/dada2 输入 flag 精确命名的对照表写法与保留率解释框架；纠正：版本检查用 `rachis`/`rachis-cli` 实际字段与发行家族前缀 `2026.10`，不写死 `q2cli`。 |
| `skills/qiime2-amplicon/scripts/amplicon_workflow.py` | 15621 B / 272 行 / blob SHA-1 `4c68bd21f375…` | `L101`、`L164`、`L167`、`L193`、`L197`、`L199`、`L200`、`L201`、`L206`、`L218`（commit `157fc7be3a4b`） | L101 配对读 ID/顺序/数量一致性校验；L123–157 保留率分母区分（原始 vs DADA2 input）与单调检查；L177–178 拒绝非空输出目录保留旧 provenance；L187–192 `invoke` 固定 argv 并实时落盘 `commands.json`；L193 分类器先 `validate --level max`；L197–199 cutadapt `--i-demultiplexed-sequences`、`^` 锚定引物、`--p-discard-untrimmed` 与 `--output-dir` 在 2026.10 均合法；L201 DADA2 用 `--i-demultiplexed-seqs` 正确；L205–208 `feature-table summarize` 正确使用 `--m-metadata-file` 并输出特征/样本频率 `.qza`；L209–211 `classify-sklearn` 与 L212–213 `taxa barplot` 参数正确；L216–218 所有 `.qza` 跑 `validate --level max`；记录 `classifier_sha256`。 | ① **L164/L167 运行时必失败（在 2026.10 上）**：`required` 含 `'q2cli version'`，而 2026.10 `qiime info` 只有 `rachis-cli version`，`versions.get('q2cli version')` 为 None → 抛 `ValueError`；L167 `re.fullmatch(r'2026\.7\.\d+', ...)` 把发行号硬锁死为 `2026.7` 且要求全部插件同一规则，无法处理 2026.10 家族内 `2026.10.0`/`2026.10.1` 混合 patch。② L200 `demux summarize` 跑在 cutadapt 后的 `trimmed_sequences.qza` 上，没有对原始 `demux.qza` 生成去引物前 QIIME `.qzv` 基线（虽有 Python `input-qc.json` 预检）。③ 未显式传 `--p-times`（在 2026.10 其 `--help` 默认 1 故运行结果正确，属选择而非错误，但 provenance 中不显式可见该参数）。④ 错误输出共享 `workflow.log` append 但未见单独超时 `killpg` 保护。 | 吸收：argv `invoke` 列表与 `commands.json` 实时落盘、非空输出目录拒绝、分类器先 validate、全 `.qza` validate max、read ID 核对与分母释义；纠正/增强：版本检查改为 `rachis`/`rachis-cli` 与发行家族前缀，同时保留原始 demux `.qzv` 与 cutadapt 后 `.qzv`，显式传 `--p-times 1` 锁定 provenance，并加超时进程组 `killpg` 与 `signature-verify` 门禁。 |

#### 6.2.2 AlterLab-IEU/AlterLab-Academic-Skills（9 个文件）

| 相对路径 | 字节 / 行数 / blob SHA-1 前缀 | 已核验引用行号（token 断言通过） | 经源码证实的优点 | 经源码证实的问题 / 边界 | 本实现的吸收或纠正 |
|---|---|---|---|---|---|
| `skills/bioinformatics/alterlab-qiime2-amplicon/SKILL.md` | 14395 B / 264 行 / blob SHA-1 `d04fc23282fb…` | `L3`、`L24`、`L79`、`L86`、`L97`、`L129`（commit `ef837de06309`） | L24 准确指出框架改名 `rachis` 且 YAML 环境文件带 `rachis-` 前缀；L79–86 流程顺序写对（manifest import → cutadapt 去引物 → dada2 denoise），并说明已去引物场景的例外分支；L97 conda env 命名示例与 `rachis-qiime2-2026.7` 一致；L129 `demux summarize` 示例展示对 demux 的概览意识；覆盖 decontam 与 ANCOM-BC2 等领域。 | SKILL.md 是大而全路由文档（含非 QIIME 空间转录组等跳转路由 L50），跨文件细节需与 references 交叉核对（如 `pipeline_steps.md` 出现一处 flag 笔误）。 | 吸收：明确的主链顺序图与已去引物分支说明、rachis 改名提示；由 preflight 与 `qiime_cli_contract` 统一核验每条命令实际 flag。 |
| `skills/bioinformatics/alterlab-qiime2-amplicon/evals/evals.json` | 5417 B / 84 行 / blob SHA-1 `4bd7b55614db…` | `L15`、`L40`、`L41`、`L49`（commit `ef837de06309`） | 高质量行为评测集：L15 考 `cutadapt` 在 DADA2 之前去引物且 `trunc-len`/`sampling-depth` 来自证据而非盲填；L40–41 考真菌 ITS 可变长度下**反对激进固定截断**；L49 考 ITS **路由到 UNITE 而非 SILVA** 并解释 `summarize`/旧 `summarize_plus` 改名。这些考点直击真实新手常犯错误。 | 评测为自然语言期望输出与 trigger 断言形式，需宿主评测框架执行，本身不是可执行 Python 单元测试。 | 吸收：把“ITS 不激进截断、ITS 用 UNITE、cutadapt 先于 DADA2”提炼为预设说明与 planned ITS 契约边界（本版 20 个预设专注 16S 默认链，未把 ITS 硬套 515F 默认引物）。 |
| `skills/bioinformatics/alterlab-qiime2-amplicon/references/classifiers.md` | 3343 B / 69 行 / blob SHA-1 `056fec5edc74…` | `L15`、`L28`（commit `ef837de06309`） | 强调分类器训练来源/版本与参考数据库需明确记录，ITS 用 UNITE 的分流理念清晰。 | L15 标题写“classifier must match your QIIME 2 version”措辞偏绝对——本机实测 SILVA 144 V4（训练于 QIIME 2026.7.0）在本机 QIIME 2026.10.1 因 sklearn 同为 1.7.1 而完美加载；真实约束是 sklearn 序列化版本而非 QIIME 字符串。L28 推荐 SILVA 138（其撰写时点常见版本），目前 SILVA 官方已有 **SILVA 144** 预训练分类器（我们已下载验签并实跑）。 | 吸收：分类器来源、校验和与版本兼容性风险提示；纠正：升级为 SILVA 144 V4 默认分类器，兼容判据改为 sklearn 版本+格式+签名+实跑四原则（调研报告 5.4.2 矩阵）。 |
| `skills/bioinformatics/alterlab-qiime2-amplicon/references/import_and_manifest.md` | 2490 B / 66 行 / blob SHA-1 `0a5ae8875c9c…` | `L13`、`L16`、`L29`（commit `ef837de06309`） | L13–16 准确给出 V2 manifest 为 TSV 及精确表头 `sample-id forward-absolute-filepath reverse-absolute-filepath`（制表符分隔）；L29 展示 import 输入参数。 | 需确认单双端不同 manifest 格式与 `--input-format` 的对应（该文件后续行有说明，未全文逐行挑错）。 | 吸收：V2 TSV 三列表头作为本实现生成 manifest 的标准格式。 |
| `skills/bioinformatics/alterlab-qiime2-amplicon/references/installation.md` | 3161 B / 67 行 / blob SHA-1 `fc3e01b64f8d…` | `L4`、`L12`（commit `ef837de06309`） | L3–4 正确强调 QIIME 2 完整发行版是 conda 环境**不能用 pip 安装完整发行版**（`pip install qiime2` 不存在完整分发），L12 正确列出 `rachis-qiime2-linux-64-conda.yml` 命名。 | 以 2026.7 为“current release”（在 2026.7 发布时点正确；本 goal 按合同锁定 2026.10）。 | 吸收：坚持官方 conda 发行版 YAML 原样建环境（不 pip 装 QIIME），并进一步锁死 YAML commit 与 SHA-256、使用官方频道顺序和 `repodata.json`。 |
| `skills/bioinformatics/alterlab-qiime2-amplicon/references/pipeline_steps.md` | 4576 B / 115 行 / blob SHA-1 `e345ea62796f…` | `L81`、`L85`、`L101`（commit `ef837de06309`） | L85 准确知道当前 `summarize` 是 former `summarize_plus`（改名知识到位）；L101 `core-metrics-phylogenetic` 示例正确使用了 `--m-metadata-file`。 | **已证实 flag 错误（L81）**：`feature-table summarize` 示例写了 `--m-sample-metadata-file`，而本机 2026.10 `feature-table summarize --help` 的 `all_flags` 只有 `--m-metadata-file`、**没有 `--m-sample-metadata-file`**（同文件 L101 另一个命令反而写对了 `--m-metadata-file`，属单处笔误，用户照抄 L81 会被 QIIME 报 unknown option）。 | 吸收：版本改名背景解释；纠正：本实现所有 metadata 参数通过 `QBridge` 本地 `--help` `all_flags` 核验后传 `--m-metadata-file`，不硬抄文档文本。 |
| `skills/bioinformatics/alterlab-qiime2-amplicon/references/version_notes.md` | 3589 B / 74 行 / blob SHA-1 `1661ee5fc408…` | `L14`、`L23`、`L42`、`L47`（commit `ef837de06309`） | 三个仓库中对 2026 年 QIIME 框架/发行版改名解释最准确的参考文件：L14–23 说清旧 visualizer `summarize` 改私有 `_summarize`、原 `summarize_plus` 改公开 `summarize`、实操继续 `qiime feature-table summarize` 读 `table.qzv`；L42–47 解释框架改名 `rachis` 与发行版/YAML 命名 `rachis-qiime2-*`。 | 无明显错误；属纯说明文档，具体 CLI flag 仍需以本机 `--help` 为准。 | 吸收：其改名时间线直接用于本调研报告 5.1 节与 `version_notes` 知识库，并指导我们采用 2026.10 原生 `summarize`。 |
| `skills/bioinformatics/alterlab-qiime2-amplicon/scripts/check_artifact.py` | 4610 B / 118 行 / blob SHA-1 `d1aee7a1283a…` | `L14`、`L36`、`L38`、`L47`、`L63`、`L74`（commit `ef837de06309`） | 纯标准库（`zipfile`）只读 zip 内 `metadata.yaml` 与 provenance，**不把 zip 内容解压落地**（天然无 zip-slip 写盘风险）；L46–48 检查单顶层目录（UUID 根）；L51–52 检查 `metadata.yaml` 存在；CLI 支持 `--provenance` 与 `--json` 输出。 | ① **不校验 `checksums.md5` 与 uuid 一致性**：只读 `metadata.yaml` 的 `uuid/type/format` 字段，没有像 QIIME 原生 `validate` 或本实现 `inspect_qza_zip` 那样核对 `checksums.md5` 或 `metadata.uuid == 顶层目录 UUID`（改包内文件字节它检测不出来）。② L36–40 `_scalar` 逐行 `line.strip()` 后做 `startswith(key + ':')` 的子串式解析：在 `action.yaml` 上，`action:` 顶格行返回空字符串 ``（因 `plugin`/`act` 用 `or` 短路保留非空值，L75 `act = act or _scalar(line, 'action')` 碰巧跳过空 `act` 读到子键 `action: rarefy`——属**依赖空串 falsy 的巧合行为**，若格式变为有值 top 键或注释含 `action:` 即出错）；且 L74 提取的 `plugin` 值原样保留 YAML 标签字符串 `"!ref 'environment:plugins:feature-table'"`，label 拼出带 `!ref` 的脏插件名。 | 吸收：纯标准库只读 zip 不解压落地的安全思路；重写升级为本实现 `inspect_qza_zip`（只读校验单 UUID 目录、`metadata.uuid == 目录 UUID`、校验 `checksums.md5`、拒绝 symlink/路径逃逸）和严格嵌套块 `_parse_qza_action_yaml`（正确剥离 `!ref` 取纯插件名）。 |
| `skills/bioinformatics/alterlab-qiime2-amplicon/scripts/make_manifest.py` | 5204 B / 125 行 / blob SHA-1 `1d6bca60dfd0…` | `L43`、`L53`、`L58`、`L67`、`L74`（commit `ef837de06309`） | L52–54 按文件名排序收集目录内文件；L67–74 对前向无反向（`missing`）与反向孤儿（`orphan_rev`）做检查并在配对不齐时报错退出（`SystemExit`），避免静默缺对导入。 | ① **重复 sample_id 静默覆盖（L58–59）**：`fwd = {sample_id_from(...): p for p in files if ...}` 用 dict 推导式——若两个文件经 `sample_id_from` 得到相同 key，后一个静默覆盖前一个；随后 `orphan_rev = set(rev) - set(fwd)`（L67）是在**去重后的 dict key** 上算差集，因此“2 个 forward 撞名 + 1 个 reverse”不会触发任何 missing/orphan 错误，悄悄丢掉 1 个 forward 文件！② **`sample_id_from` 子串定位（L43）**：`base.find(tag)` 取 `_R1` 第一次出现的位置截断——若样本名本身含 `_R1`（如 `S_R1_rep1_R1.fastq.gz`）或 tag 出现在路径中段，会过早截断出错误的 sample_id（如截成 `S`）。③ 用 `iterdir()` 只看顶层目录，子目录中的 fastq 不被发现（无 recursive 选项）。 | 吸收：双向孤儿配对拒绝思路；纠正：本实现先显式构造 `(sample_id, forward, reverse)` 配对列表并检查 sample_id 唯一性（重复即报错或按显式 lane 规则聚合声明）、文件 basename 完整匹配锚定 R1/R2 标记位置并从右侧后缀匹配提取，再做集合闭合与文件存在/SHA-256 核验。 |

#### 6.2.3 GPTomics/bioSkills `microbiome/`（22 个文件）

| 相对路径 | 字节 / 行数 / blob SHA-1 前缀 | 已核验引用行号（token 断言通过） | 经源码证实的优点 | 经源码证实的问题 / 边界 | 本实现的吸收或纠正 |
|---|---|---|---|---|---|
| `microbiome/README.md` | 3369 B / 54 行 / blob SHA-1 `722c33c8d960…` | `L5`、`L13`、`L17`（commit `d91ed3d56301`） | microbiome 套件总览结构清晰（L13–18 列出 6 个子技能分工：处理、分类、多样性、差异丰度、功能预测、QIIME2 框架胶合），明确把 QIIME2 定位在胶合框架层。 | 为 2024–2026 混合工具栈编写（各子技能版本参考基线从 QIIME2 2024.2 到 2026.1 不等），不是单一锁定 QIIME 版本发行链。 | 吸收：按职能拆分原子关注点并强调 QIIME2 作为类型与 provenance 胶合层的定位（本实现 `skill.json` 4 阶段与 20 原子预设即类似分工）。 |
| `microbiome/amplicon-processing/SKILL.md` | 22630 B / 255 行 / blob SHA-1 `0b97092c30cb…` | `L20`、`L34`、`L54`、`L63`、`L89`、`L146`（commit `d91ed3d56301`） | 深刻且准确的 DADA2 机理文档：L20/L35 强调错误模型是 per-run 工件、跨 run 先独立推断再合并；L34/L54 强调引物必须在 `filterAndTrim`/去噪前去除（残留引物污染错误模型）；L63/L118 用 `2x250` 对 V3–V4（~460 bp）只剩 ~28 bp 重叠余量做具体算术说明，非常有指导价值；L68/L107 讨论 `pool='pseudo'` 对稀有 ASV 敏感性；L146 提到 decontam prevalence-only 阈值 `0.1` 默认与 `0.5` 激进含义。 | L89 写 QIIME 等价命令 `qiime cutadapt trim-paired --p-front-f FWD --p-front-r REV --p-discard-untrimmed` 为省略号简写（省略输入输出 flags，直接复制不完整需补全）；文档主基线为 DADA2 R 1.30+ 与 QIIME2 2024.2+（较老版本号，2026.10 需核验 flag）；decontam 百分比阈值讨论侧重 prevalence 而 frequency/combined 需浓度列区分。 | 吸收：per-run 错误模型概念、截断重叠预算算术、`primers first` 原则；由 QIIME 原生 `denoise-paired` 承载去噪（不在 Python 重写 DADA2），参数化 `min_overlap` 低值告警。 |
| `microbiome/amplicon-processing/examples/dada2_workflow.R` | 3760 B / 63 行 / blob SHA-1 `36313ae6a61b…` | `L4`、`L25`、`L28`、`L55`（commit `d91ed3d56301`） | L3–4 明确脚本是**无引物输入前提**（引物必须先由 cutadapt `--discard-untrimmed` 去除，不能靠 R 脚本内部盲切）；L25 `filterAndTrim` 参数化 `truncLen/maxEE`；L28–29 分 run 拟合 `learnErrors` 的错误模型；L37 `mergePairs` 后 L55 才统一 `removeBimeraDenovo(..., method='consensus')` 去嵌合体——多 run 合并去嵌合体顺序科学正确。 | 纯 R DADA2 路线（非 QIIME 原生 `.qza` 产物），若直接用于本项目默认链会绕过 QIIME provenance；`truncLen <- c(240, 200)`（L10）对 V4 合适但对其他扩增子须改。 | 吸收：跨 run 合并与统一嵌合体去除顺序原理；本实现默认链全部走 QIIME `dada2 denoise-paired` 原生产物以保留原生 provenance，不混用 R 直出 TSV 冒充 QIIME 结果。 |
| `microbiome/amplicon-processing/examples/remove_primers.sh` | 1126 B / 28 行 / blob SHA-1 `daacc0308df6…` | `L21`、`L24`（commit `d91ed3d56301`） | 使用原生 `cutadapt` CLI 并显式 `--discard-untrimmed`（未匹配到引物的读段直接丢弃，避免半截引物污染下游），脚本带 `set -euo pipefail` 风格防错意识。 | 为 shell 直接调 `cutadapt` 输出 FASTQ 的路线（非 QIIME `qiime cutadapt` 插件 `.qza` 路径），需要自己管理输出 manifest 与 provenance 衔接。 | 吸收：`--discard-untrimmed` 与去引物前置原则；在 QIIME 链内等价调用 `qiime cutadapt trim-paired --p-discard-untrimmed` 以保留原生 provenance。 |
| `microbiome/amplicon-processing/usage-guide.md` | 6045 B / 90 行 / blob SHA-1 `db6059b5075e…` | `L22`、`L41`、`L77`（commit `d91ed3d56301`） | L22 要求已知引物序列作为前置条件、L23/L41 专门设 Truncation budget 小节讨论截断预算、L77 强调低生物量 kitome 风险与阴性对照必要性——概念先决条件写得比纯命令列表实用。 | L18 说明 QIIME 路径装在独立 `qiime2-amplicon-<ver>` conda env（旧命名习惯，2026 已改 `qiime2`/`rachis` 命名）。 | 吸收：概念先决条件清单与低生物量 kitome 对照要求（融入 `feature_qc` 的 decontam 列检查与 `metadata_isa_mixs` planned 元数据规则）。 |
| `microbiome/differential-abundance/SKILL.md` | 24501 B / 258 行 / blob SHA-1 `626aa42250e4…` | `L18`、`L29`、`L31`、`L50`、`L57`（commit `d91ed3d56301`） | 极具价值的实战警示：L18 明确指出 `ancombc2` 默认 `p_adj_method` 是 **`holm` 不是 `BH`** 且参数名相对旧 `ancombc` 改过；L22/L29 引用 Nearing 2022（38 数据集）主张报告 ≥2 种组成性方法共识、点名工具，反对“挑火山图好看的软件（软件菜单式 p-hacking）”；L31 强调相对丰度增加不等于绝对增加并指出外部 load anchor（spike-in/流式/qPCR）才可支持绝对声称；L50 ALDEx2 Dirichlet MC 与效应量；L57 对 DESeq2 在稀疏零参考下的几何均值退化给出 caveat。 | L53 表格出现 `MaAsLin3 \| Nickols 2026` 等较新引用条目（社区自行维护的文献引用，我们未独立核对该条卷期页码，不作为本报告已核验文献使用）；多工具 R 直跑方案产生的多份 p 值表若不做统一 target contrast 对齐也易口径不一。 | 吸收并实装：`holm` 默认陷阱纠正（显式 `BH`）、ANCOM-BC2 + ALDEx2 双方法敏感性及 `sensitivity_consistency`、target_contrast 显式锁定与相对非绝对禁用措辞（`review.py` C11 与证据包降级）。 |
| `microbiome/differential-abundance/examples/aldex2_analysis.R` | 4350 B / 84 行 / blob SHA-1 `dcf1865bc377…` | `L48`、`L53`、`L54`（commit `d91ed3d56301`） | L48 设置 `mc_samples` 注释说明 128 次 Monte-Carlo Dirichlet 抽样（默认 128 在我们低 MC 测试中 stderr 有低抽样提示警告，调到 128/更高更稳）；L53–54 **明确写 `we.eBH = Welch expected BH-adjusted p (report this, NOT we.ep)`** 并用 `we.eBH` 筛选——正确避开了忘做 BH 校正的 `we.ep` 列！ | R 直接输入 counts matrix 而非 QIIME `.qza` 切片，需要外部导出表（丢失 `.qza` provenance 边界标记的风险）；`abs(effect) > effect_floor`（L54）若用未核实的固定效应下限硬筛需注明启发来源。 | 吸收：ALDEx2 `we.eBH` 优先（本插件同时报告 `we.eBH`/`we.ep` 字段但主判定用 `we.eBH`）与 MC 抽样意识（测试用 64 冒烟、报告如实记录 ALDEx2 stderr 低 MC 提示）；由 runner RBridge JSON 传参与回收。 |
| `microbiome/differential-abundance/usage-guide.md` | 6880 B / 82 行 / blob SHA-1 `f82927e659bc…` | `L20`（commit `d91ed3d56301`） | L20 明确提醒 prevalence filter（流行率过滤）是一个**会重塑 FDR 地貌的建模旋钮**（事前过滤低流行特征改变多重检验分母 m），不要把过滤当无害默认步骤。 | 概念指导文档，无自动执行参数约束。 | 吸收：将流行率过滤视为显式参数并在元数据/参数记录中保留（`prevalence_cutoff` 入 plan `resolved_params` 与 `input_hashes` 绑定），不过滤隐藏。 |
| `microbiome/diversity-analysis/SKILL.md` | 21390 B / 223 行 / blob SHA-1 `2d596409aa18…` | `L34`、`L35`、`L36`、`L43`、`L148`（commit `d91ed3d56301`） | L34 直言 `--p-sampling-depth` 是“sample-deletion knob”（静默删样本旋钮，与 Schloss 2024 抽平适用边界呼应）；L35 指出树是模型不是数据固有属性；L36 明确“Rarefy for diversity, never for differential abundance”；L144–148 提醒 `adonis2` 须搭配 `betadisper` 且离散度显著时位置解释歧义。 | L43 表格在 `Hill q=1 = exp(H')` 后括号写 `QIIME2 log2/bits, R ln/nats` 却在建议列写 `report exp(H')`——对 QIIME bits 值不能直接 `exp`（底数换算表述混乱，配套 R 脚本 L32 注释同样误解）。 | 吸收：抽平显式丢弃样本清单与报告、DA 禁 rarefy provenance、PERMANOVA 必配 betadisper（均已实装并测试）；纠正：`Hill q=1 = 2^H_bits = exp(H_nats)` 底数换算严格用代码保证。 |
| `microbiome/diversity-analysis/examples/core_metrics_qiime2.sh` | 2960 B / 63 行 / blob SHA-1 `700a79546a61…` | `L22`、`L25`、`L32`、`L39`（commit `d91ed3d56301`） | L24–30 展示 QIIME `fragment-insertion sepp` 建树及 placements 输出，L32–36 紧接着做 `fragment-insertion filter-features` 并特意在 L31 注释提醒未插入特征会被移除是“第二次静默表缩小”——非常内行的提醒；L39–44 `core-metrics-phylogenetic` 带 `--m-metadata-file` 与 `--p-sampling-depth`。 | L22 硬编码字面量 `SAMPLING_DEPTH=10000`（虽上方 L21 注释说按 plateau 选深度，但可执行字面量就是 10000，LLM 照抄执行概率高）；L41 把表换成 `table-sepp.qza` 后要求使用者自己保证树与表特征对齐（L32 已 filter 所以自洽）。 | 吸收：SEPP 二次缩表守恒核对意识（写入 planned `seq.amplicon.sepp_insertion` 验收标准）；纠正：`sampling_depth` 在 schema `required` 且无默认 10000（缺失即阻断）。 |
| `microbiome/diversity-analysis/examples/diversity_analysis.R` | 4568 B / 81 行 / blob SHA-1 `f12235ca2a38…` | `L32`、`L62`、`L68`（commit `d91ed3d56301`） | L28 `rarefy_even_depth(..., replace = FALSE, rngseed = 42)` 显式无放回与随机种子；L62–63 `adonis2` 明确 `permutations = 999`；L68–70 同时计算 `betadisper` 与检验 p 并打印——结构完整。 | L32 `alpha$Shannon_eff <- exp(alpha$Shannon)` 的注释写“QIIME2 log2 vs R ln differ, exp(H') dodges the base”——**注释概念错误**：`alpha` 来自 phyloseq `estimate_richness`（nats 底）所以此处 `exp` 本身对 nats 适用，但 `exp` 并不能“dodge the base”（对 bits 底必须 `2^H` 而非 `exp(H)`），该注释若误导用户拿去转 QIIME bits 值就会算错。 | 吸收：无放回与固定种子参数、adonis2 与 betadisper 并行；纠正：底数显式换算 `2**h_bits` / `exp(h_nats)` 分开命名不混写。 |
| `microbiome/diversity-analysis/usage-guide.md` | 7305 B / 88 行 / blob SHA-1 `d408e8a8db16…` | `L20`（commit `d91ed3d56301`） | 提供 R 与 Python 生态准备提示。 | 依赖安装行较泛（如 L20 `pip install scikit-bio` 全局 pip 安装习惯），未锁定版本/环境——不符合本工程环境仓库外锁定规范。 | 吸收其分工具使用指南结构；安装一律改为仓库外 uv.lock/micromamba 外部前缀锁定，不向全局 Python 装包。 |
| `microbiome/functional-prediction/SKILL.md` | 21245 B / 192 行 / blob SHA-1 `cd0dc118a0a4…` | `L24`、`L26`、`L30`、`L32`（commit `d91ed3d56301`） | 科学边界表述极严谨：L26/L30/L32–34 反复强调 PICRUSt2 预测的是**基因含量潜能（predicted potential）而非实测功能、更非代谢活性**，是对 ASV 表的确定性重编码（taxonomy re-encoded），准确率受参考基因组覆盖限制，人类肠道外环境样本相关性上限更低；L24 命令示例带 `--max_nsti 2` 门限。 | PICRUSt2 本身需要大型外部参考树/比对/性状表与 EPA-ng/gappa/HMMER 等独立工具链（见其 `usage-guide.md:10`），不在官方 QIIME 2 基础发行内（QIIME 需另装 `q2-picrust2`）。 | 吸收：对“预测潜能≠实测功能≠活性”的禁用声称纪律（本系统 `forbidden_claims` 设计范本）；**明确不把 PICRUSt2 混入已实现的扩增子实测流程**——16S 实测只能支持组成与多样性结论，功能预测留作边界外说明。 |
| `microbiome/functional-prediction/examples/run_picrust2.sh` | 2315 B / 49 行 / blob SHA-1 `a0a93f3d1ad3…` | `L12`、`L22`、`L32`（commit `d91ed3d56301`） | L12 `MAX_NSTI=2.0` 显式声明（NSTI = Nearest Sequenced Taxon Index 最近已测序基因组距离，超阈值 ASV 丢弃）；L31–34 强调必须报告 NSTI 分布与门禁丢弃的读段比例（“丢太多读段后预测的是另一个群落”），并正确指出真实质控文件是 `marker_predicted_and_nsti.tsv.gz`、列名 `metadata_NSTI`（具体实操细节准确）。 | 调用外部 `picrust2_pipeline.py` 和 `add_descriptions.py`（PICRUSt2 独立 conda env），硬编码路径变量需用户填；高 NSTI 丢弃比例若只在脚本尾部打印而用户不看日志会漏。 | 吸收：对推断型预测必须报告门禁保留率/丢弃率的思路（类比本系统所有预设 `exclusions`/`dropped_samples` 强制显式报告），不直接在本 goal 引入 PICRUSt2。 |
| `microbiome/functional-prediction/usage-guide.md` | 5938 B / 79 行 / blob SHA-1 `9993805e6ad7…` | `L20`、`L21`（commit `d91ed3d56301`） | L20–21 把“NSTI 是强制质量门禁，不报 NSTI 结果不可解释”与“是潜能不是活性或实测基因含量”列为概念先决条件，简洁有力。 | L14 建议 `conda install ... q2-picrust2`（往 QIIME 类环境另装第三方插件）——本 goal 严格禁止往官方 QIIME 2026.10 前缀额外装包，因此不适合本默认环境。 | 吸收其“门禁指标不可缺”的契约思想；不往官方 QIIME 前缀安装 `q2-picrust2`，PICRUSt2 留作外部独立环境候选边界。 |
| `microbiome/qiime2-workflow/SKILL.md` | 22825 B / 244 行 / blob SHA-1 `199701f40e1f…` | `L10`、`L31`、`L33`、`L62`、`L76`（commit `d91ed3d56301`） | L10 已知道框架改名 `rachis`（参考基线 QIIME2 2026.1+）；L32 把 semantic types 比作“生物的类型系统”（`core-metrics-phylogenetic` 拒绝错误语义类型输入）非常贴切；L33 强调 `.qzv` 终态可视化不能当其他 action 输入；L31 提醒 `qiime tools export` 导出会切断/破坏框架内 provenance 链；L62/L76 正确使用 `qiime tools replay-provenance` 重生成可执行代码理解 `.qza` 来源。 | 提到 provenance-lib `2024.10+` 等子包版本参考，在 2026.10 统一在 `rachis` 生态下应以 `qiime info` 实测版本为准。 | 吸收并实装：`.qzv` 禁作输入（`QZV_AS_ACTION_INPUT`）、导出打 `provenance_dropped_export` 与父 UUID、原生 `replay-provenance` 检查与 `validate --level max`（全部在 runner `plugin_base` 落地）。 |
| `microbiome/qiime2-workflow/examples/qiime2_16s.sh` | 4991 B / 91 行 / blob SHA-1 `a220330d25e7…` | `L7`、`L11`、`L19`（commit `d91ed3d56301`） | L7 注释明确声明脚本中的数值是 placeholders 而非推荐参数（比完全不声明责任边界的脚本诚实）；L11–12 准确记录 2026.1 改名 `rachis` 与 2026.4 `amplicon` 发行版改名 `qiime2` 并提醒运行前核对当前文档；包含 `.qza` 链基本骨架。 | L19 `SAMPLING_DEPTH=10000 # placeholder` 虽注释标了 placeholder，但**可执行字面量仍是 `10000`**——LLM 或新手直接 `bash qiime2_16s.sh` 就会拿 10000 去抽平，丢掉大量低深度样本而不自觉。 | 吸收：发行版改名注释与占位声明意识；纠正：把“禁止盲用 10000”从注释升级为代码硬约束（manifest `sampling_depth` required 无默认，preflight 对非法值 `SAMPLING_DEPTH_INVALID` 阻断）。 |
| `microbiome/qiime2-workflow/usage-guide.md` | 7567 B / 94 行 / blob SHA-1 `e609cabd74cf…` | `L20`（commit `d91ed3d56301`） | 展示 QIIME conda 环境激活与框架操作入口。 | L20 `conda activate qiime2-amplicon-2026.1` 沿用 2026.1 旧环境名（只是环境别名可自定义，非硬错误，但易误导与发行版名混淆）。 | 本实现环境名按真实 `qiime2-2026.10` 固定且通过绝对路径调用二进制（不依赖交互式 `conda activate` shell 状态，避免 `conda run` 或激活脚本污染环境变量）。 |
| `microbiome/taxonomy-assignment/SKILL.md` | 24250 B / 256 行 / blob SHA-1 `847b41e9e4fd…` | `L25`、`L33`、`L43`、`L59`（commit `d91ed3d56301`） | L25 给出 `qiime feature-classifier classify-sklearn` 标准 CLI 形态；L33 区分“数据库内的模型置信度”与“真实答案就在该数据库内”——置信度 95 不代表该菌一定属于这个已知属（对新种/未收录物种仍会自信地分到最近已知属），概念非常深刻；L59 介绍 GTDB 用于环境/命名不足细菌与 Greengenes2 全基因组骨架差异。 | 参考基线混合（R DADA2 1.30+/DECIPHER 2.30+、QIIME2 2024.10+），不同分类路线需选一套一致版本库使用。 | 吸收：置信度非数据库外真值保证的 `forbidden_claims` 与 taxonomy 解释边界；默认走 SILVA 144 V4 区域分类并报告分类覆盖率。 |
| `microbiome/taxonomy-assignment/examples/assign_qiime2_region.sh` | 2773 B / 49 行 / blob SHA-1 `1c36da79113c…` | `L12`、`L25`、`L32`、`L34`（commit `d91ed3d56301`） | L12 明确写出 `r-primer is given 5'->3', NOT reverse-complemented`——与我们 QIIME cutadapt 实测结论完全吻合；L32 指出 `--p-confidence 0.7` 是 Bokulich 2018 基准默认（低于 0.7 的谱系置信不足）；L34 提醒 `--p-n-jobs` 升高会让内存倍增（每个 job 一份分类器拷贝）——运维层面非常实用的提醒。 | L25 注释断言“a classifier from another release errors on load”过于绝对（本机 SILVA 144 2026.7 分类器在 2026.10 因 sklearn 1.7.1 一致实测成功加载），应改为核验 sklearn 版本而非 QIIME 标签字符串。 | 吸收：r-primer 5'→3' 方向、`confidence=0.7` 默认基准来源、jobs 内存倍增提示（写入报告与参数说明）；修正：跨版兼容按 sklearn 序列化版本+签名+实跑判定。 |
| `microbiome/taxonomy-assignment/examples/assign_silva.R` | 2183 B / 39 行 / blob SHA-1 `c595e292ab9d…` | `L12`、`L15`、`L19`（commit `d91ed3d56301`） | 使用 DADA2 R 原生 `assignTaxonomy`（RDP 朴素贝叶斯）+ `tryRC = TRUE`（尝试反向互补匹配提高召回）与 `minBoot` 参数显式设置（L15 设 50 并注释说明 RDP 对 ≤250nt 短读推荐及教程差异）。 | R 直接读取 SILVA DADA2 格式训练 fasta（L12 `silva_nr99_v138.1`）而非 QIIME `.qza` 分类器，且 v138.1 与当前 SILVA 144 版本不同；混用 R `assignTaxonomy` 结果与 QIIME ASV 表时需对齐 feature ID 顺序防错位。 | 默认分类统一走 QIIME `classify-sklearn` 产原生 `FeatureData[Taxonomy]` `.qza`（分类表与 ASV 特征 ID 同源对齐并由 `taxa barplot` 验证），不混接外部 TSV 标签。 |
| `microbiome/taxonomy-assignment/usage-guide.md` | 9257 B / 113 行 / blob SHA-1 `8259c836c9c2…` | `L22`、`L23`、`L25`、`L26`（commit `d91ed3d56301`） | L22 数据库匹配 marker 规则准确（16S→SILVA/GTDB/Greengenes2、ITS→UNITE、18S→PR2/SILVA，且明确指出 **GTDB 无 Eukarya 不能分类 ITS/18S**）；L25 准确指出预训练 `.qza` 内含 **pickled scikit-learn 模型**（点出了序列化风险本质，只是随后把兼容性窄化为 QIIME release）；L26 强调同一研究只用一套参考库+版本、**绝不跨 SILVA/GTDB/Greengenes2 合并标签**。 | L23 用 `fabricates and erases calls` 形容全长分类器在 V4 上的表现，措辞修辞过强（真实机理是分类域不匹配导致精确率/召回率下降或低于置信阈值未分类）；L25 把跨版后果写死为“errors out”忽略同 sklearn 版本跨发行版可加载的事实。 | 吸收：marker↔数据库匹配矩阵、GTDB 真核禁区与单参考库一致性规则；修正：区域分类器为默认而非禁全长，兼容判据改为 sklearn+签名+实跑。 |

### 6.3 三仓库经验吸收与错误纠正总矩阵（提炼结论）

| 经验点 / 错误点 | 来源与证据 | 本系统最终决策（实现位置） |
|---|---|---|
| cutadapt 去引物必须先于 DADA2；引物未切净污染错误模型 | 三家一致强调（K-Dense `amplicon_workflow.py:197`、AlterLab `evals.json:15`、GPTomics `dada2_workflow.R:3–4`） | 默认链 manifest import → `demux summarize`（原始基线）→ `cutadapt trim-paired` → `dada2 denoise-paired`，顺序由插件固定调用（`amplicon_plugins.py` `raw_qc_denoise`） |
| `front_r` 方向：R2 读段 5'→3' 序列，不手工反向互补 | GPTomics `assign_qiime2_region.sh:12` 明确写 `NOT reverse-complemented`；本机 cutadapt `--p-times 1` 实测 Counter 11/11 完全还原 | `preflight.py` `PRIMER_PRESETS` 用 515F `GTGYCAGCMGCCGCGGTAA` 与反向引物 5'→3' 写法 `GGACTACNVGGGTWTCTAAT` 直接传 `--p-front-f`/`--p-front-r` |
| cutadapt 输入 `--i-demultiplexed-sequences` vs DADA2 `--i-demultiplexed-seqs` | K-Dense `SKILL.md`/`amplicon_workflow.py:197,201`、GPTomics 文档均准确区分；本机缓存 `all_flags` 双重确认 | `QBridge.action` 对每个 action 独立查该 action 的 `all_flags` 校验 flag，绝不跨命令共享 flag 字符串常量 |
| `summarize` 的 metadata flag 是 `--m-metadata-file` 而非 `--m-sample-metadata-file` | AlterLab `pipeline_steps.md:81` 误写后者（L101 自己写对前者）；本机 `all_flags` 核实 | `feature_qc` 与 `raw_qc_denoise` 汇总全部传 `--m-metadata-file` 并经 `_assert_flag` 校验；`preflight` 显式拒绝 `.qzv` 当输入 |
| `q2cli version` 在 2026.10 不存在，插件 patch 版本混合 | K-Dense `amplicon_workflow.py:164,167` 在 2026.10 必报 ValueError；本机 `qiime info` 只有 `rachis-cli version` 且插件有 `.0`/`.1` 混合 | 运行时探测缓存 `qiime_cli_contract.json`（`qiime info` 原文 + 42 项 `--help`），版本门禁采用发行家族 `2026.10` 前缀并记录每个插件真实 patch |
| 分类器跨版本兼容看 sklearn 版本而非 QIIME 字符串 | AlterLab `classifiers.md:15`、GPTomics `assign_qiime2_region.sh:25` 说过强；K-Dense `SKILL.md:33` 给出 sklearn 1.7.1 pin 线索；本机 sklearn 1.7.1 == 1.7.1 实测跨 2026.7→2026.10 成功 | 默认 SILVA 144 V4 分类器：GPG `signature-verify` + SHA-256/MD5 + sklearn 1.7.1 核对 + `classify-sklearn` 真机运行 + 覆盖闭合，五重证据 |
| ANCOM-BC2 默认 `holm` 非 `BH`；DA 不抽平；多方法敏感性 | GPTomics `differential-abundance/SKILL.md:18,29`、`diversity-analysis/SKILL.md:36` 准确 | `composition ancombc2` 显式 `--p-p-adjust-method BH`、`--p-diff-robust`、`target_contrast` 精确选系数；`.qza` provenance rarefy/core-metrics 阻断 `RAREFIED_TABLE_FOR_DA`；ALDEx2 `we.eBH` 敏感性对照给 `sensitivity_consistency` |
| 抽平是静默删样本旋钮；`sampling_depth` 不应写死 10000 | GPTomics `diversity-analysis/SKILL.md:34` 理念好，但 `qiime2_16s.sh:19` 和 `core_metrics_qiime2.sh:22` 脚本字面量均写 `10000` | schema 强制 `sampling_depth` required 且无默认值；preflight 对非正整数报 `SAMPLING_DEPTH_INVALID`；输出显式 `dropped_samples` 与 `unrarefied_sensitivity` |
| Hill q=1 底数换算：bits 用 `2^H`、nats 用 `exp(H)` | GPTomics `diversity-analysis/SKILL.md:43` 与 `diversity_analysis.R:32` 注释混淆 | `formulas.py` 用 `shannon_hill_q1_from_bits = 2**h_bits` 并手算 QIIME log2 Shannon 核对误差为 0 |
| PERMANOVA 必须配 betadisper 防离散度混杂；树影响 UniFrac/Faith | GPTomics `diversity-analysis/SKILL.md:148`、`diversity_analysis.R:68` 做法正确 | `diversity` 同时运行 QIIME adonis、Python PERMANOVA、R `vegan::betadisper`+`permutest` 与 `adonis2`，离散度显著时设 `dispersion_confounded` 并给 WARN |
| manifest 文件名解析与孤儿检查要防重复覆盖 | AlterLab `make_manifest.py:43` `find(tag)` 截断、L58–59 dict 覆盖撞名 ID 后孤儿检查失效 | 显式配对清单按右侧 R1/R2 后缀锚定解析、sample_id 重复即报重复冲突、双向孤儿与零读样本均如实记录 |
| .qza 审计必须校验内容和 provenance 而不只看 metadata.yaml 存在 | AlterLab `check_artifact.py` 纯 stdlib 只读 zip 好，但不校验 `checksums.md5` 且 plugin 带 `!ref` 脏字符串 | 本实现 `inspect_qza_zip` 纯 stdlib 只读 zip 校验单 UUID 根、uuid 一致、`checksums.md5`、拒绝 symlink/逃逸 + 严格嵌套 `action.yaml` 解析；再叠加 QIIME 原生 `validate --level max` |
| 功能预测（PICRUSt2）不能当实测宏基因组/代谢功能 | GPTomics `functional-prediction/SKILL.md:26,30,32` 边界非常清晰；需额外独立环境与参考 | 本 goal 扩增子链只做 16S 组成/多样性/差异丰度，**不声称预测功能**；PICRUSt2 不在 20 个 implemented 内，未包装成假功能 |

### 6.4 文献分歧与经验阈值并列清单（拒绝伪单一真理）

| 争议/分歧主题 | 立场 A（附已核来源） | 立场 B / 限定条件（附已核来源） | 本系统的诚实现 |
|---|---|---|---|
| **α/β 多样性是否抽平** | McMurdie & Holmes 2014（[10.1371/journal.pcbi.1003531](https://doi.org/10.1371/journal.pcbi.1003531)）批评抽平丢失数据与引入伪重复，在 DA 中不可接受 | Schloss 2024（[10.1128/msphere.00354-23](https://doi.org/10.1128/msphere.00354-23)）系统比较后认为控制不均匀测序努力时 rarefaction 对 α/β 比较仍是当前最佳方法之一 | 按用途分流：α/β 走显式深度抽平 + `dropped_samples` 全清单 + `unrarefied_sensitivity`（未抽平对照）+ 可选第二深度敏感性；DA 严格禁抽平表（provenance 门禁） |
| **分类器区域特异 vs 全长训练** | Bokulich et al. 2018（[10.1186/s40168-018-0470-z](https://doi.org/10.1186/s40168-018-0470-z)）基准显示区域特异训练在对应扩增子区域提升分类性能（本系统默认 SILVA 144 V4 区域分类器） | K-Dense `SKILL.md:31` 说明全长分类器受支持可用；GPTomics `usage-guide.md:23` 用 `fabricates and erases` 强措辞反对 V4 用全长——表述分寸不一 | 默认区域匹配分类器降低域偏差，但不断言全长绝对无效；记录分类器来源/区域/哈希/GPG 签名与覆盖比例 |
| **差异丰度该信哪个方法** | ANCOM-BC/2（[10.1038/s41467-020-17041-7](https://doi.org/10.1038/s41467-020-17041-7)、[10.1038/s41592-023-02092-7](https://doi.org/10.1038/s41592-023-02092-7)）基于采样分数偏差校正与结构零；ALDEx2（[10.1186/2049-2618-2-15](https://doi.org/10.1186/2049-2618-2-15)）基于 Dirichlet MC + CLR 效应量 | Nearing et al. 2022（[10.1038/s41467-022-28034-z](https://doi.org/10.1038/s41467-022-28034-z)）38 数据集实证不同方法显著列表分歧显著；早期组成性方法（[10.1038/nmeth.2658](https://doi.org/10.1038/nmeth.2658)）也各有零值处理假设 | 不宣布单一金标准：ANCOM-BC2（显式 BH + diff_robust + target_contrast）为主，ALDEx2 为敏感性对照并计算 `sensitivity_consistency`（方向不一致时 `evidence.py` 强制把结论置信度降到 `downgraded`） |
| **测量不变性 ΔCFI 阈值与 SEM 经验规则** | Cheung & Rensvold 2002（[10.1207/s15328007sem0902_5](https://doi.org/10.1207/s15328007sem0902_5)）与 Chen 2007（[10.1080/10705510701301834](https://doi.org/10.1080/10705510701301834)）给出 ΔCFI/ΔRMSEA 经验截断建议 | 阈值随样本量、组数与指标数变化，并非绝对显著性定律；作者文献本身是敏感性模拟研究 | `threshold_source` 显式写 `literature_heuristic (Cheung & Rensvold 2002 / Chen 2007 启发阈值，非绝对定律)`；scalar 不过绝不允许潜均值比较 |
| **ML 解释性指标（SHAP/AOA/conformal）适用范围** | 置换重要性、conformal、AOA 可帮助理解预测行为与不确定性 | Kapoor et al. 2024 REFORMS（[10.1126/sciadv.adk3452](https://doi.org/10.1126/sciadv.adk3452)）强调数据泄漏与选择性报告比单一解释指标更决定 ML 科学结论可信度 | 把无泄漏管道、嵌套调参、OOF 唯一性、基线对比作为机器硬门禁；AOA 明确注明简化近似非 CAST 精确实现；conformal 声明交换性假设；人工责任项标 `HUMAN_ATTESTATION_REQUIRED` |

## 7. 跨领域共性卡点抽象与本版本 20/25 预设取舍逻辑

### 7.1 七大领域背后的七条共性卡点公理

把测序、质谱、地理、光谱、统计、治理、公共挖掘七类看似迥异的工作并排看，深层失败原因惊人地一致——它们都源于**隐含假设没有被类型/契约显式表达**：
| 跨领域共性卡点 | 在各领域的具体化身 | 本系统契约公理与落地模块 |
|---|---|---|
| ① 输入类型/状态偷换 | 把 `.qzv` 可视化当计算输入；把抽平表或导出 TSV 洗白成原始计数做 DA；把 16S 相对份额当绝对细胞数；把预测 PICRUSt2 功能当实测功能；把样本 ID 别名当同一实验单元 | `semantic_type` 端口契约 + `inspect_qza_zip` provenance 门禁（`RAREFIED_TABLE_FOR_DA`、`QZV_AS_ACTION_INPUT`）+ `provenance_dropped_export` 与 `no_semantic_type_laundering` 政策 + `forbidden_claims` 和 C11 措辞审查 |
| ② 隐式魔法默认值替代证据选择 | 默认抽平 10000、默认 Holm 冒充用户以为的 BH、默认参考水平按字母序、默认 GEE scale 或 EPSG:4326 轴序、默认 DOC 假值算 SUVA | 关键参数 required 且无危险默认（`sampling_depth`、`target_contrast`）+ 显式固定参数（`--p-p-adjust-method BH`、`reference_levels`）+ `certified_parameters` 白名单（未认证参数 `UNSUPPORTED_PARAMETER` 绝不静默忽略）+ `UNKNOWN_PARAMETER` 拒绝多余键 |
| ③ 静默丢失样本/特征/信息 | 抽平丢低库样本、SEPP 插入丢未插入片段、cutadapt 丢未匹配读段、`<0.01` 被当非缺失又不计入均值、`dropped` 样本不在报告里、`lane` 多 Run 被合并丢样本 | 强制 `exclusions` / `dropped_samples` / `dropped_samples_exactly_match_libsize_lt_depth_rule` / 未匹配 ID 列表与守恒核对（`n_input = n_kept + n_removed`）+ `n_observations == model.nobs` 实际拟合样本量 |
| ④ 伪重复与跨模态错配 | 技术重复跨 CV 折、lane Run 当独立样本、MSI 像素当独立个体、ISA-Tab 按行 merge 错配 Sample/Assay、空间近邻跨折泄漏、按文件行序连接不同组学 | `experimental_unit_column` / `experimental_unit` 角色 + `id_map` 显式映射禁行序（`ROW_ORDER_JOIN_FORBIDDEN`）+ `crossmodal_align` `validate='1:1'` 与 fanout 检查 + `isa_tab` BFS 图可达非行合并 + `cv_design` group 跨折泄漏拒绝 |
| ⑤ 阈值方向与标准来源造假 | decontam p 越小越污染被写反；EPA 6020B 没给 rinse 固定百分比被编造；MSI 只测 m/z 宣称 Level 1；`p<0.05` 无多重校正 | 源码级核验阈值方向并写 `score_direction`；规则包区分 `standard`（带英文原句+Sec+页码）与 `lab_sop`；`threshold_sources` 强制区分 `literature`/`heuristic`/`lab_sop`/`not_applicable`；BH 校正统一显式报告 |
| ⑥ 外部 API 与软件 CLI 漂移/假成功 | HTTP 200 返回 HTML 报错或 `[<br>` 半截 JSON；OpenAlex 美元预算共享耗尽；ENA `result=run` 变 400；QIIME `summarize_plus` 改名、参数 flag 变化、pandas 3 dtype 变化 | `UrllibTransport` 严格 SSRF/TLS/重定向 + `parse_json_strict` 五道 200 检查 + 403 分类不重试 + `PARTIAL_TRUNCATED` 显式标记 + `QBridge` 每次 action 对本地缓存/实时 `--help` `all_flags` 做 `_assert_flag` |
| ⑦ 决策黑盒与不受控自我改写 | PaperMind 审批硬编码 PASS、失败推进状态；LLM 自写代码改 golden/删断言刷分、篡改输出字节后冒充原结果 | RunPlan 自哈希 + 哈希链审批绑定 `plan_sha256` + 四重 TOCTOU 执行门禁 + C01–C11 纯 JSON 审查 + 证据包导出三次哈希核验；半自动演化禁区先验拒 + pristine 评估器 + 隐藏种子 + 全树哈希完整性 + 三道人类门禁与隔离回滚血缘清单 |

### 7.2 为什么本轮精确实现 20 个，而把其余 25 个诚实保留为 `planned`

合同要求“Wave 1 十个 + Wave 2 核心十个 = 精确 20 个真实实现，其余全部 `planned` 且 `run` 报 `PRESET_NOT_IMPLEMENTED`”。除了合同划定的数量边界本身，我们从工程与科学真实性角度核对，这 20 个恰好满足**“上游算法工具已在本机仓库外锁定环境中完整存在 + 不需要不可获得的私有凭证/账号 + 能用确定性合成真值或已知统计性质严格测试”**：
| 已实现类别 | 20 个 ID 覆盖与就绪条件 |
|---|---|
| 通用接入/对齐/CV 设计（3 个） | `core.ingest_profile`、`core.crossmodal_align`、`core.cv_design`：纯 Python（uv venv numpy/pandas/scipy/sklearn）即可真实计算，无外部不可控依赖 |
| 扩增子 QIIME 2026.10 原生链（4 个） | `seq.amplicon.raw_qc_denoise`、`feature_qc`、`diversity`、`diff_abund`：官方 QIIME 2 2026.10 前缀已含 cutadapt、dada2、feature-table、feature-classifier、taxa、quality-control(decontam)、phylogeny、diversity、composition(ancombc2)、mgcv/vegan/ANCOMBC/decontam 及扩展 R ALDEx2；SILVA 144 分类器已 GPG 验签且 sklearn 1.7.1 兼容——全链真机离线跑通 |
| 质谱底座与入门定量（3 个） | `ms.mzml.ingest_qc`（XSD/mzR/mzQC/CV）、`ms.icpms.cal_qc`（校准/回收/单位/SOP 与 EPA 原文规则）、`ms.lcms.untargeted_preprocess`（扩展 R `xcms 4.8.0` + `mzR` 已锁且真机跑通）——三类工具全部已在本机仓库外环境实测就绪 |
| 公共地理本地栅格处理（3 个） | `geo.stac_discover_extract`（本地 STAC items + AOI/points 经 rasterio 裁剪统计）、`geo.landsat_c2_sr_prep`、`geo.sentinel2_sr_prep`：uv venv `rasterio 1.5.2` 已锁可离线确定性测试真值（缩放线性、offset 符号与元数据优先、QA/SCL 位运算与重采样规则） |
| 光谱指数与 PARAFAC（2 个） | `spectra.uvvis.qc_index`、`spectra.eem.parafac`：纯 Python/scipy 实现 Beer-Lambert/SUVA/斜率与加权非负 CP-ALS/NNLS 投影，数学公式与物理常数可精确验证 |
| 统计主力模型（5 个） | `stat.glm`（statsmodels + R `glm`/DHARMa/Firth）、`stat.gam`（QIIME Rscript `mgcv 1.9.4`）、`stat.ml`（sklearn Pipeline/GridSearchCV/conformal/REFORMS）、`stat.sem.cb`（扩展 R `lavaan 0.7-2`+`mvtnorm`）、`stat.sem.piecewise`（扩展 R `piecewiseSEM 2.3.2`）——所有 R 包均已锁定安装且 `library()` 退出码 0 |

> **2026-12-20 追加轮次对当前实现规模的更新**：上表“20 个 ID”与原 25 个 `planned` 对应的是上一轮合同 `Wave 1 十个 + Wave 2 核心十个` 的既定边界（这解释了为什么当时精确实现 20 个、把其余 25 个保留为 `planned`）。此后用户新增酶标仪荧光动力学土壤酶活方法学需求，属于**原 45 个清单之外的新增第 46 个原子预设** `spectra.plate_fluor.enzyme_kinetics`。由于该方向纯粹使用已锁定的 uv Python 3.12 科学栈即可实现确定性物理量纲与合成真值验证、不需要外部商业库或云端 OAuth 账号，已按 SPEC 13.2 全部准入门禁直接以 `implemented` 交付并通过测试。**当前全库实时规模**为：**21 个 `implemented` + 25 个 `planned` = 46 个原子预设**（下述 25 个 `planned` 的数量与未就绪原因完全不变）。

而 25 个 `planned` 未纳入本轮 `implemented` 的原因全部是可指认的客观前置缺口（绝非“懒得写”），在对应环境中未就绪前硬写插件就只能靠 mock 或简化公式冒充，违背合同最高红线：
| 未就绪客观原因类别 | 涉及的 planned 预设 ID | 缺口与诚实处置 |
|---|---|---|
| 需要未在本机安装的重型专用外部工具/组装环境 | `seq.metagenome.profile`、`seq.metagenome.assembly_mag`、`seq.longread.basecall_demux`、`seq.longread.assemble_polish`、`ms.gcms.deconv_ri_qc`（商业 NIST 谱库许可） | 官方 QIIME 前缀不含 Kraken2/MEGAHIT/CheckM2/Dorado（合同禁往里装包）；ONT Dorado 模型权重与 flowcell 绑定未预置；GC-MS 商业 NIST 库不可随意打包。须先建仓库外独立锁定前缀/缓存并核对模型与数据库 SHA-256（M3） |
| 需要用户自有外部云账户 OAuth 凭据（严禁编造） | `geo.gee_plan_and_run` | GEE 计算需用户自有 Earth Engine 项目与 OAuth 认证——合同明确禁止编造邮箱或注册凭证、禁止绕过登录。保留 `planned` 并设计离线计划审计契约 |
| 需要本机未安装的桌面 GIS 软件或新 R 空间/统计前缀 | `geo.qgis_model_run`、`geo.r_spatial_pipeline`、`stat.sem.pls` | QGIS `qgis_process` 未安装；R `sf/terra` 空间前缀与 `seminr/plspm` 未在扩展 R 锁中。按合同环境锁定要求先建独立前缀过 `library()` 再实现 |
| 功能虽在 QIIME 内但专属契约/真值基准尚未完成认证 | `seq.amplicon.sepp_insertion`（QIIME 内有 sepp）、`seq.longread.hifi_ccs_qc`（QIIME 内 dada2 有 denoise-ccs）、`public.literature_corpus_mining`、`public.multiomics_crosswalk`、`gov.metadata_isa_mixs`、`gov.datalake_lakehouse_plan` | 这些底层能力（连接器、ISA 解析、sepp/denoise-ccs 二进制）部分已存在，但把它们的跨步绑定、门禁参数、已知真值集成测试与三方一致性做完才配得上 `implemented`——本轮把它们的目标验收测试写清在 SPEC，绝不写个空壳插件就把 `status` 翻绿 |
| 高精度物理/化学算法需专项真值与数据模型打磨（避免半成品误导） | `ms.fticr.formula_assign`、`ms.tof.lockmass_adc_qc`、`ms.it.cid_lcmo_annotate`、`ms.msmms.qc`、`ms.msi.region_qc`、`seq.absolute.qmp_calibrate`、`seq.longread.assemble_polish`（组装外）、`spectra.chemometrics_calibrate`、`stat.multivariate_eco`（M2 优先批） | 例如 FT-ICR 同位素与同分异构边界、TOF TDC 死时间参数化、绝对定量 QMP 误差传播与锚点异质性都需要专门合成物理模型与文献基准交叉验证——先用 SPEC 固化验收真值，M2 第一批按优先级逐个真实现 |

## 8. 分级参考文献与官方资源索引

### 8.1 引用合规与分级原则

本报告所有学术文献引用均已通过 **Crossref 官方 REST API**（`https://api.crossref.org/works/...` 或 `/works?query.title=...`）核验 DOI、标题、期刊与年份（核验过程中曾遇到 Crossref 返回 **HTTP 429 Too Many Requests**，这也直接证明了公开 API 限流是真实日常事件，因此正式引用表只保留核验成功的 DOI，核验失败或仅低相似度猜测的候选一律弃用）。所有链接均为出版社 DOI 官方解析器 `https://doi.org/...`、开放预印本 arXiv 官方链接、开源项目官方代码仓库或政府/国际组织官网，无任何非授权文献链接。分级标准：`[L1]` 法律法规/政府与行业标准规范，`[L2]` 同行评审方法与理论文献，`[L3]` 官方软件/数据库文档、开源仓库与数据资源，`[P]` 公开预印本（未经过与正式期刊相同流程的同行评审状态需注明）。
### 8.2 `[L1]` 政府标准、法规与数据交换规范

| 标准/规范 | 官方 URL / 标识 | 版本与本地核验哈希 | 在本项目中的用途 |
|---|---|---|---|
| US EPA SW-846 Method 6020B（ICP-MS 官方方法，规则包记 Revision 2, July 2014） | https://www.epa.gov/sites/default/files/2015-12/documents/6020b.pdf | 本地缓存 PDF SHA-256 `24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580` | `ms.icpms.cal_qc` 的 10 个 `standard` 阈值条目来源（Sec. 10.4/10.5.1–10.5.5/12.2 原句引文） |
| HUPO-PSI mzML 1.1.1 XML Schema | https://github.com/HUPO-PSI/mzML（具体文件 `schema/schema_1.1/mzML1.1.1.xsd`） | 缓存于仓库外 `mzML1.1.1.xsd`，`lxml` 离线编译通过 | `ms.mzml.ingest_qc` XML XSD 验证 |
| HUPO-PSI mzQC JSON Schema（Draft-07） | https://github.com/HUPO-PSI/mzQC（`schema/mzqc_schema.json`） | 官方缓存文件，根 `{'mzQC': {...}}` | `ms.mzml.ingest_qc` mzQC 文档 Draft-07 全量验证 |
| HUPO-PSI `psi-ms.obo` 受控词表（CV） | https://github.com/HUPO-PSI/psi-ms-CV | data-version `4.2.24`；QC 指标在 `MS:4000000`–`MS:4999999` 段 | mzML/mzQC CV accession 与 name 动态核验 |
| JSON Schema Draft 2020-12 规范 | https://json-schema.org/draft/2020-12 | 官方规范版本 | 13 个核心 `.schema.json` 声明版本 |
| W3C PROV 命名空间与概念模型 | http://www.w3.org/ns/prov# | PROV-O 官方命名空间 | `provenance-bundle-v1` 前缀 `prov` 与 `used/wasGeneratedBy/wasDerivedFrom/wasAttributedTo` 关系命名 |
| ISA-Tab 与 MIxS 元数据标准项目 | ISA Tools 官方项目：https://isa-tools.org/ ；Genomic Standards Consortium（MIxS）官方站点：https://www.gensc.org/ | 公开社区维护标准（官方项目根域名） | ISA-Tab `s_`/`a_` 图解析与 `gov.metadata_isa_mixs`（planned）字段映射依据 |

### 8.3 `[L2]` 已 Crossref 核验的同行评审文献（按 DOI 字典序）

| DOI | Crossref 核验标题 | 期刊与年份 | 官方 DOI 链接 | 在本项目中的作用 |
|---|---|---|---|---|
| `10.1007/978-0-387-46312-4` | Principles of Fluorescence Spectroscopy | —（2006） | https://doi.org/10.1007/978-0-387-46312-4 | 荧光光谱学原理教材（Lakowicz 2006，IFE 内滤效应物理基础） |
| `10.1007/s11306-007-0082-2` | Proposed minimum reporting standards for chemical analysis；作者核验：Sumner L., Amberg A., Barrett D. 等 | Metabolomics（2007） | https://doi.org/10.1007/s11306-007-0082-2 | MSI 化学分析最小报告标准（代谢物鉴定等级，Sumner et al. 2007） |
| `10.1016/0006-2952(73)90196-2` | Relationship between the inhibition constant (KI) and the concentration of inhibitor which causes 50 per cent inhibition (I50) of an enzymatic reaction | Biochemical Pharmacology（1973） | https://doi.org/10.1016/0006-2952(73)90196-2 | 抑制常数 Ki 与 50% 抑制浓度 I50 关系（Cheng & Prusoff 1973）：抑制效率/IC50 条件依赖性理论边界 |
| `10.1016/j.ab.2009.07.019` | A continuous microplate assay for sirtuins and nicotinamide-producing enzymes | Analytical Biochemistry（2009） | https://doi.org/10.1016/j.ab.2009.07.019 | 连续微孔板酶动力学测定方法参考（Smith et al. 2009）：板内连续荧光读数动力学背景 |
| `10.1016/j.aca.2012.02.028` | Tucker core consistency for validation of restricted Tucker3 models | Analytica Chimica Acta（2012） | https://doi.org/10.1016/j.aca.2012.02.028 | Tucker 核心一致性在受限 Tucker3 模型中的验证理论（2012，说明 CC 解释边界） |
| `10.1016/j.apsoil.2012.11.002` | Bench scale and microplate format assay of soil enzyme activities using spectroscopic and fluorometric approaches | Applied Soil Ecology（2013） | https://doi.org/10.1016/j.apsoil.2012.11.002 | 台式比色/荧光与微孔板规格土壤酶活测定比较（Deng et al. 2013）：板格式与台式基准差异边界 |
| `10.1016/j.procbio.2025.01.029` | Analytical and numerical approaches to the analysis of progress curves: A methodological comparison | Process Biochemistry（2025） | https://doi.org/10.1016/j.procbio.2025.01.029 | 酶进程曲线解析与数值分析方法比较（2025）：初始斜率分析与全轨迹 ODE 建模取舍依据 |
| `10.1016/j.soilbio.2011.03.017` | Optimization of hydrolytic and oxidative enzyme methods for ecosystem studies | Soil Biology and Biochemistry（2011） | https://doi.org/10.1016/j.soilbio.2011.03.017 | 土壤水解与氧化酶生态测定方法优化（German et al. 2011），酶标仪/缓冲方法 SOP 依据讨论 |
| `10.1016/j.soilbio.2011.11.002` | Corrigendum to “Optimization of hydrolytic and oxidative enzyme methods for ecosystem studies” [Soil Biol. Biochem. 43 (2011) 1387–1397] | Soil Biology and Biochemistry（2012） | https://doi.org/10.1016/j.soilbio.2011.11.002 | German et al. 2011 方法优化文献的官方勘误（Crossref 2012 卷期）：引用方法细节须核对正式勘误 |
| `10.1016/j.soilbio.2011.12.020` | Comment on the review by German et al. (2011) “Optimization of hydrolytic and oxidative enzyme methods for ecosystem studies” [Soil Biology &amp; Biochemistry 43: 1387–1397] | Soil Biology and Biochemistry（2012） | https://doi.org/10.1016/j.soilbio.2011.12.020 | 针对 German et al. 2011 方法综述的公开学术评论（Crossref 2012 卷期）：土壤酶方法学选择存在公开讨论 |
| `10.1016/s0003-2697(03)00034-4` | A logarithmic approximation to initial rates of enzyme reactions | Analytical Biochemistry（2003） | https://doi.org/10.1016/s0003-2697(03)00034-4 | 初速度对数近似模型 `y=y0+b·ln(1+t/t0)`（Lu & Fei 2003）：非线性初速拟合未来扩展文献定位 |
| `10.1016/s0038-0717(00)00244-3` | Development of a sensitive and rapid method for the measurement of total microbial activity using fluorescein diacetate (FDA) in a range of soils | Soil Biology and Biochemistry（2001） | https://doi.org/10.1016/s0038-0717(00)00244-3 | FDA（荧光素二乙酸酯）水解测土壤非特异性总水解活性经典方法（Adam & Duncan 2001）：标记物体系区分依据 |
| `10.1016/s0038-0717(02)00074-3` | The effects of long term nitrogen deposition on extracellular enzyme activity in an Acer saccharum forest soil | Soil Biology and Biochemistry（2002） | https://doi.org/10.1016/s0038-0717(02)00074-3 | 森林土壤胞外酶荧光微孔板经典生态应用（Saiya-Cork et al. 2002） |
| `10.1016/s0169-7439(97)00032-4` | PARAFAC. Tutorial and applications | Chemometrics and Intelligent Laboratory Systems（1997） | https://doi.org/10.1016/s0169-7439(97)00032-4 | PARAFAC 三线性模型经典教程（Bro 1997） |
| `10.1021/ac051437y` | XCMS: Processing Mass Spectrometry Data for Metabolite Profiling Using Nonlinear Peak Alignment, Matching, and Identification | Analytical Chemistry（2006） | https://doi.org/10.1021/ac051437y | XCMS 非靶向 LC-MS 峰匹配与对齐（Smith et al. 2006） |
| `10.1021/acs.analchem.2c01031` | Inner Filter Effect Correction for Fluorescence Measurements in Microplates Using Variable Vertical Axis Focus | Analytical Chemistry（2022） | https://doi.org/10.1021/acs.analchem.2c01031 | 微孔板荧光内滤效应与可变垂直轴聚焦校正（Weitner et al. 2022）：微孔板几何/聚焦高度影响 IFE 的依据 |
| `10.1021/acs.jproteome.5b00981` | Accounting for the Multiple Natures of Missing Values in Label-Free Quantitative Proteomics Data Sets to Compare Imputation Strategies；作者核验：Lazar C., Gatto L., Ferro M. 等 | Journal of Proteome Research（2016） | https://doi.org/10.1021/acs.jproteome.5b00981 | 定量组学缺失值多种机制（MCAR/MAR/MNAR）与插补策略比较（Lazar et al. 2016） |
| `10.1021/es030360x` | Evaluation of Specific Ultraviolet Absorbance as an Indicator of the Chemical Composition and Reactivity of Dissolved Organic Carbon | Environmental Science &amp; Technology（2003） | https://doi.org/10.1021/es030360x | SUVA254 定义与 DOM 芳香性关联经典文献（Weishaar et al. 2003） |
| `10.1021/es5002105` | Identifying Small Molecules via High Resolution Mass Spectrometry: Communicating Confidence；作者核验：Schymanski E., Jeon J., Gulde R. 等 | Environmental Science & Technology（2014） | https://doi.org/10.1021/es5002105 | HRMS 小分子鉴定置信度沟通分级（Schymanski et al. 2014） |
| `10.1038/ismej.2017.119` | Exact sequence variants should replace operational taxonomic units in marker-gene data analysis | The ISME Journal（2017） | https://doi.org/10.1038/ismej.2017.119 | ASV 替代 97% OTU 的方法学论证（Callahan et al. 2017） |
| `10.1038/nature24460` | Quantitative microbiome profiling links gut community variation to microbial load | Nature（2017） | https://doi.org/10.1038/nature24460 | QMP 定量微生物组分析与微生物负荷锚点（Vandeputte et al. 2017） |
| `10.1038/nmeth.2658` | Differential abundance analysis for microbial marker-gene surveys | Nature Methods（2013） | https://doi.org/10.1038/nmeth.2658 | 标记基因调查差异丰度方法分析（Nature Methods 2013，按 Crossref 标题原样引用） |
| `10.1038/nmeth.3869` | DADA2: High-resolution sample inference from Illumina amplicon data | Nature Methods（2016） | https://doi.org/10.1038/nmeth.3869 | DADA2 ASV 推断算法（Callahan et al. 2016） |
| `10.1038/s41467-020-17041-7` | Analysis of compositions of microbiomes with bias correction | Nature Communications（2020） | https://doi.org/10.1038/s41467-020-17041-7 | ANCOM-BC 采样分数偏差校正（Lin & Peddada 2020） |
| `10.1038/s41467-022-28034-z` | Microbiome differential abundance methods produce different results across 38 datasets | Nature Communications（2022） | https://doi.org/10.1038/s41467-022-28034-z | 38 个数据集上微生物差异丰度方法结果不一致实证（Nearing et al. 2022） |
| `10.1038/s41587-019-0209-9` | Reproducible, interactive, scalable and extensible microbiome data science using QIIME 2 | Nature Biotechnology（2019） | https://doi.org/10.1038/s41587-019-0209-9 | QIIME 2 框架与 `.qza`/provenance 体系（Bolyen et al.） |
| `10.1038/s41592-023-02092-7` | Multigroup analysis of compositions of microbiomes with covariate adjustments and repeated measures | Nature Methods（2023） | https://doi.org/10.1038/s41592-023-02092-7 | ANCOM-BC2 多组/协变量/重复测量扩展（Crossref 上线年份 2023，期刊卷期后续 2024） |
| `10.1042/bj2280055` | Estimation of the initial velocity of enzyme-catalysed reactions by non-linear regression analysis of progress curves | Biochemical Journal（1985） | https://doi.org/10.1042/bj2280055 | 进程曲线非线性回归估计初速度（Duggleby 1985）：全进程曲线建模与初始斜率法对照 |
| `10.1080/10705510701301834` | Sensitivity of Goodness of Fit Indexes to Lack of Measurement Invariance | Structural Equation Modeling: A Multidisciplinary Journal（2007） | https://doi.org/10.1080/10705510701301834 | 拟合优度指数对测量不变性缺失的敏感性（Chen 2007） |
| `10.1093/clinchem/hvaf043` | MIQE 2.0: Revision of the Minimum Information for Publication of Quantitative Real-Time PCR Experiments Guidelines | Clinical Chemistry（2025） | https://doi.org/10.1093/clinchem/hvaf043 | MIQE 2.0 修订版指南（Clinical Chemistry 2025） |
| `10.1111/2041-210x.12512` | piecewiseSEM : Piecewise structural equation modelling in r for ecology, evolution, and systematics | Methods in Ecology and Evolution（2015） | https://doi.org/10.1111/2041-210x.12512 | piecewiseSEM：生态进化系统中的分段结构方程建模（Lefcheck，online 2015/卷期 2016） |
| `10.1126/sciadv.adk3452` | REFORMS: Consensus-based Recommendations for Machine-learning-based Science | Science Advances（2024） | https://doi.org/10.1126/sciadv.adk3452 | REFORMS 机器学习科学共识建议（Kapoor et al. 2024） |
| `10.1128/msphere.00354-23` | Rarefaction is currently the best approach to control for uneven sequencing effort in amplicon sequence analyses | mSphere（2024） | https://doi.org/10.1128/msphere.00354-23 | α/β 测序深度控制中抽平的再评价（Schloss 2024） |
| `10.1186/2049-2618-2-15` | Unifying the analysis of high-throughput sequencing datasets: characterizing RNA-seq, 16S rRNA gene sequencing and selective growth experiments by compositional data analysis | Microbiome（2014） | https://doi.org/10.1186/2049-2618-2-15 | ALDEx2 组成性数据分析方法（Fernandes et al. 2014） |
| `10.1186/s12859-020-3513-y` | ICEKAT: an interactive online tool for calculating initial rates from continuous enzyme kinetic traces | BMC Bioinformatics（2020） | https://doi.org/10.1186/s12859-020-3513-y | 连续酶动力学初速自动拟合工具 ICEKAT（Olp et al. 2020）：自动选窗偏差、最大化斜率陷阱、扣背景斜率、混匀延迟与禁止为米氏拟合挑窗的直接证据 |
| `10.1186/s40168-018-0470-z` | Optimizing taxonomic classification of marker-gene amplicon sequences with QIIME 2’s q2-feature-classifier plugin | Microbiome（2018） | https://doi.org/10.1186/s40168-018-0470-z | q2-feature-classifier 分类器训练与区域优化基准（Bokulich et al. 2018） |
| `10.1186/s40168-018-0605-2` | Simple statistical identification and removal of contaminant sequences in marker-gene and metagenomics data | Microbiome（2018） | https://doi.org/10.1186/s40168-018-0605-2 | decontam 污染物统计识别（Davis et al. 2018） |
| `10.1207/s15328007sem0902_5` | Evaluating Goodness-of-Fit Indexes for Testing Measurement Invariance | Structural Equation Modeling: A Multidisciplinary Journal（2002） | https://doi.org/10.1207/s15328007sem0902_5 | 测量不变性拟合指数阈值敏感性（Cheung & Rensvold 2002） |
| `10.1371/journal.pcbi.1003531` | Waste Not, Want Not: Why Rarefying Microbiome Data Is Inadmissible | PLoS Computational Biology（2014） | https://doi.org/10.1371/journal.pcbi.1003531 | 抽平在微生物标志基因分析中的争议（McMurdie & Holmes 2014） |
| `10.1373/clinchem.2008.112797` | The MIQE Guidelines: Minimum Information for Publication of Quantitative Real-Time PCR Experiments | Clinical Chemistry（2009） | https://doi.org/10.1373/clinchem.2008.112797 | MIQE qPCR 最小信息指南 1.0（Bustin et al. 2009） |
| `10.1373/clinchem.2013.206375` | The Digital MIQE Guidelines: Minimum Information for Publication of Quantitative Digital PCR Experiments | Clinical Chemistry（2013） | https://doi.org/10.1373/clinchem.2013.206375 | 数字 PCR dMIQE 指南（2013） |
| `10.14806/ej.17.1.200` | Cutadapt removes adapter sequences from high-throughput sequencing reads | EMBnet.journal（2011） | https://doi.org/10.14806/ej.17.1.200 | Cutadapt 接头/引物切除工具（Martin 2011） |
| `10.18637/jss.v048.i02` | lavaan : An R Package for Structural Equation Modeling | Journal of Statistical Software（2012） | https://doi.org/10.18637/jss.v048.i02 | lavaan：R 结构方程模型软件包（Rosseel 2012） |
| `10.3389/fclim.2026.1973949` | Management-sensitive enzymatic indicators of carbon and nutrient cycling in vegetable soils: implications for climate-resilient production systems | Frontiers in Climate（2026） | https://doi.org/10.3389/fclim.2026.1973949 | MUB 土壤酶微孔板方案最新实例（Frontiers 2026）：土壤基质匹配标曲板、12 级 MUB 标曲（0–100 μM）、35 °C 90 min 端点孵育、R²≥0.99 与 μmol/(kg·h) 单位依据 |
| `10.3389/fmicb.2017.02224` | Microbiome Datasets Are Compositional: And This Is Not Optional | Frontiers in Microbiology（2017） | https://doi.org/10.3389/fmicb.2017.02224 | 微生物组数据组成性本质（Gloor et al. 2017） |
| `10.3791/50961` | High-throughput Fluorometric Measurement of Potential Soil Extracellular Enzyme Activities | Journal of Visualized Experiments（2013） | https://doi.org/10.3791/50961 | 土壤胞外酶高通量荧光法方法学经典（Bell et al. 2013）：50 mM 乙酸钠/Tris 缓冲、非限制底物、潜在酶活定义与光漂白/杂质干扰警示 |
| `10.4319/lo.2008.53.3.0955` | Absorption spectral slopes and slope ratios as indicators of molecular weight, source, and photobleaching of chromophoric dissolved organic matter | Limnology and Oceanography（2008） | https://doi.org/10.4319/lo.2008.53.3.0955 | 吸收光谱斜率 S 与斜率比 SR 表征 DOM（Helms et al. 2008） |

### 8.4 `[P]` 公开预印本（自我演化思想来源，标注非同行评审期刊状态）

- Zhang, Jenny; Hu, Shengran; Lu, Cong; Lange, Robert 等：`Darwin Godel Machine: Open-Ended Evolution of Self-Improving Agents`（标题与作者取自 `https://arxiv.org/abs/2505.22954` 官方 arXiv 页面 `citation_title`/`citation_author` meta 标签实抓核验）。链接：https://arxiv.org/abs/2505.22954 。定位：启发“候选变体档案 + 基准经验回放”的开放演化思想；本系统明确在其上加人类哈希绑定门禁与禁区/篡改防护，不采用无监督自动改写上线。
### 8.5 `[L3]` 官方代码仓库、数据资源与软件文档（全部官方 `https://` 或官方命名空间）

| 类别 | 官方名称与 URL | 用途/对应组件 |
|---|---|---|
| QIIME 2 官方文档与使用指南 | https://docs.qiime2.org/ 与 https://use.qiime2.org/ | QIIME 2 官方框架、语义类型与 artifact 文档 |
| QIIME 2 artifact 签名验证官方操作指南 | https://use.qiime2.org/en/latest/how-to-guides/sign-and-verify-artifacts.html | SILVA `.qza` 内置 GPG `Signature` 注解的 `qiime tools signature-verify` 官方依据（SILVA README 引用同一 URL） |
| QIIME 2 官方发行版仓库（固定 commit） | https://github.com/qiime2/distributions/tree/ed5d059310b881200166fd234d048a4332046ae3（YAML 文件 `2026.10/qiime2/released/rachis-qiime2-linux-64-conda.yml`） | 官方 YAML 来源，SHA-256 `6bcf2466c1ecde6669cf00e82511a4d3eae696be058ebf3961a5ca30b7199125` |
| 官方 `q2-dada2` 测试夹具仓库（固定 commit） | https://github.com/qiime2/q2-dada2/tree/8bbf5158d6c71b37b57a0e1f6e2b1cb69b9e96d7 | 官方 paired 测试 FASTQ 与 golden 基准（BSD-3-Clause） |
| SILVA 核糖体 RNA 数据库与官方分类器说明 | https://www.arb-silva.de/ 与 https://www.arb-silva.de/documentation/classifiers/qiime-2 | SILVA 144 V4 分类器与官方 GPG 公钥来源；分类器 DOI `https://doi.org/10.82364/144/SSU/Ref-NR99/QIIME2/2026.7/V4-515f-806r/uniform` |
| QIIME 2 插件与 R/Python 上游开源主页 | Q2 官方组织 `https://github.com/qiime2`；DADA2 `https://benjineb.github.io/dada2/`；Cutadapt `https://cutadapt.readthedocs.io/`；XCMS `https://bioconductor.org/packages/xcms`；mzR `https://bioconductor.org/packages/mzR`；MSnbase `https://bioconductor.org/packages/MSnbase`；lavaan `https://cran.r-project.org/package=lavaan` 与项目页 `https://lavaan.ugent.be/`；mgcv `https://cran.r-project.org/package=mgcv`；vegan `https://cran.r-project.org/package=vegan`；piecewiseSEM `https://cran.r-project.org/package=piecewiseSEM`；DHARMa `https://cran.r-project.org/package=DHARMa`；ALDEx2 `https://bioconductor.org/packages/ALDEx2`；ANCOMBC `https://bioconductor.org/packages/ANCOMBC`；decontam `https://bioconductor.org/packages/decontam` | 对应 runner R/Python 与 QIIME 插件运行时组件（CRAN/Bioconductor 标准包 URL） |
| Python 科学栈官方项目 | scikit-learn `https://scikit-learn.org/stable/`；statsmodels `https://www.statsmodels.org/stable/`；pandas `https://pandas.pydata.org/`；numpy `https://numpy.org/`；scipy `https://scipy.org/`；rasterio `https://rasterio.readthedocs.io/`；jsonschema `https://python-jsonschema.readthedocs.io/`；lxml `https://lxml.de/`；uv `https://docs.astral.sh/uv/`；micromamba/Mamba `https://mamba.readthedocs.io/` | 外部 uv Python 3.12 环境依赖与包管理器（均经 `uv.lock` 锁定） |
| 三个被审计的开源 Skill 仓库 | K-Dense `https://github.com/K-Dense-AI/scientific-agent-skills`；AlterLab `https://github.com/AlterLab-IEU/AlterLab-Academic-Skills`；GPTomics `https://github.com/GPTomics/bioSkills`（固定 commit 见 6.1 表） | 逐文件源码审计对象（均 MIT） |
| 测序与组学公共库 | NCBI SRA `https://www.ncbi.nlm.nih.gov/sra`；NCBI E-utilities `https://www.ncbi.nlm.nih.gov/books/NBK25501/`；ENA `https://www.ebi.ac.uk/ena/browser/home`；ENA Portal API `https://www.ebi.ac.uk/ena/portal/api/`；MGnify `https://www.ebi.ac.uk/metagenomics/`；MetaboLights `https://www.ebi.ac.uk/metabolights/`；Metabolomics Workbench `https://www.metabolomicsworkbench.org/`；PRIDE `https://www.ebi.ac.uk/pride/`；PubChem `https://pubchem.ncbi.nlm.nih.gov/`；GBIF `https://www.gbif.org/` | 公共元数据连接器与实测探测目标 |
| 文献元数据 API | OpenAlex `https://openalex.org/` 与官方文档 `https://docs.openalex.org/`；Crossref REST `https://api.crossref.org/` 与说明 `https://www.crossref.org/services/rest-api/` | `source.openalex.works` 与 `source.crossref.works` |
| 地理空间与公共地球观测平台 | STAC 规范 `https://stacspec.org/`；Element 84 Earth Search `https://earth-search.aws.element84.com/v1`；Planetary Computer STAC `https://planetarycomputer.microsoft.com/api/stac/v1`；Copernicus Data Space STAC `https://stac.dataspace.copernicus.eu/v1`；NASA CMR `https://cmr.earthdata.nasa.gov/`；Google Earth Engine `https://earthengine.google.com/` 与 GEE 静态 STAC `https://storage.googleapis.com/earthengine-stac/`；QGIS `https://qgis.org/`；USGS Landsat `https://www.usgs.gov/landsat-missions`；ESA Copernicus Sentinel-2 `https://sentinel.esa.int/web/sentinel/missions/sentinel-2` | STAC 连接器白名单、地理 `implemented` 预处理与 `planned` GEE/QGIS 边界说明 |
| 本机容器参照镜像仓库 | `quay.io/qiime2/qiime2:2026.10`（digest `sha256:8a2d14be88c39c22b605ace8aa3abd0adf3564f1c371df7baddbf6783b67188b`） | 仅作 OCI 摘要参照记录，本机实机运行用 micromamba conda 前缀未用 Docker |

## 附录 A：开源许可证原文见证（MIT 三份 + BSD-3-Clause 夹具一份）

以下许可证文本直接读取 GitHub 官方 `/license?ref=<commit>` API 返回的 LICENSE 文件原文（三家 `spdx_id` 均为 `MIT`）及仓库内已核验上游 SHA-256 的 `q2-dada2` 夹具 JSON 中的 `license_text`（BSD-3-Clause），未做任何删节。这些文本用于许可证见证与合规存档；各 skill 的具体借鉴与代码重写关系见第 6 章及 `preset-runner/THIRD_PARTY_NOTICES.md`。
### A.1 K-Dense-AI/scientific-agent-skills — MIT License

- 固定 commit：`157fc7be3a4b6784821be0b58fa19d69b26990e0`；SPDX：`MIT`；官方 LICENSE URL：https://github.com/K-Dense-AI/scientific-agent-skills/blob/157fc7be3a4b6784821be0b58fa19d69b26990e0/LICENSE.md ；原始下载 URL：https://raw.githubusercontent.com/K-Dense-AI/scientific-agent-skills/157fc7be3a4b6784821be0b58fa19d69b26990e0/LICENSE.md
```text
MIT License

Copyright (c) 2025 K-Dense Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### A.2 AlterLab-IEU/AlterLab-Academic-Skills — MIT License

- 固定 commit：`ef837de0630953922228d16e20f41ca160a8c187`；SPDX：`MIT`；官方 LICENSE URL：https://github.com/AlterLab-IEU/AlterLab-Academic-Skills/blob/ef837de0630953922228d16e20f41ca160a8c187/LICENSE ；原始下载 URL：https://raw.githubusercontent.com/AlterLab-IEU/AlterLab-Academic-Skills/ef837de0630953922228d16e20f41ca160a8c187/LICENSE
```text
MIT License

Copyright (c) 2026 AlterLab Creative Technologies Laboratory

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### A.3 GPTomics/bioSkills — MIT License

- 固定 commit：`d91ed3d563019e649dc854c56ccd62551359488a`；SPDX：`MIT`；官方 LICENSE URL：https://github.com/GPTomics/bioSkills/blob/d91ed3d563019e649dc854c56ccd62551359488a/LICENSE ；原始下载 URL：https://raw.githubusercontent.com/GPTomics/bioSkills/d91ed3d563019e649dc854c56ccd62551359488a/LICENSE
```text
MIT License

Copyright (c) 2026 GPTomics

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### A.4 官方 `q2-dada2` 测试夹具 — BSD 3-Clause License

- 来源仓库：https://github.com/qiime2/q2-dada2 ，固定 commit：`8bbf5158d6c71b37b57a0e1f6e2b1cb69b9e96d7`；`license_spdx`：`BSD-3-Clause`（来源路径 `q2_dada2/tests/data/...`，由 `fetch_benchmark_fixtures.py` 按仓库 LICENSE 获取核验）。
```text
BSD 3-Clause License

Copyright (c) 2016-2026, QIIME 2 development team.
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this
  list of conditions and the following disclaimer.

* Redistributions in binary form must reproduce the above copyright notice,
  this list of conditions and the following disclaimer in the documentation
  and/or other materials provided with the distribution.

* Neither the name of the copyright holder nor the names of its
  contributors may be used to endorse or promote products derived from
  this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```
