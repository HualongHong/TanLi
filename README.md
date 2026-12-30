# TANLI（探骊）学术研究技能套件

> 探骊得珠：深入探索，获取研究至宝。

**TANLI** 是一套面向学术研究者的 AI 技能套件，覆盖“数据探索 → 预设分析 → 周期执行 → 论文审稿”的完整研究链条。它以人机协作为核心：AI 承担数据盘点、结构化质疑与报告生成，关键判断始终由研究者做出。

## 套件能做什么

| 场景 | 使用的技能 | 说明 |
|------|-----------|------|
| 手握数据集，不知道能做什么研究 | `tanli-trail-blazer` | 自动完成数据画像与探索性分析，生成多个经得起反驳的研究计划供你选择 |
| 论文投稿前，想要严苛的独立评审 | `tanli-idea-inquisitor` | 以顶刊审稿标准，从创新点、文献独创性、行文结构到语言逐层审查 |
| 多模态数据要做契约化分析，全程可审批、可回滚 | `tanli-preset-analyst` | 原子预设统一接入、预检、人类审批与受控执行；重型计算外置到 `preset-runner`，结果带 provenance |
| 长程研究需要数十轮迭代且全程可审计 | `tanli-cycle-runner` | 长短轮交替的周期运行器：协议锁定、台账唯一事实源、守门谓词、双门禁验收、人工门控 |

### `tanli-trail-blazer` —— 数据探索与研究路径生成（开路）

- **输入**：数据集（CSV/Excel）+ 领域背景（建议）+ 约束条件（可选）
- **输出**：数据画像与质量分级、EDA 发现清单、3-5 个研究计划 proposal、选定路径的研究计划书
- **流程**：数据理解（含质量分级与处置决策）→ 自动 EDA（每条发现附统计证据与置信度）→ 路径生成（每个计划附“走不通的最强理由”压力测试）→ 你来选择、否决或要求重新生成 → 研究计划书
- 入口说明：[SKILL.md](skills/tanli-trail-blazer/SKILL.md)，使用手册：[docs/USAGE.md](skills/tanli-trail-blazer/docs/USAGE.md)

### `tanli-idea-inquisitor` —— 论文投稿前评审（审珠）

- **输入**：论文文稿 + 目标期刊名称 + 范文 10 篇以内（可选）
- **输出**：动态评审日志 + 最终评审报告（四个维度 1-5 分评级，综合建议：大修 / 小修 / 可投稿）
- **流程**：苏格拉底式审问（多角色批判性质询，凝练创新点）→ 文献独创性验证（WOS 检索式 + 题录对比表格）→ 行文结构审查（对标目标期刊）→ 语言精准度审查（只标注不代写）
- 入口说明：[SKILL.md](skills/tanli-idea-inquisitor/SKILL.md)，使用手册：[docs/USAGE.md](skills/tanli-idea-inquisitor/docs/USAGE.md)

### `tanli-preset-analyst` —— 多模态预设数据分析（仙姑）

- **输入**：测序 / 质谱 / 光谱 / 地理 / 统计建模等多模态数据 + 分析请求
- **输出**：原子预设执行结果（`.qza`/`.qzv` 与 provenance）、JSON 契约报告、带哈希链的审批账本
- **流程**：`catalog` 查预设（21 个已实现 + 25 个仅有契约的规划预设）→ `preflight` 离线预检 → `plan` 物化运行计划 → G1/G2/G3 人类审批 → 受控执行或异机 bundle；重型计算（QIIME 2 2026.10、R 4.5 等）全部外置到独立工程 `preset-runner`，`planned` 预设只报 `PRESET_NOT_IMPLEMENTED`，绝不输出假结果
- 入口说明：[SKILL.md](skills/tanli-preset-analyst/SKILL.md)，使用手册：[docs/USAGE.md](skills/tanli-preset-analyst/docs/USAGE.md)

### `tanli-cycle-runner` —— 长短轮研究周期运行（轮转）

- **输入**：cycle config（预注册锁定）+ 目标与判据 + 数据门禁档案（涉及外部数据时）
- **输出**：append-only 事件台账、轮次索引、计算式审计报告、process/science 双门禁验收、不可变快照、可独立重算的交接包
- **流程**：协议锁定 → 短轮执行（五步记录 + 产物哈希同事务）→ 长轮综合（只综合不新开）→ 每 5/20 轮评审包纠偏 → 周期 Gate（双门禁 + 人类决策，默认停止）
- 入口说明：[SKILL.md](skills/tanli-cycle-runner/SKILL.md)，使用手册：[docs/USAGE.md](skills/tanli-cycle-runner/docs/USAGE.md)，合成演示：`python3 skills/tanli-cycle-runner/examples/run_demo_cycle.py`

## 典型工作流

