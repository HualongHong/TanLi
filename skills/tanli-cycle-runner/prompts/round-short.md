# 短轮（S 轮）提示词模板

本轮类型：S（短轮探索）。轮号与类型以 round index 为准，不以文件名推断。

## 执行步骤

1. 读取 `engine.plan_round(round_id)` 的规格（required_sections / constraints / forced_kind）。若 forced_kind=counter_or_organize，本轮只能做反证/整理并记录 blocked 原因。
2. 涉及外部数据时先查 data gate：blocked/missing 数据集只能选 audit / sensitivity / negative 模板。
3. 写一个微任务：一个可证伪问题 + 真实动作（检索/计算/审读）。
4. 按五步写 canonical 记录（record_path 由 index 指定）：

## 五步结构（缺一步不得关闭）

1. **目标回溯与覆盖审计**：本轮服务哪条路线/哪个缺口；是否偏离阶段；基线是什么。
2. **发现与证据状态**：每条发现含证据等级（受控词表）、否证条件、不确定性/样本量、类别（positive/negative/process）。
3. **异常与支线**：新异常或异常状态更新；最值得保留的异常；未追踪支线。
4. **缺口池与选择**：候选缺口与本轮选择理由。
5. **下一轮目标与路线指纹**：下一轮目标、完成判据、路线 ID / 父路线 / 与父路线差异 / 关键假设 / 状态 / 重启条件。

## 关闭

调用 `engine.close_round(...)`：产物文件必须先真实存在；登记与 close 同一事务。novelty=False 仅在确实无新增时声明。
