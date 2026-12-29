# Cycle Runner 使用手册

纯 Python 标准库（≥3.8），离线运行，无第三方依赖。宿主或脚本按下述 API 驱动；完整可运行示例见 `examples/run_demo_cycle.py`。

## 1. 预注册周期

```python
import sys; sys.path.insert(0, "src")
import cycle_config as cc

cfg = cc.freeze_config({
    "cycle_id": "cycle2",
    "project_round_start": 107,
    "project_round_end": 206,
    "microcycle_pattern": "SSSSL",       # 4 短 + 1 长
    "replan_offsets": [20, 40, 60, 80, 100],  # R 替代该位的 L
    "acceptance_criteria": ["100 条轮次记录"],
    "goal_prompt": "GOAL_PROMPT.md",
})
```

锁定后任何判据修改走 amendment（须 `reason` + `approved_by`）：

```python
cfg2 = cc.amend_config(cfg, {"replan_offsets": [20, 40, 60, 80, 100, 120]},
                       reason="新增窗口", approved_by="user@local")
```

## 2. 建索引与台账

```python
from round_index import RoundIndex, validate_index
from ledger import Ledger

idx = RoundIndex(cfg["cycle_id"])
# 每条轮次恰好一条 canonical 记录；record_path 由索引指定，不靠文件名推断
idx.add({"round_id": 107, "cycle_round": 1, "round_type": "S",
         "record_path": "rounds/ROUND_107.md", "status": "planned",
         "source_kind": "new"})
assert validate_index(idx, cfg) == []

ledger = Ledger("work/events.jsonl")   # append-only，哈希链，事务提交
```

## 3. 数据门禁（涉及外部数据时）

```python
from data_gates import DataGateBook
gates = DataGateBook()
gates.update("GlobalDB", status="blocked", round_id=0,
             explanation="公开库仅 metadata，无浓度数据", owner="agent")
gates.set_blocked_budget("GlobalDB", 10)  # blocked 路线轮次预算
```

blocked/missing 数据集上的分析只能在 `audit` / `sensitivity` / `negative` 模板内关闭轮次；数据到达且带 `restart_condition` 时 `reopen_triggers()` 返回待重开数据集。

## 4. 执行轮次（单轮事务）

```python
from engine import CycleEngine
engine = CycleEngine("work", cfg, ledger, idx, gates, stall_threshold=3)

spec = engine.plan_round(107)            # 类型/约束/forced_kind 由索引与配置推导
# 模型按 prompts/round-short.md 写 canonical 记录、产出真实文件后：
engine.close_round(107, record_path=spec["record_path"], summary="...",
                   artifact_paths=["artifacts/A-0107-01.csv"],
                   route_id="RT-X", novelty=True)
```

拒绝关闭的条件：无产物指针；记录文件不存在；L 轮 `new_experiment=True`；blocked 数据未走降级模板。连续 `stall_threshold` 轮 `novelty=False` 会写 `stall.blocked` 并强制下一轮换反证/整理。

## 5. 评审包（mini 每 5 轮 / anchor 每 20 轮）

```python
from review import build_review_pack
pack = build_review_pack(ledger.read_all(), idx, cfg, "anchor")
```

pack 内 counts / duplicate_paths / coverage 全部重算；叙述只基于 pack，数字可回指。

## 6. 审计、快照与双门禁

```python
import audit
from snapshots import SnapshotStore
import acceptance

result = audit.run_audit(ledger.read_all(), idx, cfg, "work")
store = SnapshotStore("work/snapshots")
snap = store.create("gate-206", {"note": "..."},
                    source_state_hash=ledger.state_hash(), timepoint=206)
final = acceptance.acceptance(ledger.read_all(), idx, cfg, "work",
                              claims=claims)   # process/science 分字段
```

对外部审计脚本可用 `audit.audit_source(path)` 静态检出硬编码 `pass`/`met`；交接 manifest 用 `audit.audit_manifest(manifest, root)` 独立重算。

## 7. 失败恢复

- 写入中崩溃：半行事件由 `ledger.recover()` 截断，链不断；
- 锁残留：超过 300 秒的陈旧锁自动清理；
- state 与台账不一致：`state.projection_matches(state, events, cfg)` 检出手工改写/滞后。