```text
数据集
  └→ tanli-trail-blazer：探索数据禀赋 → 选择研究路径 → 研究计划书
       └→ tanli-cycle-runner：按研究计划驱动长短轮执行（台账/门禁/审计全程留痕）
            └→ tanli-idea-inquisitor：严苛审稿 → 修改 → 再审（日志记录每轮变化）
```

两个技能通过“研究计划书 / 论文文稿”自然衔接：trail-blazer 的计划书可作为 idea-inquisitor 审问的靶子。

## 仓库架构（参考 LangHuan 的单源多产物模式）

TANLI 是纯技能型套件（无模型供应商卡片、无 MCP 服务），因此只借鉴 LangHuan 的单源构建、清单白名单、脚本与测试分层、密钥扫描和 CI 门禁，不照搬它的宿主设置卡片与重型共享依赖，也不在仓库根目录复制各平台技能副本。

```text
TanLi/
├── README.md / AGENTS.md      # 套件说明 / Agent 与开发约定（均入库）
├── suite.yaml                 # 成员、版本、平台与打包白名单（唯一清单来源）
├── build_plugin.py            # 从 skills/ 构建四平台七个 zip → dist/
├── skills/                    # 成员技能唯一源码目录（统一 tanli- 前缀）
│   ├── tanli-trail-blazer/
│   ├── tanli-idea-inquisitor/
│   ├── tanli-preset-analyst/
│   └── tanli-cycle-runner/
├── scripts/                   # 安全扫描、Git 钩子安装脚本及仓库测试
├── .githooks/                 # pre-commit / pre-push（版本化管理）
├── .github/workflows/ci.yml   # Linux / Windows / macOS 离线测试、构建与安全扫描
├── docs/                      # 入库的设计、打包、安全与迁移文档
├── PaperMind/                 # 独立附属 Python 工程（保留原相对路径，不进技能包）
├── dist/                      # 本地生成的发布包（不入库）
├── dev-docs/                  # 本地开发日志、交接与 task_issues（不入库）
└── local-data/                # 本地私有文稿、测试输入与历史评审输出（不入库，仅 README 入库）
```

源 `SKILL.md` 保持无 YAML frontmatter；构建器根据 `skill.json` 与 `suite.yaml` 按目标平台注入 frontmatter，并生成对应包清单。请勿手工修改 `dist/` 中的生成物。

## 构建与平台安装

`dist/` 不入库，安装前需先克隆源码本地构建：

```bash
git clone https://github.com/HualongHong/TanLi.git
cd TanLi
python3 build_plugin.py --check   # 校验清单、声明文件、白名单与待打包内容安全
python3 build_plugin.py           # 构建全部平台到 dist/（Windows 可用 python）
```

### 快速安装（Agent 可照此执行）

以 Kimi Code 为例，安装全部 4 个技能只需三步：

```bash
# ① 构建（见上）
python3 build_plugin.py

# ② 解压到本机共享技能目录（macOS/Linux）
python3 -m zipfile -e dist/tanli-kimi-v0.1.0.zip ~/.agents/skills/
#    Windows PowerShell 等价命令：
#    py -3 -m zipfile -e dist\tanli-kimi-v0.1.0.zip "$env:userprofile\.agents\skills"

# ③ 验证安装：应列出 4 个 SKILL.md，缺少任何一个即安装不完整
ls ~/.agents/skills/tanli-*/SKILL.md
```

安装后即可直接调用，例如“请使用 tanli-trail-blazer 探索这份数据”。各技能的一句话用法见包内 `README-INSTALL.txt`。

### 各平台产物

| 平台 | 产物（`dist/`） | 使用方式 |
|------|-----------------|----------|
| Kimi | `tanli-kimi-v0.1.0.zip` | 含 4 个技能目录，解压/复制到 `~/.agents/skills/`（或项目级技能目录），Kimi Code 自动识别 |
| DSH (DeepSeek Harness) | `tanli-dsh-v0.1.0.zip` | 插件市场布局（`.agents/plugins/marketplace.json` + `plugins/tanli/`）；解压后推到你自己的插件仓库，在 DSH 中添加仓库地址安装 |
| TRAE | `tanli-trae-trail-blazer-v0.1.0.zip`、`tanli-trae-idea-inquisitor-v0.1.0.zip`、`tanli-trae-preset-analyst-v0.1.0.zip`、`tanli-trae-cycle-runner-v0.1.0.zip` | 每个 zip 根目录直接含 `SKILL.md`，在 IDE 中逐技能导入本地 zip |
| WORKbuddy | `tanli-workbuddy-v0.1.0.zip` | `connector-meta.json` + `skills/`，按团队插件上架流程提交审核 |

平台格式细节与白名单规则见 [docs/PACKAGING.md](docs/PACKAGING.md)。平台格式沿用仓库现有构建器的约定，尚未在本次整理中逐一重做宿主商店实机验收。

## 开发、测试与手动评测

