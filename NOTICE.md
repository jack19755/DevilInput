# 混世魔王 · 模型与词库来源

本说明覆盖 2.2.0 随包发布的全部模型和词库，包括 1.6.0 的基础模型、1.7.0 的跨句模型及 2.0 和 2.1 的静态索引。1.8.0 沿用这些模型与数据，将已有只读统计词库的字频和搭配次数另外编码为 ngram.bin，供本地加速查询。项目程序及本项目编写的推断库按 GPL-3.0-or-later 发布，许可全文见 [COPYING](COPYING)。[项目发布页](https://github.com/jack19755/DevilInput/releases)提供与各版本对应的源代码。请选取与安装包相同的版本，查看 `neural/`、`lab/` 和 `corpus/` 中的编译、训练与数据处理脚本。

发行资源包括处理后的词表、统计结果和模型参数。第三方资料保留各自的版权和许可。下列机构及贡献者没有为本项目背书。IBus 和 OpenCC 由 Ubuntu 软件包提供。2.1 的静态资源按下列来源离线转换。

## 2.2 跨平台统计索引

Ubuntu 和 Windows 的 2.2.0 完整包、试打包与独立模型包均含相同的 22 份原始资源和 `desktop.bin`。本版沿用 2.1.0 权重和词库。构建时由 `core/statbuild.py` 将 `language.sqlite` 中的词频和搭配、`usage.json`、`characters.json`、`english.txt` 转为只读索引，保留相应来源及许可。两端都在本机完成推断和重排。

## 2.1 新增资源

- `lattice.bin` 由 `lab/build_lattice.py` 读取下节所列 libpinyin-data 2.8.1 的公开字词、读音及二元统计，并加入 ibus-libpinyin 流行语，构建读音树、转移索引及词频表。沿用下节的版权与 GPL-3.0-or-later 许可。运行时无需上游库。
- `english.txt` 由 `lab/build_english.py` 从系统 ibus-libpinyin 1.15.7 的公开英文词表中抽取长度至少三位的纯小写单词。Copyright 2012 Peng Huang、BYVoid，2012–2023 Peng Wu，GPL-3.0-or-later，见 COPYING。
- `characters.json` 由 `lab/build_characters.py` 将原字音表与 ibus-table 1.17.4-2 的 `data/pinyin_table.txt.bz2` 合并、去声调、去重并排序。原表 Copyright © 2008–2009 Yu Yuwei <acevery@gmail.com>，LGPL-2.1-or-later。见[许可全文](corpus/characters/LICENSE-LGPL-2.1.txt)。字音表中雾凇拼音部分沿用下文列明的许可。

## 2.0 新增词表

2026-12-28，项目用 `core/lexbuild.py` 将下列雾凇拼音字词表、读音、项目词频和常用回复合并、去重、转为支持全拼及首字母检索的 `dictionary.bin`。Ubuntu 版本另用 `lab/build_lexical.py` 生成兼容词序表 `lexical.bin`。该表来自项目静态读音词表和本机未经个性化的 libpinyin-data 2.8.1 与 ibus-libpinyin 流行语。上游 [libpinyin](https://github.com/libpinyin/libpinyin/tree/2.8.1) 版权归 Peng Wu（2006–2023）和 James Su（2002、2003、2006）及其他贡献者所有，采用 GPL-3.0-or-later，见 COPYING。兼容表不含用户配置或输入记录。两个平台的公共源码位于 core/。

## 字音与词频

- 感谢 iDvel 和雾凇拼音贡献者。项目使用 [rime-ice 固定版本](https://github.com/iDvel/rime-ice/tree/1b6b7d8f02889df9a7fb17e6597bcb4b3835c8f9/cn_dicts)的 [8105 字表](https://github.com/iDvel/rime-ice/blob/1b6b7d8f02889df9a7fb17e6597bcb4b3835c8f9/cn_dicts/8105.dict.yaml)和[基础词表](https://github.com/iDvel/rime-ice/blob/1b6b7d8f02889df9a7fb17e6597bcb4b3835c8f9/cn_dicts/base.dict.yaml)。[上游许可为 GPL v3](https://github.com/iDvel/rime-ice/blob/1b6b7d8f02889df9a7fb17e6597bcb4b3835c8f9/LICENSE)。本项目于 2026 年 12 月 26 日按词组标注读音、构建 `syllables.json`，于 12 月 27 日对二至四字词去重、合并多音词权重、量化和编码，生成 `phrase_prior.bin`。日期按 UTC 记录。转换方法见同版本源码的 `lab/prepare13.py` 和 `lab/phrase_prior.py`。
- 本项目整理的[网络用语](corpus/web/SOURCES.md)参考了 Peng Huang、BYVoid、Peng Wu 等贡献者维护的 [ibus-libpinyin 1.15.7 流行词表](https://github.com/libpinyin/ibus-libpinyin/blob/1.15.7/data/network.txt)，按 GPL-3.0-or-later 保留来源。项目另行编写了[生活短句](corpus/life/SOURCES.md)、技术词条和主题线索。
- 清华大学 THUNLP 的 [THUOCL_IT](https://github.com/thunlp/THUOCL/blob/a30ce79d895d01ab5132a5c74c29703ff7efb4cc/data/THUOCL_IT.txt)用于筛选技术词并提供文档频次参考。Copyright (c) 2018 THUNLP，[MIT 许可](corpus/tech/LICENSE-THUOCL.txt)。

## 1.7 跨句模型

`discourse.nn` 复用下列公开训练来源的离线分区，涵盖 LCCC-base、COIG、MOSS、HundredCV-Chat、CrossWOZ、OASST1、Tatoeba 及技术文档。项目保留记录内部的分句关系，经转简、过滤、去重、掩码预测、词义分类和量化生成权重。另编写 305 条双句提示用于同音消歧。训练不使用用户输入。源码中的 `corpus/local/discourse_train.tsv` 和 `lab/discourse_holdout.tsv` 分开用于训练和评测。

## 统计与神经网络训练

本项目对不同来源进行了选段、规范化、繁转简、去重、分区和注音。各代组件分别生成 `language.sqlite` 中的词频与搭配统计、`spelling.bin` 中的音节统计、`usage.json` 中的局部同音分类权重以及 `.nn` 神经网络权重。各组件的输入范围、用途和限制见 [MODEL.md](MODEL.md)。发行包不附外部原始对话、文档全文、用户输入记录或逐句训练分区。

| 来源及贡献者 | 项目采用的内容与处理 | 许可与署名资料 |
| --- | --- | --- |
| [Tatoeba 贡献者](https://tatoeba.org/en/downloads) | 选取普通话文字例句，规范化并统计短搭配。归档摘要见同版本源码 `lab/tatoeba_eval.py` | [CC BY 2.0 FR](https://creativecommons.org/licenses/by/2.0/fr/) |
| 清华 CoAI 的 Zhu 等人，[CrossWOZ](https://github.com/thu-coai/CrossWOZ/tree/df82c9fdff91b9b130f2d6b89110d3870ba6260e) 和 Köpf 等人，[OpenAssistant OASST1](https://huggingface.co/datasets/OpenAssistant/oasst1/tree/fdf72ae0827c1cda404aff25b6603abec9e3399b) | 筛选用户侧的中文请求与问题，排除系统回复及身份信息字段 | [Apache 2.0](corpus/chat/LICENSE-Apache-2.0.txt) · [处理说明](corpus/chat/SOURCES.md) |
| Jiaxin Duan、Fengyu Lu，[HundredCV-Chat](https://huggingface.co/datasets/Jax-dan/HundredCV-Chat/tree/cece0fa1b87a8c3fdb08a7c45852863fea7ddfab) | 筛选合成日常对话，去除角色标记和元数据 | [Apache 2.0](corpus/daily/LICENSE-Apache-2.0.txt) · [处理说明](corpus/daily/SOURCES.md) |
| 清华 CoAI 的 Yida Wang 等人，[LCCC-base](https://huggingface.co/datasets/thu-coai/lccc) | 从公开对话归档抽样、过滤和去重 | Copyright (c) 2020 lemon234071 · [MIT](corpus/chat17/LICENSE-MIT.txt) · [处理说明](corpus/chat17/SOURCES.md) |
| 北京智源人工智能研究院、Ge Zhang 等人，[COIG](https://huggingface.co/datasets/BAAI/COIG/tree/9f25758ec94f82762fb9c09a5c60e908cfb83632) | 提取合成师生对话中的学生问句及翻译指令，去除回答和构造提示 | BAAI 自有内容按 [Apache 2.0](corpus/assistant17/LICENSE-Apache-2.0.txt) 发布。第三方材料各有来源，包括 Unnatural Instructions，Copyright (c) 2023 Or Honovich，[MIT](corpus/assistant17/LICENSE-Unnatural-Instructions.txt)。详见[来源与权利说明](corpus/assistant17/SOURCES.md) |
| OpenMOSS-Team，[MOSS-002](https://huggingface.co/datasets/OpenMOSS-Team/moss-002-sft-data/tree/d530c921add4c7551b4e2309e0e7fe9468278311) | 从中文帮助类对话中抽取首问与追问，过滤模板和敏感内容 | [CC BY 4.0](corpus/extra17/LICENSE-CC-BY-4.0.txt) · [处理说明](corpus/extra17/SOURCES.md) |
| Python Software Foundation、文档作者与中文翻译贡献者，[Python 3.12.6 中文文档](https://docs.python.org/zh-cn/3.12/archives/) | 筛选教程与参考文档，清理代码和标记，断句 | Copyright © 2001–2023 Python Software Foundation. All rights reserved. [完整版权声明](corpus/tech/COPYRIGHT-Python.txt) · [PSF 及历史许可](corpus/tech/LICENSE-Python.txt) |
| [Kubernetes 网站贡献者及中文译者](https://github.com/kubernetes/website/tree/6328c9c8f33fb88f1aad816bc9e4911da9f3678b/content/zh-cn/docs/concepts) | 从 1.34 版概念文档中清理标记、模板与代码，提取中文句段 | [CC BY 4.0](corpus/tech/LICENSE-Kubernetes.txt) · [技术资料处理说明](corpus/tech/SOURCES.md) |

训练资料的来源标注适用于各自列出的内容。若再次发布本项目的文件，请一并保留本说明、版权和许可文本、适用的源代码以及所作修改的说明。
