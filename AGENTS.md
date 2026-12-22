# AGENTS.md — TANLI（探骊）仓库工作约定

> 适用于仓库根及所有子目录。本文件入库共享；本地开发日志和私有数据分别放 `dev-docs/` 与 `local-data/`，不要提交。

## 目录与职责

- `skills/<tanli-技能名>/`：各成员技能的**唯一源码目录**。不要在各平台目录复制维护技能源码。
- `suite.yaml`：成员清单、版本与发布包白名单的事实来源；成员名、目录名和 `skill.json.name` 必须一致，并统一使用 `tanli-` 前缀（kebab-case）。
- `build_plugin.py`：按 `suite.yaml` 白名单生成 DSH / Kimi / TRAE / WORKbuddy 发布包到 `dist/`。`dist/` 是生成物，不手改、不入库。
- `skills/*/src/`：技能运行时辅助代码，保持 Python 标准库实现；宿主通过 `SKILL.md` 调用。
- `skills/*/scripts/`：手动评测或开发辅助脚本，允许有第三方依赖，但不得在模块导入时联网、读取私有论文全文或发起付费 API 调用；`tests/` 中的测试运行也不得触发这些行为。
- `skills/*/tests/`：离线自动化测试。不得要求真实 API key，不得调用外部付费接口；CI 默认运行这些测试。
- `docs/`：入库的公开设计、使用、打包、安全与迁移文档。`docs/DEV_LOG.md`、交接文档和 `task_issues/` 不入库。
- `dev-docs/`：本地开发日志、交接记录与任务问题记录（已忽略，仅本地维护）。通用问题模板位于 `docs/templates/TASK_ISSUE_TEMPLATE.md`。
- `local-data/`：本地私有文稿、脱敏测试全文、历史模型输出和参考评审日志（已忽略，仅根目录 `README.md` 入库）。严禁把未公开论文全文或含未公开创新点的摘要放入 `skills/*/examples/` 或测试代码常量。
- `PaperMind/`：独立附属 Python 工程，保持其内部结构与依赖自成一体；未经明确决策不并入 TANLI 技能包（见 `docs/OPEN_QUESTIONS.md`）。

## 密钥与数据安全

1. `.env`、`.env.local`、`*.env`、私钥和凭证文件严禁入库；仅跟踪 `.env.sample` 与 `.env.example` 占位模板。不要在代码、测试、规划书或提交信息里写真实 key。
2. 仓库内 `.env` 权限应为 `600`（POSIX）。Agent 非必要不读取 `.env` 内容，更不能在回复或日志中输出其中的值。
3. 发布包采用白名单，禁止包含 `tests/`、规划/开发文档、真实 `.env`、`.docx`/`.pdf`、私有样例全文和历史评审输出。修改打包规则后必须运行：
   - `python3 build_plugin.py --check`
   - `python3 build_plugin.py`
   - `python3 scripts/check_git_safety.py dist`
4. 提交前门禁：`git config core.hooksPath .githooks`（或运行 `python3 scripts/setup_git_hooks.py`）。`pre-commit` 检查暂存快照，`pre-push` 检查即将上传的新 Git 对象（含历史提交中的敏感文件）。不要用 `--no-verify` 绕过门禁，除非用户明确批准且已确认目标仓库与数据权限。

## Git 操作授权

- 不主动执行 `git commit`、`tag`、`push`、历史重写、远端配置或 `reset`；需用户明确指示。
- 不做全仓库 `chmod` 或行尾重写；换行与二进制属性统一由 `.gitattributes` 管理。
- 已安装到用户目录（如 `~/.agents/skills/`）的技能属于活部署：只按“仓库源码 → 安装目录”方向、经确认后同步，不擅自从安装目录反向覆盖源码。

## 本地环境与验证命令

- 技能与仓库脚本基线：Python ≥ 3.8（仓库构建/检查脚本建议 ≥ 3.10）；不要向系统全局 Python 安装依赖，优先使用各技能 `.venv`。
- Linux/macOS 用 `python3`，Windows 可用 `python` 或 `py -3`；测试加 `-B` 避免产生字节码缓存。

```bash
python3 -B -m pytest skills/tanli-trail-blazer/tests -q
python3 -B -m pytest skills/tanli-idea-inquisitor/tests -q
python3 -B -m pytest scripts/tests -q
python3 build_plugin.py --check
python3 build_plugin.py
python3 scripts/check_git_safety.py dist
python3 scripts/check_git_safety.py repo
```

`PaperMind/` 有自己的重依赖测试栈（见 `PaperMind/pyproject.toml`），只在装好其依赖的环境中单独测试，不与上述纯标准库插件测试混跑。