技能运行时提示词和 `src/` 工具只依赖 Python 标准库。离线自动化测试只需 `pytest`，在隔离虚拟环境中安装，不要装进系统全局 Python：

```bash
python3 -B -m pytest skills/tanli-trail-blazer/tests -q
python3 -B -m pytest skills/tanli-idea-inquisitor/tests -q
python3 -B -m pytest scripts/tests -q
```

- `skills/*/tests/` 只放**离线测试**：不读取真实 `.env`、不调用外部 API。
- `skills/tanli-idea-inquisitor/scripts/` 放**手动付费评测脚本**（原 `tests/test_phase*_example1.py` 等）：默认读取本地忽略的 `local-data/` 样例，输出写入被忽略的 `outputs/manual/`。支持 `--dry-run` 无密钥自检；真实运行会把论文片段发送给脚本配置的模型服务商，执行前须确认稿件授权。详见该技能 `tests/README.md`。
- `PaperMind/` 是独立 Python 工作流工程，拥有自己的重依赖（见 `PaperMind/pyproject.toml`），请在其自身环境中测试，不随技能包分发。

## Git、上传与保密边界

### 应该入库（上传）

- `skills/` 下的 `SKILL.md`、`skill.json`、提示词、`src/` 工具、`docs/USAGE.md`、设计/规划文档和离线测试
- 明确为合成数据的示例：`demo_health.csv`（trail-blazer）和 `raw_data.csv`（PaperMind demo）
- `suite.yaml`、`build_plugin.py`、`scripts/`、`AGENTS.md`、公开文档、`.env.sample` 与 `.env.example` 占位模板
- Git 辅助文件：`.gitignore`、`.gitattributes`、`.editorconfig`、`.githooks/`、`.github/workflows/ci.yml`

### 必须只留本地（禁止上传）

- 所有真实 `.env`、`.env.*`（模板除外）、密钥/证书文件
- 未公开论文全文（`.docx`、提取的 `.txt`）、未公开创新点摘要、WOS 题录回传、真实实验原始数据
- 模型历史评审输出（`*_output.md`）、运行日志、`dev-docs/`、`local-data/`（除其 `README.md`）与 `PaperMind/outputs/`
- `.venv/`、`__pycache__/`、`.pytest_cache/`、`dist/` 等环境与构建产物

启用仓库自带的 Git 钩子并做安全检查：

```bash
python3 scripts/setup_git_hooks.py
python3 scripts/check_git_safety.py repo
```

- `pre-commit` 检查暂存快照；`pre-push` 检查本次将上传的**新 Git 对象**（包含历史提交中的 blob）。
- `.gitignore` 对已跟踪文件不会自动生效；本次整理已把私有样例移到本地忽略目录（下次 `git add -A` 时会记录这些路径的删除），不要再用 `git add -f` 加回。

### ⚠️ 首次推送到远端前必读（旧提交仍含私有样例）

当前本地只有初始提交 `eecc6b6`（tag `v0.1.0`），该历史提交里已经提交了 3 个 `.docx`（其中 `example2.docx` 约 37 MiB）、对应论文 `.txt` 全文、样例索引和评审输出。**即使新提交把它们从目录中删除，只要旧提交或 tag 可达，push 时 Git 仍会把这些 blob 上传到远端。**

因此 `pre-push` 会拦截携带这些历史对象的新远端首次推送。推任何远端前请先决定：

1. **要推公开仓库**：先备份本地仓库，再在明确授权下清理/重写 Git 历史（包括处理旧 tag），生成不含私有 blob 的新历史后再推送。
2. **只推私有仓库**：确认论文版权/作者授权及远端访问控制允许存放这些内容后，也只推送指定分支，避免 `git push --all --tags` 顺带推上旧 tag；是否使用 `--no-verify` 由你显式决定。

本次整理**没有**擅自重写历史、创建提交、添加远端或推送。详细说明见 [docs/SECURITY.md](docs/SECURITY.md)。

## 使用要点与隐私声明

- **关键决策在你**：数据是否可用、走哪条研究路径、灰色文献是否构成威胁——技能给出结构化证据，最终由你决定。
- **标准严苛**：评级以顶刊为基准，3 分代表“存在明显问题”，不提供鼓励性评分。
- **覆盖率自检**：进入结论阶段前检查探索覆盖是否充分，不足时明示而非匆匆下结论。
- **多轮迭代**：维护追加式日志，修改数据或论文后可对比历史版本变化。
- 技能提示词要求模型在当前对话上下文内处理文稿/数据、不主动外传，日志只记录数据指纹或评审记录；但宿主模型本身与开发用手动 API 脚本的实际数据流向取决于你所使用的宿主与服务条款，请按机构合规要求选择模型入口。

## 许可与声明

TANLI 为内部研究辅助工具（元数据 `license: Internal`）。技能产出为决策辅助草案，不构成研究结论，也不替代正式同行评审。
