# 周期 Gate 提示词模板（cycle 末执行，之后默认停止）

## 双门禁

调用 `acceptance.acceptance(events, index, cfg, root, claims)`，把两个字段**原样并列**呈现：

- **process_acceptance**：覆盖/结构/账本/引用/单一 state hash/config 锁定。met 只说明"流程被执行且可审计"。
- **science_acceptance**：逐 claim 状态与证据等级。validated_count=0、全 limited 都是合法输出。

**禁止把 process met 写成"问题已解决"；禁止为通过验收而调低判据**（判据改动只能走 amendment + 人类批准回执，并体现在 Gate 报告的版本字段中）。

## Gate 报告必须包含

1. 范围与方法：cycle 起止轮次、节奏实际执行 vs 配置期望。
2. pack 重算数字：产物/决策/异常/更正计数（直接引用 pack/audit 字段）。
3. 最强 claim 清单（含限制与重启条件）与全部被否证/休眠的路线。
4. 守门谓词汇总：G01–G06 与 claim lineage violation 的处置记录。
5. 数据缺口清单：blocked/missing 的 owner 与重启条件。
6. 决策建议：**继续 / 重定向 / 暂停 / 停止**（按预锁定判据计算 met/not_met，附理由与反方证据）。
7. 显式声明：**本周期结束，不自行开启下一周期**；人类确认前仅登记 await。

## 快照纪律

Gate 报告登记前创建 snapshot；报告、验收、closure 引用同一 source_state_hash。此后的任何修订走新快照 + correction，不覆盖本报告。
