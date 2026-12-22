# tests/ 与手动评测脚本说明

本技能的测试目录**只放离线自动化测试**。任何需要真实 API key、调用外部模型或读取私有论文全文的脚本都不放在 `tests/` 中，也不由 `pytest` 自动执行。

## 一、离线自动化测试（CI 默认运行）

| 文件 | 覆盖内容 | 是否联网 / 需 key |
|------|----------|-------------------|
| `test_review_log.py` | `ReviewLog` 初始化、追加、版本对比、压缩 | 否 |
| `test_skill_pack.py` | `skill.json` 声明文件存在且非空、`SKILL.md` 入口引用完整、无私有样例回流 | 否 |
| `test_manual_scripts.py` | `scripts/run_*` 导入零副作用、无 key 在联网前中止、`--dry-run` 不回显私有文本 | 否（显式屏蔽 `.env` 加载） |

在本技能目录执行：

```bash
# 隔离 venv 中只需 pytest
python -B -m pytest tests -q
```

测试不需要 `DEEPSEEK_API_KEY`、不读取真实 `.env`、不使用 `local-data/` 中的真实论文；`test_manual_scripts.py` 使用临时目录中的合成字符串验证边界。

## 二、手动付费评测脚本（`scripts/`）

原先位于 `tests/` 下的 `test_phase1_example1.py` 等临时脚本已迁移并改写为通用入口：

| 脚本 | 用途 | 默认本地输入 |
|------|------|--------------|
| `scripts/run_phase1.py` | 阶段一：初步理解与苏格拉底审问 | `local-data/tanli-idea-inquisitor/examples/example1.txt` |
| `scripts/run_phase2.py` | 阶段二：WOS 检索式与创新点验证设计 | `local-data/.../inputs/innovation_statement.md` |
| `scripts/run_phase3.py` | 阶段三：结构审查 | 同 `example1.txt` |
| `scripts/run_phase4.py` | 阶段四：语言审查 | 同 `example1.txt`（默认前 8000 字） |
| `scripts/run_final.py` | 综合最终评审报告 | `local-data/.../inputs/final_inputs.md` |
| `scripts/run_end_to_end.py` | 五阶段串联 + 本地追加式日志 | 同 `example1.txt`（5 次连续 API 调用） |
| `scripts/run_vision.py` | 从 docx 提取首张图做视觉输入测试 | `local-data/.../examples/example2.docx` |

`<...>` 均指 `local-data/tanli-idea-inquisitor/`。这些路径全部位于仓库根被忽略的 `local-data/` 下；也可以通过 `--paper`、`--innovation-file`、`--inputs-file`、`--docx` 指定其他本地文件。

### 1. 先跑无密钥 `--dry-run`

```bash
# 在本技能目录执行；只检查本地文件和提示词组装，不打印论文内容、不联网、不写输出文件
python scripts/run_phase1.py --dry-run
python scripts/run_phase2.py --dry-run
python scripts/run_end_to_end.py --dry-run
python scripts/run_vision.py --dry-run
```

### 2. 确需真实模型调用时

1. 在隔离 venv 中安装依赖：`python -m pip install -r requirements.txt`（含 `openai`、`python-dotenv`、`python-docx`、`pytest`）。
2. 准备本地 `.env`：可复制技能目录 `.env.example` 为 `.env`，或复制仓库根 `.env.sample` 为根 `.env` 后填入 `DEEPSEEK_API_KEY`（技能 `.env` 优先，根 `.env` 补缺；真实 `.env` 权限设为 `600`）。
3. 运行脚本（示例）：

   ```bash
   python scripts/run_phase1.py --max-chars 12000
   python scripts/run_end_to_end.py --run-id review-v2
   ```

4. 输出默认写入 `skills/tanli-idea-inquisitor/outputs/manual/`（被根 `.gitignore` 的 `outputs/` 忽略），也可用 `--output` / `--log` 指定到 `local-data/` 下。**不要写回 `tests/` 或 `examples/` 根目录造成误提交。**

> 安全与合规提醒：这些脚本会把论文片段、创新点陈述或图片 base64 发给配置的模型服务（默认 `https://api.deepseek.com/v1`）。它们不属于终端用户安装的技能运行时，也不会进入发布 zip；调用前请确认未公开稿件允许发送至该服务商。

## 三、历史参考输出的去向

原先跟踪在 `examples/*_output.md`、`tests/*_output.md`、`examples/SAMPLE_INDEX.md` 和 `.docx` / 论文 `.txt` 的内容已**保留在本地**并移至仓库根：

- `local-data/tanli-idea-inquisitor/examples/`（原文档、txt、SAMPLE_INDEX 与示例输出）
- `local-data/tanli-idea-inquisitor/reference-outputs/`（原 `tests/` 下的参考输出）
- `local-data/tanli-idea-inquisitor/logs/`（原本地示例日志）

这些本地文件均已从后续 Git 跟踪中移除（状态表现为原路径删除）。注意：旧提交 `v0.1.0` 历史中仍含这些 blob，首次推送远端前必须按根目录 `docs/SECURITY.md` 处理。
