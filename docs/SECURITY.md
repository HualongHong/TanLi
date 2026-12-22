# TANLI 安全、保密与 Git 上传策略

本文区分三个不同问题：**进 Git 仓库**、**进终端用户发布包**、**数据是否会被发送到外部模型 API**。三者边界不同，不能混为一谈。

## 1. 三类内容清单

| 类别 | 典型内容 | 规则 |
|------|----------|------|
| 入库（可推送 Git） | `skills/` 提示词、`src/`、`skill.json`、`SKILL.md`、公开 `docs/`、`tests/` 离线测试、`scripts/` 工具、合成示例 CSV、`.env.sample` / `.env.example`、Git hooks 与 CI | `git add` 正常跟踪；仍须通过 `pre-commit` |
| 仅本地、不进 Git | `.env` 真实密钥、未公开 `.docx`/论文 `.txt`、创新点草稿、题录回传、真实实验数据、历史评审输出、日志、`dev-docs/`、`local-data/`（除 `README.md`）、`outputs/`、`dist/`、`.venv/` | `.gitignore` 默认排除；安全扫描器拦截 `git add -f` 强制入库 |
| 进发布 zip（比 Git 更窄） | 白名单中的 `SKILL.md`（按平台加 frontmatter）、`skill.json`、`README.md`、`prompts/`、`src/`、`docs/USAGE.md`，以及明确批准的合成示例 | `suite.yaml` 白名单；开发规划/需求/测试/手动脚本和一切私有样例不进包 |

## 2. 为什么单用 `.gitignore` 不够

1. **已跟踪文件不受 `.gitignore` 影响**：若某文件曾进过提交，之后把它写进 `.gitignore` 并不会停止跟踪，更不会从旧提交中删除。
2. **目录忽略优先于文件否定**：若写 `data/`，则 `data/` 整个目录被跳过，`!data/sample.csv` 不会生效。同理，根 `.gitignore` 若只写 `!examples/**/*.csv`，只覆盖仓库根的 `examples/`，覆盖不到 `skills/*/examples/` 和 `PaperMind/examples/`。本仓库已改为非目录锚定的 `!**/examples/*.csv` 等规则，并用安全扫描器自动验证。
3. **宽泛忽略会误伤源码**：原规则中的 `*credentials*`、`*secret*`、无锚点 `data/`、`protocol/` 可能屏蔽合法源码模块或测试夹具。现改为精确凭证文件名/扩展名 + 内容扫描，运行目录规则锚定到仓库根或 `PaperMind/` 根。
4. **强制添加可绕过 ignore**：`git add -f .env` 会绕过 `.gitignore`。因此必须由 `pre-commit` 直接检查暂存区快照（读取 index blob，而不是工作区文件，避免“检查后替换内容”的窗口）。

## 3. `.env` 与密钥卫生

- 根目录复制模板：`cp .env.sample .env`，再填入真实 key；PaperMind 也可参考 `PaperMind/.env.example`；审稿技能手动脚本可用 `skills/tanli-idea-inquisitor/.env.example`（也支持回退读根 `.env`）。
- 仓库中只允许 `.env.example` 和 `.env.sample` 两种模板名通过 `.git` 忽略例外；模板中只能保留空值或明显的 `your_...` 占位符。
- POSIX（Linux/macOS/UOS）下真实 `.env` 权限应为 `600`：`chmod 600 .env`。`repo` 模式的安全检查会扫描仓库内（不含 `.venv` 等）所有本地 `.env` 权限并在过宽时报错。
- 本次整理已将工作区现有 3 个 `.env`（根、`PaperMind/`、`skills/tanli-idea-inquisitor/`）权限从 `755` 收紧为 `600`，位置与内容均未改动。
- 安全扫描器只报告**文件路径、行号与规则名**，绝不输出疑似密钥原文。若怀疑真实密钥曾进入提交、日志或聊天窗口，应立即到服务商后台**吊销/轮换**，仅删除文件不足以消除泄露。

## 4. Git 钩子与 CI

安装/启用本地钩子（写入本机 `.git/config` 的 `core.hooksPath=.githooks`，不推送配置）：

```bash
python3 scripts/setup_git_hooks.py
```

**每次新克隆都必须重新运行一次**：`.git/config` 不会随 Git 上传；此外当源机器 `core.filemode=false` 时钩子可能以 `100644` 记录，该脚本会在 POSIX 系统上补齐 `chmod 755`，无需为了模式位去改全仓库 `core.filemode`。

| 门禁 | 检查对象 | 拦截内容 |
|------|----------|----------|
| `pre-commit` | `git diff --cached` 中新增/修改/重命名的 index 快照 | 非模板 `.env`、私钥扩展、`.docx/.pdf`、未批准表格数据、`local-data`/`dev-docs`/产物目录、>5 MiB 大文件、符号链接/gitlink、疑似密钥、冲突标记 |
| `pre-push` | 即将推送、且远端尚不具有的新 Git 对象（按 pre-push stdin 与目标远端已有 ref 计算排除集） | 上述全部问题，外加历史中的私有 `example*.txt`、`SAMPLE_INDEX.md`、审稿 `*_output.md` 等历史专属路径 |
| `repo` 命令 | 当前工作区若执行 `git add -A` 将纳入的全部文件（跟踪且仍存在 + 非忽略未跟踪）及关键 ignore 规则不变量 | 在暂存前预演；也用于 CI |
| CI（`.github/workflows/ci.yml`） | Linux/macOS/Windows 干净检出 | 离线 pytest、白名单构建、zip 安全扫描、仓库 `repo` 扫描（不读取任何仓库密钥） |

