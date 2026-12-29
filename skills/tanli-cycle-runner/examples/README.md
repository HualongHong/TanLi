# 合成演示：20 轮长短轮周期

`run_demo_cycle.py` 在纯标准库环境下跑通一个 **20 轮合成周期**（4 短 + 1 长，第 10/20 轮重规划，每 5 轮小休整），全程由 Cycle Runner 工具驱动，无任何手工账本：

```bash
python3 examples/run_demo_cycle.py            # 临时工作区
python3 examples/run_demo_cycle.py --out /tmp/demo  # 指定工作区
```

演示覆盖的范式要点：

- cycle config 预注册锁定（config_sha256）；round index 每条轮次恰好一条 canonical 记录；
- 单轮事务：产物（真实文件重算 sha256）与 `round.closed` 一次提交；
- L 轮只综合、R 轮重规划；第 6 轮演示**数据门禁**（blocked 数据必须走 audit 降级模板）；
- 第 5/10/15/20 轮生成 mini/anchor **评审包**（数字全部重算）；
- 周期末 `audit.run_audit` + `acceptance.acceptance` 双门禁 + 不可变快照；
- 合法终态示范：process met + science 0 validated（负结果一等公民）。

退出码 0 = 全部检查通过；输出摘要中的数字全部来自 audit/acceptance 重算。
