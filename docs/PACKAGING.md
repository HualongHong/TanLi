# TANLI 多平台发布包构建（清单 + 白名单）

四个目标平台同属 `SKILL.md` 技能家族，共享 `skills/` 下的**唯一技能源**：

- `suite.yaml`：套件元数据、成员路径/版本、`include_dirs` / `include_files` 打包白名单、默认平台列表。
- `skills/<name>/skill.json`：单技能详细元信息、阶段提示词入口与工具路径。
- 根目录 `build_plugin.py`：读取上述清单，按平台适配 frontmatter 与目录布局，输出到 `dist/`。
- `scripts/check_git_safety.py`：提供统一的密钥/路径/大小扫描规则，构建时逐条目自检，`dist` 子命令再独立复检 zip。

旧的 `packaging/build.py` 已迁移为根目录 `build_plugin.py`（对齐 LangHuan 布局），`packaging/` 目录不再存在。

## 命令

```bash
python3 build_plugin.py --check                         # 只校验源、声明同步、白名单与内容安全
python3 build_plugin.py                                 # 构建 suite.yaml build.hosts 中全部平台
python3 build_plugin.py build                           # 同上（兼容子命令写法）
python3 build_plugin.py --host trae                     # 只构建 trae（可选 kimi / dsh / trae / workbuddy / all）
python3 build_plugin.py --output-dir /tmp/tanli-dist    # 自定义输出目录
python3 scripts/check_git_safety.py dist                # 独立扫描 dist/*.zip
python3 scripts/check_git_safety.py dist --allow-empty  # 允许空目录（仅用于测试场景）
```

构建使用固定 zip 时间戳（1980-01-01）、固定权限、排序条目与统一 UTF-8/LF 文本，因此同源重复构建字节一致，可直接比较 sha256。

## 平台格式与包结构

| 平台 | 产物 | 结构要点 | frontmatter | 安装/上架方式 |
|------|------|----------|-------------|---------------|
| Kimi | `tanli-kimi-v<套件版本>.zip` | 全部成员技能目录 `<skill>/` 平铺于包根（当前 4 个），另含 `README-INSTALL.txt` | `name/version/description/author/license/language` | 解压复制到 `~/.agents/skills/`（Windows：`%userprofile%\.agents\skills\`）或项目技能目录 |
| DSH (DeepSeek Harness) | `tanli-dsh-v<套件版本>.zip` | `.agents/plugins/marketplace.json` + `plugins/tanli/.codex-plugin/plugin.json` + `plugins/tanli/skills/<skill>/` | `name`（kebab）+ `description` | 解压为 git 仓库推到自有远端，在 DSH「插件」添加仓库地址 |
| TRAE | `tanli-trae-<skill去前缀>-v<套件版本>.zip` × 成员数 | 每技能一个 zip，`SKILL.md` 直接位于 zip 根 | `name` + `description` | IDE「设置 → 技能与命令 → 导入本地技能」逐技能上传 |
| WORKbuddy | `tanli-workbuddy-v<套件版本>.zip` | `connector-meta.json`（无 MCP/凭证字段）+ `skills/<skill>/` | `name` + `description` | 按团队插件审核流程提交 |

> 以上格式沿用仓库既有构建器的目标约定。本次架构整理保证了格式与包内条目稳定，但没有代替在四个真实宿主客户端中的安装验收；发布新版本前请做一次实机冒烟。

## 白名单与排除规则（安全默认）

每个成员在 `suite.yaml` 中显式声明：

- `include_dirs`：目录白名单，当前为 `prompts`、`src`。
- `include_files`：逐文件白名单，如 `SKILL.md`、`skill.json`、`README.md`、`docs/USAGE.md`；trail-blazer 额外包含合成样例 `examples/README.md` 与 `examples/demo_health.csv`。

采用白名单而非“扫描整个技能目录再排除黑名单”，带来以下硬约束：

1. **只放运行时所需内容**：
   - 放：`SKILL.md`、`skill.json`、`README.md`、`prompts/`、`src/`、`docs/USAGE.md`，以及明确批准的合成表格样例。
   - 不放：`tests/`、`scripts/`（手动评测脚本）、`docs/PLAN.md`、`docs/INITIAL_SPEC.md`、`docs/REQUIREMENTS.md`、`docs/loop_engineering/`、`requirements.txt`、`pytest.ini`、`task_issues/`、`DEV_LOG.md`、`logs/`、`outputs/`。
2. **私有样例不进包**：任何 `.env`（非模板）、`.docx`、`.pdf`、密钥文件、`example*.txt` 私有文稿、样例索引 `SAMPLE_INDEX.md`、历史评审输出 `*_output.md` 都禁止进入 zip；即使误加进 `include_files` 或 `git add -f`，构建校验也会失败。
3. **声明闭环校验**：`skill.json` 中声明的 `skill_doc`、`usage`、`entry.system_prompt`、所有 `phases[].prompt` 和 `tools[].path` 都必须存在且已纳入白名单；`skill.json.name` 必须与目录名一致，版本必须与 `suite.yaml` 一致；`SKILL.md` 源文件不得自带 frontmatter。
4. **包内内容扫描**：写入 zip 前，每个条目都通过密钥正则、大小上限（默认 5 MiB）和路径规则扫描；发现风险直接中止构建，且不打印命中的密钥原文。

因此：**`.gitignore` 管“哪些文件进 Git 仓库”，`suite.yaml` 白名单管“哪些仓库文件进插件 zip”**。前者允许入库的开发规划文档、测试和设计需求文档，不应随之进入终端用户的技能包。

## 新增成员技能

1. 在 `skills/` 下创建 `tanli-<kebab-name>/`，包含无 frontmatter 的 `SKILL.md`、`skill.json`（`name` 与目录名一致）、`prompts/`、`src/`（如有工具）、`docs/USAGE.md`。
2. 只添加**离线**单元测试到 `tests/`（不得自动消耗 API 额度）；付费手动评测脚本放 `scripts/`。
3. 在 `suite.yaml` 的 `members` 中增加条目、`version` 与精确的 `include_files` / `include_dirs`。
4. 如有平台专属 frontmatter 或元数据差异，优先扩展 `skill.json` 与构建器的 `_skill_md_for_platform`；新增平台才新增 `build_<platform>` 函数并登记到 `SUPPORTED_HOSTS`。
5. 运行：

   ```bash
   python3 build_plugin.py --check
   python3 -B -m pytest scripts/tests -q
   python3 build_plugin.py
   python3 scripts/check_git_safety.py dist
   ```
