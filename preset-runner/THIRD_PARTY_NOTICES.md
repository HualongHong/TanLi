# THIRD_PARTY_NOTICES — preset-runner 与 tanli-preset-analyst

本文件记录本工程直接或间接引用、改写、借鉴或内置夹具的第三方项目出处、固定版本/commit、许可协议全文与具体借鉴/修正范围。所有引用仅使用公开官方渠道，不使用任何盗版或绕过访问控制的来源。

## 1. QIIME 2 官方 `q2-dada2` 测试夹具（BSD-3-Clause）

- 夹具 ID：`q2_dada2_upstream_sample_seqs_paired_v1`
- 上游仓库：https://github.com/qiime2/q2-dada2
- 上游 commit：`8bbf5158d6c71b37b57a0e1f6e2b1cb69b9e96d7`
- 许可证：`BSD-3-Clause`
- 存放方式：`preset-runner/tests/fixtures/q2_dada2_paired_fixture.json`（每个 `.fastq.gz` 记录上游 URL、`.gz` SHA-256、解压后 SHA-256 与 base64 内容；运行时离线解码并逐文件核验哈希，不访问网络）。
- 使用范围：仅测试夹具；扩增子主算法由官方 QIIME 2 2026.10 `q2-cutadapt`/`q2-dada2` 插件原生执行。
- 基准差异声明：上游该 commit 的期望文件（18 ASV / 243 non-chimeric）来自旧版 DADA2；官方 QIIME 2 2026.10.1 在本机两次独立运行稳定产出 17 ASV / non-chimeric 合计 241（含全零 BLANK 列保留）。本工程如实报告两版本差表，不篡改上游 golden 文件，也不硬编码凑 18/243。

### BSD-3-Clause 许可证原文（来自上游夹具仓库 LICENSE）

```text
BSD 3-Clause License

Copyright (c) 2016-2026, QIIME 2 development team.
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this
  list of conditions and the following disclaimer.

* Redistributions in binary form must reproduce the above copyright notice,
  this list of conditions and the following disclaimer in the documentation
  and/or other materials provided with the distribution.

* Neither the name of the copyright holder nor the names of its
  contributors may be used to endorse or promote products derived from
  this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## 2. 三个参考的 GitHub MIT 技能项目

以下三个项目均以固定 commit 通过 GitHub 官方 API（`api.github.com/repos/<owner>/<repo>/license?ref=<commit>`）核实 SPDX 为 `MIT` 并下载许可证原文。吸收其工程/方法经验时已逐条纠正经 QIIME 2 2026.10 实测验证的错误，具体修正点如下：

### 2.1 `K-Dense-AI/scientific-agent-skills`（MIT，固定 commit `157fc7be3a4b6784821be0b58fa19d69b26990e0`）

- 参考路径：`skills/qiime2-amplicon/`
- 许可证原文来源（GitHub API 返回 `html_url`）：https://github.com/K-Dense-AI/scientific-agent-skills/blob/157fc7be3a4b6784821be0b58fa19d69b26990e0/LICENSE.md
- SPDX：`MIT`

借鉴与纠正记录：
- 借鉴：V2 三列绝对路径 manifest、流式 R1/R2 read ID/长度/Phred+33 ASCII 核验、引物前缀匹配率、全新输出目录与 commands 审计、`qiime tools validate --level max`、保留率分母区分。
- 纠正（对照 QIIME 2 2026.10 本机 `--help` 与源码验证）：其硬编码 2026.7 版本检查改为 `2026.10` 家族前缀（patch 版本逐插件如实记录）；`q2cli` 检查在 2026.10 已变为 `rachis-cli`；其 cutadapt 命令未显式传 `--p-times`（依赖 `--help` 默认 1）；本机 2026.10 `--help` 实测 `--p-times` 默认值为 1（非无默认），本实现为锁定 provenance 显式参数而强制显式传 `--p-times`（默认 1）并核对 `--help` flags，绝不把策略约束误述为上游默认值已删除。

许可证全文：

```text
MIT License

Copyright (c) 2025 K-Dense Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### 2.2 `AlterLab-IEU/AlterLab-Academic-Skills`（MIT，固定 commit `ef837de0630953922228d16e20f41ca160a8c187`）

- 参考路径：`skills/bioinformatics/alterlab-qiime2-amplicon/`
- 许可证原文来源（GitHub API 返回 `html_url`）：https://github.com/AlterLab-IEU/AlterLab-Academic-Skills/blob/ef837de0630953922228d16e20f41ca160a8c187/LICENSE
- SPDX：`MIT`

借鉴与纠正记录：
- 借鉴：标准库 zipfile 只读解析 `.qza` `metadata.yaml` 与 `provenance/**/action/action.yaml`（本实现额外加 zip-slip/符号链接/单一顶层目录保护）、显式 R1/R2 配对思路。
- 纠正：其 `feature-table summarize` 使用 `--m-sample-metadata-file`（2026.10.1 正确参数为 `metadata` → `--m-metadata-file`，已本机 `--help` 核实）；其 `make_manifest.py` dict 推导在重复 sample_id 时静默覆盖，本实现重复即抛 `DUPLICATE_SAMPLE_ID_IN_MANIFEST` / `DUPLICATE_OR_MISSING_DIRECTION_FILE`。

许可证全文：

