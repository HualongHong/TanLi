# examples/（公开样例目录）

本目录位于技能源码中，用于存放**明确可公开的合成或已授权脱敏小样例**说明。

当前状态：

- **没有入库的真实/未公开论文文稿**。原先的三篇完整论文（`.docx` 和 `.txt`）、含题目的 `SAMPLE_INDEX.md` 以及历史评审输出已移至仓库根本地忽略的 `local-data/tanli-idea-inquisitor/`。
- **本技能运行时发布包不包含 `examples/`**：使用技能只需用户提供自己的文稿与目标期刊。
- 根 `.gitignore` 全局忽略 `*.doc` / `*.docx` / `*.pdf`；表格数据默认忽略，仅放行 `examples/` 或 `fixtures/` 下不超过 1 MiB 的 CSV/TSV 小样例。Git 安全钩子还会拦截强制 `git add -f` 的 Office/PDF 文档。

如未来补充公开测试样例：

1. 必须是合成文本或已获版权/作者授权的公开材料，去除作者、单位、未公开基金与致谢等身份信息；短篇优先，不要放 37 MiB 级原稿。
2. 在 `examples/README.md` 登记来源、授权/合成依据与用途。
3. 若希望随技能发布包分发，再在根 `suite.yaml` 对应成员的 `include_files` 中**逐个显式添加**并运行 `python3 build_plugin.py --check`。未列入白名单的文件只留在源码仓库，不会进包。

本地私有测试输入的默认存放位置见仓库根 `local-data/README.md` 与 `../tests/README.md`。
