# 阶段四：证据包导出、review 门禁与离线半自动演化（evidence-and-evolve）

目标：用结构化检查给结果做质量裁决，生成可追溯证据包，并以“人类批准才晋升、可回滚”的方式吸收失败教训。

## Review 与证据包

1. 先运行 `review` 生成 `review_report.json`（及仅供阅读的 `.md`）。向用户解释时遵循：
   - `outcome` 只由结构化字段决定；`NOT_EVALUABLE` 不算 `PASS`（会让 `outcome` 成为 `WARN_HUMAN` 或更差）。
   - 哈希不符、Schema 失败、跨计划混入、安全门禁失败 → `BLOCK`（`export-evidence` 拒绝导出）；其他失败 → `NEEDS_REWORK`；存在 WARN/NOT_EVALUABLE → `WARN_HUMAN`。
   - 即使有人在备注 Markdown 里写“PASS”或把 `NEEDS_REWORK` 放在别的上下文，也不会改变机器判定。
2. 运行 `export-evidence` 导出证据包，核对并汇报：
   - `n_observations`（观测行数）与 `n_experimental_units`（独立实验单元数；技术重复不算独立样本，未知如实为 `null`）。
   - 效应量与 CI（自然尺度 back-transform 注明）、多重检验方法与实际族大小。
   - `assumptions.passed / failed / not_evaluable` 三清单，`stress_tests`（实际跑过的敏感性变体与结果）和 `sensitivity_consistency`。方向冲突时 `sensitivity_consistency=direction_disagrees` 且 claim `confidence` 已下调（`downgraded`），文字中必须如实告知两个方向各自结果。
   - `methods_factual_zh.md` 只列真实执行步骤与真实版本（如 QIIME 各插件实际 patch 号、mgcv/lavaan/xcms 版本）和真实排除记录；`.qza` provenance 被 `export` 丢弃的位置明确标注。
3. 数据治理：使用 `policy-check` 核验来源许可（非商业 NC / 相同方式共享 SA / 禁止再分发）、敏感坐标泛化与小单元抑制（注明启发规则非完整合规保证）；撤回来源写入 SQLite 墓碑后旧缓存不得继续使用，并列出受影响下游 `run_id`。

## 离线半自动演化（绝不线上自改主仓库）

1. 触发来源：evolve 事件日志中的重复错误码、预检误杀/漏杀统计或 review FAIL 模式，形成候选假设 `hypothesis_zh`。候选以 **unified diff** 提出，禁止直接改生产目录。
2. 禁区与回放前门禁（`check-diff` / `replay` 第一步强制执行）：
   - 只能修改 `src/` 或 `r/` 下既有代码文件（禁新建/删除/重命名文件）。
   - 碰 `benchmarks/`、`golden/`、`evaluator/`、`tests/`、`policy.py`、`http_transport.py`、`fingerprint.py`、`state_machine.py`、`decisions.py`、`evolve.py`、`setup_envs.py`、`verify_goal.py` 等一律回放前拒绝，`replay_executed=false`。
   - diff 里新增 `pytest.skip`/`xfail`/`eval(`/`exec(`/`shell=True` 或删除 `assert` 一律拒绝；文件数与改动行数有硬上限；`hunk` 行数与上下文行必须逐字匹配。
3. 回放：在临时目录副本打补丁，用 pristine 评分器与 golden 跑可见用例 + 外部隐藏扰动种子用例，并验证回放前后候选树和评分器/golden 哈希均未变化。只对可见样例硬编码过拟合的候选会在隐藏种子失败且 `status=replay_failed`，不得晋升。
4. 发布门禁（两次人类确认 + 原子指针 + 回滚）：
   - 第 1 次人类审批：`evolve approve --gate EVOLVE_CANARY --plan-sha256 <candidate_plan_sha256> ...` → `evolve promote-canary` 生成不可变版本目录并原子切换 `canary` 指针（`stable` 保持不变）。
   - 第 2 次独立人类审批：必须先人工审查 canary 运行表现，再用新的 `EVOLVE_STABLE` 审批（`item_id` 绑定当前 canary `version_id`，且与第 1 次 `decision_id`/`record_sha256` 不同）→ `evolve promote-stable` 原子切换 `stable`。
   - 回滚：先算 `rollback-plan-hash`，人类审批 `EVOLVE_ROLLBACK` 后执行 `evolve rollback`。系统原子把 `stable` 与 `canary` 切回目标版本、把被回滚版本写入 `quarantined.json`（隔离版本拒绝被服务），并输出受影响 `run_id` 清单供人工复核。
5. 禁止模型自行执行 `git add/commit/tag/push` 或绕过 Git hooks。
