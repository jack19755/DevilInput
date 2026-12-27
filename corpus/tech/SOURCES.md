# 技术语料构建记录

本批材料覆盖编程、系统、部署与运维表达。主要来源为官方简体中文文档，包含教程、常见问题和说明文字，不能代表真实的即时通信对话。术语表保留独立的文档频率，未作为句子拼进训练集。构建和校验仅依赖 Python 标准库。

## 来源、署名与变更

1. [Python 3.12.6 中文文档纯文本归档](https://docs.python.org/zh-cn/3.12/archives/python-3.12.6-docs-text.zip)，取自[官方归档目录](https://docs.python.org/zh-cn/3.12/archives/)。感谢 Python Software Foundation、文档作者及中文翻译贡献者。Copyright © 2001-2023 Python Software Foundation. All rights reserved. 其余声明见从该归档保留的 [COPYRIGHT-Python.txt](COPYRIGHT-Python.txt)。按[官方文档许可](https://docs.python.org/zh-cn/3.12/license.html)与[对应版本许可证](LICENSE-Python.txt)保留 PSF License Version 2 及历史声明。筛选教程、FAQ、库与语言参考、安装使用、扩展、术语等 457 份文档，去掉大多数示例代码与标记，合并断行、中文断句、过滤和去重。归档 SHA-256 为 `37563580c3d64d9198c1091a25382614a39b716b8ea5616cd935c27f66853787`。
2. [Kubernetes 网站贡献者与简中文档翻译者](https://github.com/kubernetes/website/tree/6328c9c8f33fb88f1aad816bc9e4911da9f3678b/content/zh-cn/docs/concepts)。取 1.34 分支提交 `6328c9c8f33fb88f1aad816bc9e4911da9f3678b`，限 concepts 下大于 3,500 字节、非目录页的 129 个 Markdown 文件。遵循 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，随附[许可原文](LICENSE-Kubernetes.txt)。每篇的相对路径、Git 对象 ID 和文件 SHA-256 列在 [kubernetes.json](kubernetes.json)。移除 YAML 头、翻译注释、围栏代码、导航、模板标记和链接目标，再做中文断句和去重。
3. [清华大学自然语言处理与社会人文计算实验室 THUOCL](https://github.com/thunlp/THUOCL/tree/a30ce79d895d01ab5132a5c74c29703ff7efb4cc)，使用 [THUOCL_IT.txt](https://github.com/thunlp/THUOCL/blob/a30ce79d895d01ab5132a5c74c29703ff7efb4cc/data/THUOCL_IT.txt)。Copyright (c) 2018 THUNLP，随附 [MIT 许可证](LICENSE-THUOCL.txt)。原表 16,000 行，筛选连续 2 至 12 个基本汉字，重复项保留最大 DF，按 DF 降序排列。输出无表头 TSV，第一列为词面，第二列为 **CSDN 博客中包含该词的文档数**，不能直接解释为输入频率。源表 SHA-256 为 `e8cd42c9f5559735fa3bfb91515cbe051f991efd4a803038a1d5c0da85af3526`。

本目录只包含构建工具、署名、许可和文件清单。仅对清单内正文进行本地研究。若分发改编材料，保留相应署名、许可、原始链接和修改说明，另核对例外标注。术语表单独提供，不认定所有词均为人工校对的技术术语。

## 划分与边界

| 来源 | 训练文档 | 开发文档 | 测试文档 | 训练句 | 开发句 | 测试句 |
|---|---:|---:|---:|---:|---:|---:|
| Python | 366 | 48 | 43 | 22,279 | 3,735 | 3,347 |
| Kubernetes | 104 | 14 | 11 | 4,741 | 728 | 504 |
| 合计 | 470 | 62 | 54 | 27,020 | 4,463 | 3,851 |

先按文档划分。Python 按文档相对路径中第一个英文句点前的部分分组，Kubernetes 按父目录分组。分别使用固定前缀 `technical-v1/` 和 `technical-k8s-9/`，取前缀加组名的 SHA-256 前八个十六进制字符，对 100 取余。0–9 分配给测试，10–19 给开发，其余训练。Kubernetes 目录簇大小差异大，依据各分区文档数量选定前缀，未用模型分数调节分组。

按段处理，保留含至少 6 个基本汉字、总长不超过 150 字符的句子。剔除 URL、邮箱标记、长数字串和疑似代码片段，保留正文中的普通技术名词和字母。跨所有分区按基本汉字序列去重，测试优先、开发其次、训练最后。合计 35,334 个不同汉字序列。排除了精确重复，仍可能有近义改写、专名、行内参数和格式残片。过滤不构成个人信息匿名化保证。

## 复现

在工程根目录执行。仅带 `--fetch` 时通过 HTTPS 下载固定来源，拒绝重定向并校验所有摘要。默认原始档案放系统临时目录，执行完自动清理。安装的键盘不会执行此脚本。

```sh
/usr/bin/python3 -IB corpus/tech/prepare.py --fetch
/usr/bin/python3 -IB corpus/tech/verify.py
```

默认输出 `build/corpus/tech.train.txt`、`tech.dev.txt`、`tech.test.txt` 和 `tech.terms.tsv`。如已使用 `--cache 目录` 保留来源文件，复跑时省略 `--fetch` 并指定同一目录即可离线核对。为避免改写已有数据，给 `prepare.py` 加 `--output 新目录`，再将该目录作为 `verify.py` 的唯一位置参数。验证脚本独立复核划分间重复、格式和 SHA-256。
