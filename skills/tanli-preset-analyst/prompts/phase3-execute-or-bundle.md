# 阶段三：QIIME 2 / Python / R 受控执行与异机 Bundle 回传（execute-or-bundle）

目标：在锁定且隔离的运行时中真实执行 `RunPlan`，完整保留中间 `.qza/.qzv`、命令审计轨迹与哈希清单；或生成可在异机独立目录执行的 bundle。

## 执行纪律

1. 执行前门禁核对（CLI 自动强制，模型不得口头绕过）：
   - `plan_sha256` 自洽；所有输入文件/目录当前内容哈希与 `input_hashes` 完全一致；conda 锁文件与 `uv.lock`、runner 配置哈希未变。
   - 审批账本链完整，所有 `human_gates_required` 都有该 `plan_sha256` 的最新 `approve` 决策且 `selected_option_id` 非空。任一不满足即拒绝执行。
2. 进程隔离与超时：`runner_client` 以固定 argv 调用 `python_venv -m tanli_preset_runner run-step`，`shell=False`、`start_new_session=True`，超时杀整个进程组。子进程环境清除 `API_KEY/TOKEN/SECRET` 等变量并固定代理与线程数。本机无 Docker socket 权限，不声称具备内核容器隔离；需要强容器隔离的环境使用 `qiime_oci_ref`（按 digest 固定）异机运行。
3. QIIME 原生链检查点：
   - 每个 `.qza` 生成后执行 `qiime tools validate --level max`，记录退出码与产物 UUID/SHA-256。
   - `commands.json` 记录每次 QIIME 调用的完整 argv、退出码与耗时；`qiime-info.txt` 记录发行版与各插件真实版本（允许官方 patch 号如 `.0`/`.1` 不齐，只要求同属 2026.10 家族）。
   - 原生表导出只在边界点用 `qiime tools export`（标 `provenance_dropped_export`、记录父 `.qza` UUID 与 SHA-256），跨阶段传递一律用 `.qza` 保 provenance。
   - 最终产物用 `qiime tools replay-provenance` 做 DAG 重放验证并记录结果。
4. R 桥调用：按 `r_env_map` 选择 QIIME 环境自带 `Rscript`（`mgcv`、`vegan`、`jsonlite` 等）或 R 扩展环境 `Rscript`（`lavaan`、`DHARMa`、`piecewiseSEM`、`ALDEx2`、`xcms`、`mzR`），均以 `--vanilla` 独立进程运行并回传 `sessionInfo` 版本与真实 JSON/表格结果。公式由结构化 ModelSpec/SemSpec 编译并过列名白名单，禁止拼接未转义字符串进源码或 R 公式。
5. 异机回传（bundle 模式）：在目标机隔离目录用 `run-bundle`（仅使用 bundle 内嵌的 `runtime_bundle/src` 代码副本和外部锁定运行时）执行后，回到治理侧用 `import-results` 严格核验产物哈希与 `plan_sha256`。绝不允许手工把另一个 run 的文件拷进结果目录混过核验——哈希和计划绑定会拒绝。
