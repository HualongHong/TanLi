# preset-runner — tanli-preset-analyst 独立重型计算运行器

`preset-runner` 是 TANLI 新技能 `skills/tanli-preset-analyst/` 的独立计算工程（在 `suite.yaml` 的 `standalone_projects` 中登记，`packaged: false`），承载所有需要第三方科学栈或官方 QIIME 2 环境的重型计算。

## 设计边界

- 技能 `skills/tanli-preset-analyst/src/` **纯 Python 标准库、Python ≥ 3.8**，负责预检、契约校验、哈希绑定人类审批、连接器与治理/证据包/离线半自动演化，可单独离线打包发布。
- 本工程负责真实计算，**严禁 mock、伪造统计量或把抽平/未执行步骤写成已执行**：
  - 扩增子默认全流程调用**官方 QIIME 2 2026.10（`qiime2` 发行版 / `rachis`）CLI** 原生动作，产出并保留 `.qza` / `.qzv` 与 provenance DAG；注册的 `.qza` 与 `.qzv` 逐个执行 `qiime tools validate --level max`（线程池并行 6）；执行后自动对前 3 个通过校验的 `.qza` 运行 `qiime tools replay-provenance --usage-driver cli`（含 `--no-parse-metadata`、`--no-dump-recorded-metadata`、`--validate-checksums`）生成可执行重放脚本并通过 `bash -n` 语法与大小非空检查（不二次重放重型计算，报告中明确 `executed_replay_script: false`）。未抽平多样性敏感性分支在原表含零库样本时仅用 QIIME 原生 `feature-table filter-samples --p-min-frequency 1` 过滤正库样本计算并显式列出被排除 ID（原输入表不改，避免空样本间 Bray-Curtis `0/0=NaN`）。
  - 统计、分类、质控 R 计算通过固定 argv `Rscript --vanilla <script> <request.json> <out_dir>` 调用（`shell=False`、进程组超时 `SIGKILL` 清理、清密钥环境变量、继承离线代理环境）。
  - 表格与 Python 模型在 `uv` 锁定的 Python 3.12 虚拟环境中执行（numpy/pandas/scipy/statsmodels/scikit-learn/rasterio/lxml/jsonschema 等）。

## 三类外部运行时（全部位于仓库外）

1. **uv Python 3.12 venv**：`$HOME/.local/share/tanli-preset-analyst/venvs/py312`（`pyproject.toml` + `uv.lock`，`package = false`；`uv sync --frozen --offline` 可离线复现）。
2. **官方 QIIME 2 2026.10 conda 前缀**：`$HOME/.local/share/tanli-preset-analyst/envs/qiime2-2026.10`。
   - 严格按官方 distributions 仓库 commit `ed5d059310b881200166fd234d048a4332046ae3` 的 `rachis-qiime2-linux-64-conda.yml` 原样创建（YAML SHA-256 `6bcf2466c1ecde6669cf00e82511a4d3eae696be058ebf3961a5ca30b7199125`）。
   - micromamba 2.10.0 外部专用 rc 设置 `repodata_fns: ["repodata.json"]` 与 `ssl_verify: true`；**绝不往 QIIME 前缀额外 pip/conda 安装任何包**（Python 锁核验 724 个包全字段 `name/version/build/subdir/url/sha256/md5` 与 `conda-meta` 一致）。
   - 插件版本属 `2026.10` 家族（部分插件 patch 为 `.1`，逐插件真实版本在运行时记录）；各 action 与 tools 的真实 `--help` flags 缓存在外部 `qiime_cli_contract.json`，`QBridge` 每次组 argv 前核对 flag 存在（不匹配即抛 `PLUGIN_CONTRACT_MISMATCH`）。
3. **R 4.5 扩展前缀**：`$HOME/.local/share/tanli-preset-analyst/envs/r45-extra`（R 4.5.3，390 个 conda 包锁核验一致），与 QIIME 自带 Rscript 分工（`runner_config.json` 的 `r_env_map.by_script`）：
   - QIIME Rscript：`mgcv`、`vegan`、`ANCOMBC`、`decontam`、`jsonlite`（`gam_mgcv.R`、`vegan_diversity_checks.R`）。
   - R 扩展 Rscript：`lavaan`、`DHARMa`、`piecewiseSEM`、`lme4`、`jsonlite`、`ALDEx2`、`xcms`、`mzR`（`sem_lavaan.R`、`sem_piecewise.R`、`glm_ref_checks.R`、`amplicon_aldex2.R`、`lcms_xcms.R`、`mzml_mzr_check.R`）。

锁文件在 `preset-runner/envs/`：`qiime2-2026.10.lock.json`、`r45-extra.lock.json`、`environment_manifest.json`。

## 目录结构

- `src/tanli_preset_runner/`：运行器 Python 包（`plugin_base.run_plugin`、`QBridge`、`RBridge`、`cli.py`、20 个插件与 `plugins/__init__.py` 的 `PLUGIN_REGISTRY`）。
- `r/`：固定入口 R 脚本（只接受 JSON 请求文件 + 列名白名单 `assert_cols` + 反引号标识符 `bt()`，禁止拼接未校验 R 代码）。
- `qiime_helpers/read_artifacts.py`：仅在官方 QIIME 2 conda Python 内运行的 `.qza` 只读转换辅助（官方 `qiime2.Artifact` API / `biom.Table` / `ANCOMBC2SliceMapping` / `OrdinationResults`；绝不 pickle 反序列化未知文件）。
- `rulepacks/`：`lab_sop_synthetic.json` 与 `EPA6020B_2014.json`（`standard` 与 `lab_sop` 阈值来源逐条分离标注）。
- `envs/`：conda 锁文件与环境清单。
- `scripts/`：环境安装/锁导出、基准夹具获取、上游健康冒烟、端到端场景与目标验收脚本。
- `tests/`：离线自动化测试（`online_contract` 标记单独隔离）与官方 `q2-dada2` 夹具 JSON。
- `THIRD_PARTY_NOTICES.md`：第三方许可证全文、出处 commit、借鉴与纠正说明。