手动命令：

```bash
python3 scripts/check_git_safety.py repo
python3 scripts/check_git_safety.py staged
python3 scripts/check_git_safety.py dist
python3 scripts/check_git_safety.py history --rev HEAD                 # 检查 HEAD 全量可达历史
python3 scripts/check_git_safety.py history --rev HEAD --exclude-remotes  # 只看远端尚没有的历史对象
```

不要为了省事在 Git 全局或仓库里配置自动跳过钩子；`--no-verify` 只应在用户明确知情并授权的单次操作中使用。

## 5. 关键风险：旧初始提交 `v0.1.0` 仍含完整论文与评审输出

当前本地仓库只有一个提交 `eecc6b6`（分支 `main`，标签 `v0.1.0`）。这个初始提交已包含：

- `skills/tanli-idea-inquisitor/examples/example1.docx`、`example2.docx`（约 37 MiB）、`example3.docx`；
- 三篇论文对应的完整纯文本 `example1.txt`、`example2.txt`、`example3.txt`；
- 含论文题目的 `SAMPLE_INDEX.md`，以及 `examples/`、`tests/` 下的多份历史评审输出。

本次整理把这些本地文件**移动**到了 `local-data/`（原路径在工作区显示删除），但 **Git 提交对象不可变**：只要 `eecc6b6` 或指向它的 tag/分支可达，push 就会把旧 blob 一并发送给远端。推送一个只含“干净新提交”的分支，若其祖先仍是 `eecc6b6`，同样会上传这些 blob。

因此仓库启用了 `pre-push` 历史对象门禁，在上述旧提交首次被推向没有这些对象的远端时会失败并提示原因。你有两种处理路线：

### 路线 A：要推公开仓库（推荐先彻底清史）

1. 先在仓库外备份整个目录（含 `.git`）为仅本人可读的本地归档。
2. 在**明确授权**下重写/重建 Git 历史，使所有要推送的分支与 tag 均不含上述私有路径（及任何敏感文本）。可选方式：
   - 若不需要保留单一初始提交：从当前整理后的干净树创建全新的 orphan/root 提交，建立新 tag，丢弃旧 `v0.1.0` 标签；
   - 若需保留提交结构：用 `git filter-repo` 等专用工具按路径清除 blob，并处理/重打 tag。
3. 用 `python3 scripts/check_git_safety.py history --rev <新提交> --rev <新tag>` 验证零发现，并检查 `git rev-list --objects <ref>` 不再包含私有文件名。
4. 首次推送只推明确的分支和已检查的新 tag，先不要执行 `git push --all --tags` 把残留旧标签推上去。

> 历史重写会改变所有相关 commit hash，使旧克隆和旧 tag 失效；若未来仓库已与他人共享，必须先协调。任何 `commit` / 标签变更 / 历史重写均应由你明确指示后执行。

### 路线 B：只推访问受控的私有仓库

只有在确认以下事项后才考虑：

- 所有论文作者/版权方允许文稿（含未公开稿）存储在该托管服务与账号权限下；
- 远端为**私有**仓库，协作者范围明确，fork/Actions 日志权限受控；
- 你愿意让 `v0.1.0` 标签与旧 blob 一并存在于该私有远端。

若确认如此，可在推送时由你决定是否对单次命令使用 `--no-verify`，且务必只推明确目标（例如 `git push <remote> main`），不要使用 `--mirror` / `--all --tags` 意外带上其他本地分支或标签。一旦旧对象已存在于该远端，后续推送的 `pre-push` 会自动排除远端已有对象，只检查新增部分。

## 6. 论文隐私与外部模型 API 是两回事

`SKILL.md` 中的隐私约束作用于宿主 Agent 的对话与工具行为，但：

- 如果你使用的宿主模型本身是云端 API，论文片段本来就会发送给该模型服务商，是否合规取决于你选的宿主、部署方式（本地模型 vs 商业 API）和服务协议。
- 原 `skills/tanli-idea-inquisitor/tests/` 下的脚本会直接把 `example1.txt` 片段或 `example2.docx` 图片发给 DeepSeek API。技能 README 与旧样例索引记录此前已用 DeepSeek 模型做过端到端验证，说明这些样例内容历史上已通过外部 API 处理。若它们属于未公开受限稿件，建议立即核实当时调用的账号、服务条款、数据留存政策与论文授权范围。
- 新手动脚本全部改为显式 `scripts/run_*.py`，不再由 `pytest` 收集，也不再在导入时读取私有论文或实例化客户端；运行前请务必用 `--dry-run` 先确认输入路径和范围。
