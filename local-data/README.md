# local-data/（本地私有数据，禁止提交内容文件）

本目录用于存放**不进 Git** 的本地私有样例与衍生材料。根 `.gitignore` 采用：

```gitignore
local-data/*
!local-data/README.md
```

因此只有本说明文件可以上传，其余目录和文件默认全部忽略；`scripts/check_git_safety.py` 还会拦截任何强制 `git add -f` 的非 README 路径。

## 审稿技能手动评测样例布局

`skills/tanli-idea-inquisitor/scripts/` 下的手动评测脚本默认读取：

```text
local-data/
└── tanli-idea-inquisitor/
    ├── examples/                       # example1.txt、example2.docx、example3.txt 等本地样例
    ├── inputs/                         # phase2 / final 手动评测所需的本地输入文本
    ├── reference-outputs/              # 历史参考输出（脚本不依赖，仅留档）
    └── logs/                           # 本地历史评审日志留档
```

所有手动脚本都支持 `--paper`、`--docx`、`--innovation-file` 或 `--inputs-file` 指定其他本地路径，也支持无密钥 `--dry-run` 检查输入组装（不打印文稿内容、不联网）。真实运行的输出只写入技能目录下被忽略的 `outputs/manual/`。

## 使用边界

- 未公开论文全文、作者信息、创新点草稿、WOS 检索回传题录、真实实验原始数据、模型评审输出：**只放 `local-data/`（或机器外部加密存储），不要提交**。
- 确需入库的示例必须是合成数据或已获公开授权的脱敏小片段，放在 `skills/*/examples/` 并控制在 1 MiB 内；大型或敏感样例即使加进 Git LFS 也不等于保密。
- 手动 API 评测会把输入内容发送给脚本配置的模型服务商（默认 DeepSeek API）。技能对话中的“本地隐私”约定**不等于**这些开发脚本零外传；运行前自行确认稿件授权与服务条款。