## 命令行入口

统一通过外部 uv venv Python 调用（`PYTHONPATH=preset-runner/src`）：

```bash
VENV_PY=$HOME/.local/share/tanli-preset-analyst/venvs/py312/bin/python
CFG=$HOME/.local/share/tanli-preset-analyst/config/runner_config.json
PYTHONPATH=preset-runner/src $VENV_PY -B -m tanli_preset_runner healthcheck --runner-config $CFG
PYTHONPATH=preset-runner/src $VENV_PY -B -m tanli_preset_runner verify-locks --runner-config $CFG
PYTHONPATH=preset-runner/src $VENV_PY -B -m tanli_preset_runner run-step --plan <run-plan.json> --output <out_dir> --runner-config $CFG
PYTHONPATH=preset-runner/src $VENV_PY -B -m tanli_preset_runner run-bundle --bundle <bundle_dir> --output <out_dir> --work-dir <work_dir> --runner-config $CFG
```

每次 `run-step` 产出：

- `run-result.json`：符合 `run-result-v1` Draft 2020-12 schema（`jsonschema` 全量校验 + 自哈希 `result_sha256`），`outputs` 只含已复制到 `<out_dir>/files/` 且重算 SHA-256/大小一致的文件；`.qza/.qzv` 在 `qiime_artifacts` 中记录 UUID、语义类型、动作列表、SHA-256 和 `qza_validation`（`--level max`）与 `replay_provenance`。
- `run-manifest.json`：含 `input_hashes`、`plan_sha256`、全部输出文件哈希与自哈希 `manifest_sha256`。

## 输入边界安全

- `run_plugin` 在调用插件前重算 `plan["inputs"]` 的实际内容哈希并与 `plan["input_hashes"]` 对比，不一致即 `INPUT_CONTENT_CHANGED` 拒绝。
- 差异丰度插件对 provenance 含 `rarefy`/`core-metrics` 的表或 preflight 输入检查非整数计数直接拒绝（`RAREFIED_TABLE_FOR_DA`）；抽平深度必须由用户显式给出（无 10000 隐式默认）。
- mzML 解析使用 stdlib `xml.etree.ElementTree.iterparse`（禁外部实体），base64 严格解码（`validate=True`），zlib 与字节长度逐块核验；并用 `lxml` 对照本地官方 `mzML1.1.1.xsd`（0 外部网络依赖）与 R `mzR` 做扫描数/级数/RT 范围交叉核对；QC 输出对照官方 `mzqc_schema.json`（Draft-07）全量校验，CV 名称/编号从缓存官方 `psi-ms.obo` 动态解析（不编造 accession）。
- 上游与第三方许可说明见 `THIRD_PARTY_NOTICES.md`。

## 离线验收、演化与端到端脚本

- **总验收脚本（仓库根以系统纯标准库 Python 运行）**：
  ```bash
  python3 -B preset-runner/scripts/verify_goal.py
  ```
  顺序执行全部 15 个验收记录（文档/Schema/三方一致与 25 个 planned 拒绝、三类环境与锁/CLI 契约/SILVA GPG、技能与运行器离线 pytest、live 上游健康、3 场景演化、4 条真实 CLI E2E、既有测试与 6 zip 打包/解压纯标准库冒烟、基线 SHA-256/AST/Git 守卫与末尾 `check_git_safety.py repo`）。全部通过退出码 0 且 `summary.json` `records` 全 `passed=true`。所有产物与完整子进程 stdout/stderr 日志写入已被 `.gitignore` 忽略的 `preset-runner/outputs/goal_verification/`。
- 离线测试统一经 `preset-runner/scripts/_offline_pytest_runner.py` 引导：在 import pytest 前阻断 IPv4/IPv6 出站 socket、清除 `API_KEY/TOKEN/SECRET/PASSWORD`、设置代理 `http://127.0.0.1:9`（`no_proxy` 为空）与禁自动取钥的隔离 `GNUPGHOME`。
- 单独脚本：
  - `python3 -B preset-runner/scripts/verify_evolution_scenarios.py --out <summary.json>`：纯标准库在临时副本真实回放 3 类演化场景并输出审批/回滚/拒绝证据 JSON。
  - `python3 -B preset-runner/scripts/live_smoke_connectors.py [health.json]`：显式联网的 6 连接器极小只读冒烟（上游宕机/限流记 `upstream_status: "degraded"` 且脚本恒退出 0，不把第三方故障混入离线测试）。
  - `<venv_py> -B preset-runner/scripts/run_e2e_scenarios.py`：默认不带 `--only` 运行 4 条真实技能 CLI E2E，写 `outputs/e2e_scenarios/e2e_summary.json`（`partial_run=false`）与各场景根 3 个 Schema 合法 JSON；开发调试可加 `--only 2,3` 与独立 `--out-dir`。
