# TANLI 套件：待确认事项与下一步

> 本文件为入库的公开决策清单；日常开发日志与任务问题记录放本地忽略的 `dev-docs/`。

## 已解决

0. **首次远端推送与旧提交私有样例处理**（已解决 2026-12-22）：历史重建为干净根提交后推送到公开仓库 `github.com/HualongHong/TanLi`，私有样例 blob 未上传；pre-commit/pre-push 门禁持续运行。详见 `dev-docs/DEV_LOG.md`（本地）。
1. **技能命名与目录前缀**（已解决 v2026-11）：统一使用 `tanli-` 前缀 + kebab-case，废弃早期首字母必须属于 `{T,A,N,L,I}` 的规则。目录名、`skill.json.name`、分发技能名一致。
2. **Trail-Blazer 技能实现与规划**（已完成 v1.0.0）：规划文档留存于本地 `dev-docs/skills/tanli-trail-blazer/PLAN.md`（开发过程文档，不入库），入口与阶段提示词、纯标准库 `data_profile.py` / `trail_log.py`、离线测试和使用手册均已齐备。输入边界为 CSV/Excel（建议 ≤50 MB、≤10 万行），人类决策关口（G1、路径选择）已在 `SKILL.md` 明确。
3. **多平台分发格式与统一构建**（已解决 v0.1.0，并在本次整理加固）：目标平台 DSH / Kimi / TRAE / WORKbuddy 均为 SKILL.md 技能家族。由根目录 `build_plugin.py` 读取 `suite.yaml` 白名单单一源生成到 `dist/`，详见 `docs/PACKAGING.md`。
4. **技能源与本地开发/私有数据分层**（本次整理）：`skills/` 只存唯一源码；开发日志、`task_issues` 归 `dev-docs/`（不入库）；私有论文与历史评审输出归 `local-data/`（不入库）；手动付费评测脚本与离线 `tests/` 分离。

## 待确认 / 待展开

1. **套件复用定位与许可**
   - 当前元数据为 `license: Internal`，仅声明内部研究辅助工具；若计划上架 WORKbuddy 团队市场或公开发布，需要明确许可证、作者署名、示例授权与维护边界。
2. **PaperMind 工程的套件归属**
   - `PaperMind/` 是独立论文智能体工作流 Python 工程（11 阶段、18 Agent）。本次保持其目录与内部相对路径不变，并在 `suite.yaml` 标记 `packaged: false`，不预判其角色。
   - 可选方向：A. 保持独立工程；B. 抽取成熟能力为 TANLI 技能；C. 作为技能背后的执行引擎经 API 调用。未决策前不拆入 `skills/` 或 `libs/`。
3. **审稿技能的公开合成样例**
   - 现有 3 篇样例均为完整领域论文，已移至本地 `local-data/`。若希望开源仓库或发布包也能展示审稿效果，需要另行制作或取得授权的短篇合成样例（不含真实未公开实验结论），放在 `skills/tanli-idea-inquisitor/examples/` 并经白名单显式审核。
4. **四平台实机安装验收**
   - 当前平台包结构与既有构建器保持一致并通过 zip 结构/内容扫描测试，但本次未登录各宿主客户端重做安装验收。公开上架前需在 Kimi、DSH、TRAE、WORKbuddy 实机各做一次安装与触发冒烟。
5. **tanli-cycle-runner 运行配套（v0.1.0 遗留）**
   - CI 尚未纳入 `skills/tanli-cycle-runner/tests`（`.github/workflows/ci.yml` 不在本次开发边界内）；本地 `pytest -B skills/tanli-cycle-runner/tests -q` 全过。
   - 存储形态：JSON+JSONL 直存 vs 宿主平台存储服务（M1 已留抽象，未决策）。
   - B 轮（小休整）是否可配置跳过/是否计入周期；人类批准载体（消息/审批工具/签名文件）——M5 先定义 receipt 契约，载体待定。
   - feedback 六包（`dev-docs/feedback/archive/20261230/`）的 import-legacy 全量回归：目前以合成事故样例覆盖 DESIGN §5 #4–#13，尚未对六包原始资产跑 63 条断言级等价回归。

## 建议的下一步顺序

1. 把 `skills/tanli-cycle-runner/tests` 纳入 CI 矩阵，与既有三技能同列。
2. 实机冒烟四平台新发布包（含 cycle-runner 后重新构建的 zip）。
3. 决定是否公开套件（许可与合成样例）以及 PaperMind 的长期关系。
4. 做一次四平台真实客户端安装冒烟并记录兼容性结论。
