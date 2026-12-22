# TANLI 套件安全迁移指南

本文用于把开发环境迁移到新机器。**默认迁移内容只包含可入库的源码与配置模板，绝不把 `.env` 或私有论文打包进源码迁移包。**

> 旧版迁移说明曾建议把各目录 `.env`、开发记录和 37 MiB 私有论文塞进同一个 zip 并在新机解压，这会把密钥和未公开文稿扩散到备份介质中，现已废止。

## 1. 迁移边界

| 内容 | 默认迁移方式 | 说明 |
|------|--------------|------|
| Git 跟踪的源码、提示词、测试、文档、`suite.yaml`、脚本、hooks、CI | Git 克隆 / 干净提交归档 | 不包含被 `.gitignore` 排除的本地文件 |
| `.env`（真实 API key） | **不随源码包迁移**；在新机从 `.env.sample` 重新创建 | 只在本机受信任终端填写；POSIX 权限设 `600` |
| `dev-docs/`、`local-data/`（私有样例与历史评审输出） | 默认不迁移；确有需要时单独加密传输 | 必须确认论文授权，使用加密介质/端到端加密通道，不放进 Git 仓库提交路径 |
| `.venv/` | 不迁移 | 含绝对路径与平台二进制；当前仓库里的旧 `.venv` 是 Windows 布局（`Scripts/`、`Lib/`），在 Linux 不可直接用 |
| `dist/`、`outputs/`、`logs/`、缓存 | 不迁移 | 在新机重新构建/生成 |
| 本机 `.git/config`（如 `core.hooksPath`、远端地址） | 不随 git 跟踪文件迁移 | 新机上重新运行 `scripts/setup_git_hooks.py` |

**注意 `git bundle` / `git clone` 的历史**：bundle 和 clone 会携带被引用提交可达的全部历史对象。如果旧提交 `v0.1.0` 中的私有论文尚未做历史清理（见 `docs/SECURITY.md`），对含旧历史的仓库做 `git bundle` 仍会复制这些私有 blob；这种 bundle 本身必须按“含私有文稿介质”加密保管，不能当公开源码包发送。

## 2. 新机器前置软件

| 软件 | 用途 |
|------|------|
| Git | 版本管理与 hooks |
| Python ≥ 3.10（技能运行时 `src/` 支持 ≥ 3.8） | 仓库构建、安全脚本与技能测试 |
| `pytest`（装在各技能的隔离 venv 内） | 离线自动化测试 |
| R（可选，仅 PaperMind 部分分析） | 只在运行 PaperMind 时需要 |

## 3. 迁移步骤

### 3.1 获取干净源码

```bash
# 方式 A：从已确认干净的目标远端克隆（推荐）
git clone <你的远端地址> TanLi
cd TanLi

# 方式 B：在源机器对“已提交且清理过的提交”导出源码归档（不含 .git 与本地忽略文件）
# 在源仓库执行：git archive --format=zip --output=tanli-source.zip <已确认的干净提交>
# 目标机器解压后初始化 Git 或关联远端。
```

不要用临时 `zip` 命令直接打包整个工作目录再排除几个后缀——很容易漏带 `.env`、`.venv` 或 `local-data`。如确需打包工作树，应先运行 `python3 scripts/check_git_safety.py repo` 并仅打包该扫描覆盖的候选文件，且不要打包 `.git`。

### 3.2 启用 Git 钩子并核验 ignore

```bash
python3 scripts/setup_git_hooks.py
python3 scripts/check_git_safety.py repo
git check-ignore -v .env dev-docs/DEV_LOG.md local-data/example.docx
git check-ignore -v .env.sample .env.example   # 期望：无输出（模板不被忽略），退出码 1
```

### 3.3 重建本地密钥配置（按需）

```bash
cp .env.sample .env
# 编辑 .env 填入你自己的 DEEPSEEK_API_KEY；不需要调用 API 的功能可不填。
chmod 600 .env    # Linux / macOS / UOS；Windows 请限制 NTFS 文件 ACL 仅本人可读

# 如运行 PaperMind，可另参考 PaperMind/.env.example 在 PaperMind/ 下建 .env 并同样限制权限。
```

如果旧机器曾按旧指南生成过**内含真实 `.env` 的迁移 zip**：请按敏感文件处理，不要上传网盘/Git，迁移完成后彻底删除旧副本；若该 zip 曾经外发或脱离本人控制，立即轮换其中的全部 API key。

### 3.4 隔离虚拟环境与离线测试

以 `tanli-trail-blazer` 为例（在技能目录内操作）：

```bash
cd skills/tanli-trail-blazer
python3 -m venv .venv
# macOS / Linux：
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -m pytest -q
# Windows PowerShell 对应命令：
# .venv\Scripts\python -m pip install -r requirements.txt
# .venv\Scripts\python -B -m pytest -q
cd ../..
```

审稿技能离线测试（无需安装 `openai` 等运行包，也不需要 `.env`）：

```bash
cd skills/tanli-idea-inquisitor
python3 -m venv .venv
.venv/bin/python -m pip install pytest
.venv/bin/python -B -m pytest -q
cd ../..
```

只有确要运行 `skills/tanli-idea-inquisitor/scripts/` 的手动付费评测时，才在该技能 venv 中安装 `requirements.txt`，并确认本地 `local-data/` 样例与稿件授权。全仓库脚本测试与打包验证：

```bash
python3 -m pip install pytest   # 如已有隔离开发 venv，请在该 venv 中执行
python3 -B -m pytest scripts/tests -q
python3 build_plugin.py --check
python3 build_plugin.py
python3 scripts/check_git_safety.py dist
```

### 3.5 PaperMind（可选独立工程）

`PaperMind/` 不随技能发布包分发，按需在其目录创建独立 venv 并安装 `requirements.txt`（必要时 R 依赖见 `requirements-r.txt`），然后运行其自身测试。详见 `PaperMind/README.md` 与 `PaperMind/pyproject.toml`。

## 4. 平台插件迁移

终端用户的已安装技能目录不属于本开发仓库。迁移开发机后，直接用新构建的 `dist/` 包按 `docs/PACKAGING.md` 重新安装；同步方向始终是 **仓库源码/构建产物 → 宿主安装目录**，不要拿旧机器安装目录反向覆盖新源码。
