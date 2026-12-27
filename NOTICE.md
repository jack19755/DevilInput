# 混世魔王 · 模型与词库来源

本说明适用于 1.6.0 版输入法使用的词库和模型。项目程序及本项目编写的推断库按 GPL-3.0-or-later 发布，许可全文见 [COPYING](COPYING)。[项目发布页](https://github.com/jack19755/DevilInput/releases)提供与各版本对应的源代码。请选取与安装包相同的版本，查看 `neural/`、`lab/` 和 `corpus/` 中的编译、训练与数据处理脚本。

发行资源包括处理后的词表、统计结果和模型参数。第三方资料保留各自的版权和许可。下列机构及贡献者没有为本项目背书。系统提供的 IBus、libpinyin、OpenCC 及其系统词库由 Ubuntu 软件包单独提供。

## 字音与词频

- 感谢 iDvel 和雾凇拼音贡献者。项目使用 [rime-ice 固定版本](https://github.com/iDvel/rime-ice/tree/1b6b7d8f02889df9a7fb17e6597bcb4b3835c8f9/cn_dicts)的 [8105 字表](https://github.com/iDvel/rime-ice/blob/1b6b7d8f02889df9a7fb17e6597bcb4b3835c8f9/cn_dicts/8105.dict.yaml)和[基础词表](https://github.com/iDvel/rime-ice/blob/1b6b7d8f02889df9a7fb17e6597bcb4b3835c8f9/cn_dicts/base.dict.yaml)。[上游许可为 GPL v3](https://github.com/iDvel/rime-ice/blob/1b6b7d8f02889df9a7fb17e6597bcb4b3835c8f9/LICENSE)。本项目于 2026 年 12 月 26 日按词组标注读音、构建 `syllables.json`，于 12 月 27 日对二至四字词去重、合并多音词权重、量化和编码，生成 `phrase_prior.bin`。日期按 UTC 记录。转换方法见同版本源码的 `lab/prepare13.py` 和 `lab/phrase_prior.py`。
- 本项目整理的[网络用语](corpus/web/SOURCES.md)参考了 Peng Huang、BYVoid、Peng Wu 等贡献者维护的 [ibus-libpinyin 1.15.7 流行词表](https://github.com/libpinyin/ibus-libpinyin/blob/1.15.7/data/network.txt)，按 GPL-3.0-or-later 保留来源。项目另行编写了[生活短句](corpus/life/SOURCES.md)、技术词条和主题线索。
- 清华大学 THUNLP 的 [THUOCL_IT](https://github.com/thunlp/THUOCL/blob/a30ce79d895d01ab5132a5c74c29703ff7efb4cc/data/THUOCL_IT.txt)用于筛选技术词并提供文档频次参考。Copyright (c) 2018 THUNLP，[MIT 许可](corpus/tech/LICENSE-THUOCL.txt)。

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
