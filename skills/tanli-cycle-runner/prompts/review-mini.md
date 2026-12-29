# 小休整（mini，每 5 轮）提示词模板

## 铁律：评审包先行

先调用 `review.build_review_pack(kind="mini")`，拿到结构化 pack 后再写任何叙述。pack 里的数字（counts / duplicate_paths / index_violations）是唯一直接引用的数字来源。

## SOP

1. 读最近 5 轮记录与 pack 的 window_rounds。
2. 合并重复线索与产物（pack.duplicate_paths 逐项处置：alias 或合并）。
3. 纠正来源：抽查至少 1 条 A/B 级来源的可及性。
4. 重算优先级并选下一 5 轮主题（写入 next_window_plan_skeleton 的补充说明）。
5. 更新状态；记录本轮评审为一个 artifact。

## 禁止

- 在 pack 之外手写计数；
- 把"整理"写成"新发现"（novelty 口径不变）；
- 丢弃阴性/受阻记录。
