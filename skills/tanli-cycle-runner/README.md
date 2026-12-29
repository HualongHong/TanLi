# tanli-cycle-runner（轮转）

TANLI（探骊）学术研究技能套件成员：**长短轮交替自动化研究周期的流程治理技能**。

把"可证伪的一轮 → 真实产物与哈希 → append-only 台账 → 长短轮周期性纠偏 → 人工门控"固化为可执行运行器：

- **协议先行**：cycle config 预注册锁定（hash + amendment 版本链）；节奏可配（默认 4 短 + 1 长、每 20 轮重规划、周期末 Gate）。
- **台账为唯一事实源**：append-only 事件 + 哈希链 + 事务提交 + 崩溃恢复；state 只是可重建投影。
- **单轮最小闭包**：无产物指针不得关闭；L 轮只综合硬拒新开；blocked 数据必须走 audit/sensitivity/negative 降级模板；连续无新增强制反证并留痕。
- **守门谓词 G01–G06**：proxy/CI/因果/缺失≠0/阴性保留/外部独立性，结构化字段判定。
- **计算式审计与双门禁**：数字全部重算；process gate 与 science gate 分字段互不背书；0 validated 合法。
- **人类门控**：预算/伦理/对外动作只登记 await 并阻塞推进；周期末默认停止，下一周期须显式回执。
- **快照与交接**：快照只增不改；交接 manifest 可独立重算，单一 source_state_hash 贯穿。

纯 Python 标准库（≥3.8），离线。入口见 `SKILL.md`，使用见 `docs/USAGE.md`，合成 20 轮演示见 `examples/run_demo_cycle.py`。