```text
MIT License

Copyright (c) 2026 AlterLab Creative Technologies Laboratory

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### 2.3 `GPTomics/bioSkills`（MIT，固定 commit `d91ed3d563019e649dc854c56ccd62551359488a`）

- 参考路径：`microbiome/ (qiime2-workflow, diversity-analysis, differential-abundance, taxonomy-assignment 等)`
- 许可证原文来源（GitHub API 返回 `html_url`）：https://github.com/GPTomics/bioSkills/blob/d91ed3d563019e649dc854c56ccd62551359488a/LICENSE
- SPDX：`MIT`

借鉴与纠正记录：
- 借鉴：语义类型与 provenance 纪律、`#q2:types` 防止整数型分类 ID 被当连续协变量、抽平静默丢弃低深度样本风险（`dropped_samples` 显式列出并与库大小规则核对）、QIIME Shannon 为 log2（bits）与 Hill q=1=2^H 换算（已在本实现以 `1e-6` 容差交叉核对）、PERMANOVA 必须配 `betadisper`（本实现调用 `vegan::betadisper` + `permutest`）、DA 多方法共识不合并 p（ANCOM-BC2 默认 Holm 改显式 BH，`diff_robust` 显式开启并核对切片存在，ALDEx2 用 Welch `test='t', paired.test=FALSE` 对应 `we.eBH`）、相对丰度不等于绝对细胞量、稀疏表 DESeq2 零均值陷阱。
- 文献分歧处理：引物切除默认 QIIME cutadapt 去引物 vs 部分教程 trim-left；分类器全长 NB vs 区域匹配分类器；抽平必要性（McMurdie & Holmes 2014 vs Schloss 2024 等文献观点并列呈现，不静默一刀切）。

许可证全文：

```text
MIT License

Copyright (c) 2026 GPTomics

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 3. SILVA 144 官方预训练朴素贝叶斯分类器（V4-515f-806r）

- 官方下载源：https://www.arb-silva.de/fileadmin/silva_databases/current/QIIME2/2026.7/SSU/V4-515f-806r/uniform/SILVA_144_SSURef_NR99_uniform_classifier_V4-515f-806r.qza
- DOI：10.82364/144/SSU/Ref-NR99/QIIME2/2026.7/V4-515f-806r/uniform
- 版本与引物：SILVA 144，`V4-515f-806r`，训练器声明引物 `GTGYCAGCMGCCGCGGTAA-GGACTACNVGGGTWTCTAAT`；官方 README 声明训练 QIIME 2 版本 `2026.7.0`。
- 文件大小 `79326205` 字节，MD5 `683a71dcd81ce90d724add22d2ad4d0f`，SHA-256 `796ce01687375fe76a3b61fbafdb82d4da2be809c28bbac3ad16db462e8e7f86`。
- 签名核验：通过隔离 `GNUPGHOME`（不自动取钥）导入官方文档公布的公钥（指纹 `01877A6A3933ED067EA5B8C3F3A26EDEDB5A4596`），执行官方 `qiime tools signature-verify` 验证签名 `SILVA-Pipeline-Official` 通过（exit=0）。该 `.qza` 存放在仓库外 `~/.cache/tanli-preset-analyst/silva/`，绝不打包进 Git 或技能发布包。
- 分类器本体由 QIIME 2 官方 `classify-sklearn` 加载执行（本工程不反序列化未知来源 pickle）；SILVA 数据使用请遵循 SILVA 官方条款（https://www.arb-silva.de/ ）并引用 DOI。

## 4. EPA Method 6020B（ICP-MS QC 标准规则包）

- 来源：U.S. Environmental Protection Agency, Method 6020B (Revision 0, 2014), *Inductively Coupled Plasma-Mass Spectrometry*（美国联邦政府公开方法文件）。
- 规则包：`preset-runner/rulepacks/EPA6020B_2014.json`；其中 `source: "standard"` 条目均从官方 PDF（SHA-256 `24b95fda53e2cdd29fb09786388397312f79e74e7b8321d71c793876c7200580`）逐页提取文本核对章节号、页码与英文原句；MS/MSD/ICS/DUP/IS/RINSE 补充限值明确标 `source: "lab_sop"`，绝不冒称 EPA 固定限值。

## 5. 运行时开源包许可概览

- Python 3.12 科学栈（仓库外 uv venv）：numpy、scipy、pandas、statsmodels、scikit-learn、rasterio、pyarrow、h5py、jsonschema、lxml、matplotlib、PyYAML、hypothesis、pytest、pypdf 等（各自 BSD-3-Clause / Apache-2.0 / MIT / PSF 等宽松开源许可证，仅通过 `uv.lock` 锁定安装到仓库外 venv）。
- R 4.5 包：官方 QIIME 2 conda 环境自带 `mgcv`、`vegan`、`ANCOMBC`、`decontam`、`jsonlite`；外部 R 扩展环境 `lavaan`、`DHARMa`、`piecewiseSEM`、`lme4`、`ALDEx2`、`xcms`、`mzR`、`MSnbase`、`mvtnorm`、`MASS`（多为 GPL-2/GPL-3，作为独立子进程调用，不与 Python 技能源码静态链接；技能发布包不含任何 R 代码或第三方包二进制）。
- 官方 QIIME 2 2026.10 发行版（`qiime2` / `rachis`）：BSD-3-Clause（各插件许可证随 conda 环境 `conda-meta` 记录，724 个包已导出 `preset-runner/envs/qiime2-2026.10.lock.json`）。
