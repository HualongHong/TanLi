# Cycle Runner 长短轮交替研究周期运行技能

> 探骊执辔，Cycle Runner 轮转。长的是目标周期，短的是检查点。

## 技能概述

Cycle Runner 是 TANLI（探骊）学术研究技能套件下的**流程治理技能**：把"可证伪的一轮 → 真实产物与哈希 → append-only 台账 → 长短轮周期性纠偏 → 人工门控"这套长短轮交替自动化研究范式，固化为宿主可执行的周期运行器。它只做流程治理（台账、状态机、门禁、审计），不做领域分析、不代替科学判断、不执行外部行动。

与套件的关系：Trail-Blazer（开路）产出研究计划 → Cycle Runner 按计划驱动轮次执行 → Idea-Inquisitor（审珠）对周期产物做独立审稿。

## 使用场景

- 一项研究需要数十轮探索性/验证性迭代，且必须全程可审计、可交接、可复算。
- 担心长程自动运行退化为"轮次时钟"（形式合规、计数漂移、结论越界）。
- 多周期研究需要"续跑/重定向/停止"的显式人类门控与预锁定判据。

## 输入要求

1. **cycle config**（必须，JSON）：`cycle_id`、轮次范围、`microcycle_pattern`（如 `SSSSL`）、`replan_offsets`、`acceptance_criteria`（锁定后改判据须 amendment + 人类批准回执）。
2. **目标与判据**（必须）：goal prompt 引用、续跑/停止判据；它们进入锁定配置并参与 hash。
3. **数据门禁档案**（建议）：涉及外部数据时先建 gate（complete/partial/blocked/missing/unknown），blocked/partial 必须带可核查说明。

## 工作流程

### 阶段 0：系统提示词（自动注入）

每次会话启动加载 `prompts/system-prompt.md`：事件台账是唯一事实源，state 只是投影；所有计数由工具重算；process 通过 ≠ 科学成立；0 validated 是合法结果。

### 阶段 1：预注册（`cycle init`）

校验并锁定 cycle config（写入 `config_sha256`）。节奏默认 4 短 + 1 长、每 20 轮重规划（R 替代该位的 L）、周期末 Gate；全部参数可配。生成 round index：配置范围内每条轮次**恰好一条 canonical 记录**，过渡轮显式声明，禁止靠文件名推断类型。

### 阶段 2：短轮执行（S 轮）

按 `prompts/round-short.md` 的五步结构写 canonical 记录（目标回溯与覆盖审计 / 发现与证据状态 / 异常与支线 / 缺口池与选择 / 下一轮目标与路线指纹），每条发现带证据等级、否证条件与不确定性。随后调用 `engine.close_round` 关闭本轮：产物登记（真实文件重算 sha256/bytes）与 `round.closed` 在同一事务提交；**无产物指针、记录缺失、blocked 数据未走降级模板，一律拒绝关闭**。

### 阶段 3：长轮综合（L 轮）

按 `prompts/round-long.md`：只综合前 4 个短轮（`short_round_ids` 由索引给出），做证据升级/降级、路线继续/切换/休眠、矛盾清单；**不得新开主实验/新拟合**（引擎硬拒）。

### 阶段 4：小休整与重规划（每 5 / 20 轮）

- **mini（每 5 轮）**：`review.build_review_pack(kind="mini")` 先出结构化评审包（数字全部重算），模型只基于 pack 写叙述；合并去重、纠正来源、重算优先级。
- **anchor / R 轮（每 20 轮）**：`prompts/round-replan.md`——重读原始目标、覆盖矩阵、全历史查重、异常银行审查、至少 2 个新方向（至少 1 个来自未使用视角）、明确"不做什么"。

连续无新增达到阈值时，引擎强制下一轮换反证/整理并写 `stall.blocked` 事件，不空转。

### 阶段 5：周期 Gate（cycle 末）

按 `prompts/gate-cycle.md`：`acceptance.acceptance` 输出 **process gate 与 science gate 分字段**——process met 不代表科学问题已解决；claim 无状态只得 `not_evaluated`；`validated` 必经独立外部验证。**Gate 后默认停止，不自动开启下一周期**；继续/重定向/停止须人类确认并写回执。

## 数据门禁

进入涉及外部数据的路线前先查 gate。blocked/missing 数据集上的分析只能落在预定义模板（audit / sensitivity / negative）；blocked 路线消耗超过预算触发重规划或显式收束；数据到达按 `restart_condition` 触发路线重开审查。

## 守门谓词（结构化判定）

claim 进入台账前过守门谓词：G01 代理不得称实测、G02 阈值必带区间、G03 关联禁写因果、G04 缺失≠0、G05 阴性无证据升级不得翻转、G06 外部独立性站点/坐标查重。审计引擎把全部谓词作为周期验收的一部分重算。

## 审计与快照

`audit.run_audit` 输出全部重算数字（不接受手写 count）；`snapshots.SnapshotStore` 快照只增不改，报告/验收/closure 必须引用同一 `source_state_hash`；更正一律走新事件（`correction_of`/`supersedes`），不改历史。

## 隐私与安全

- 宿主/模型不得代行外部行动（邮件、采购、注册、投稿）；预算/伦理/对外动作只登记 `awaiting_human` 待办并阻塞推进。
- 台账与快照留在工作区内；导出交接包时经 `audit_manifest` 重算校验，不夹带未授权数据。

## 文件结构

```
src/
  cycle_config.py   # config 校验/锁定/amendment
  round_index.py    # 轮次索引（唯一事实源）
  ledger.py         # append-only 事件台账（事务/哈希链/恢复）
  state.py          # 可重建投影
  artifacts.py      # 产物/run manifest/canonical 治理
  gates.py          # 守门谓词 G01-G06
  data_gates.py     # 数据门禁状态机
  engine.py         # plan/close 单轮事务
  review.py         # mini/anchor 评审包
  audit.py          # 计算式审计
  acceptance.py     # process/science 双门禁
  snapshots.py      # 不可变快照
examples/run_demo_cycle.py  # 合成 20 轮周期全程工具驱动演示
```

详细使用见 `docs/USAGE.md`；合成演示见 `examples/README.md`。
