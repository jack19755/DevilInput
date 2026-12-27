# 中文问句与指令提取

本部分取自北京智源人工智能研究院的 [BAAI/COIG](https://huggingface.co/datasets/BAAI/COIG)。使用[固定快照](https://huggingface.co/datasets/BAAI/COIG/tree/9f25758ec94f82762fb9c09a5c60e908cfb83632)的两份文件，归档的字节长度、SHA-256、提取计数和各输出的 SHA-256 见 [prepare.py](prepare.py) 和 [manifest.json](manifest.json)。

- 多轮纠错会话来自 COIG 的 `counterfactural_correction_multi_round_chat.tar.gz`。这是基于 CN-DBpedia 生成的师生角色对话。只取每轮生成结果中的学生提问 `Q`，去掉构造提示、上下文知识、教师回答及元数据。
- 翻译指令来自 COIG 的 `translated_instructions.jsonl`。只取 `trans_instruction`，去掉例题输入、参考答案及英文内容。上游数据卡列出 [Super-NaturalInstructions](https://github.com/allenai/natural-instructions)、[Self-Instruct](https://github.com/yizhongw/self-instruct) 和 [Unnatural Instructions](https://github.com/orhonovich/unnatural-instructions)。
- 这些样本反映提问、求证和执行任务的表达。师生对话为合成数据，翻译指令有模板和翻译腔，不能据此推断真实用户与 AI 的聊天内容或打字准确率。未读取个人输入历史。过滤无法保证覆盖所有敏感内容，也未核对提问中的事实真伪。

## 署名与修改

Ge Zhang, Yemin Shi, Ruibo Liu, Ruibin Yuan, Yizhi Li, Siwei Dong, Yu Shu, Zhaoqun Li, Zekun Wang, Chenghua Lin, Wenhao Huang, Jie Fu. [Chinese Open Instruction Generalist: A Preliminary Release](https://arxiv.org/abs/2304.07987), 2023.

[COIG 数据卡的许可说明](https://huggingface.co/datasets/BAAI/COIG#license)将 BAAI 自有内容标注为 [Apache-2.0](LICENSE-Apache-2.0.txt)，另说明存在第三方数据、以合理使用为依据收集的网页内容及 [MIT 许可](LICENSE-Unnatural-Instructions.txt)的 Unnatural Instructions。各上游权利归原作者。本项目只在本机提取和转换指定字段。保留归属及变更说明，原始语料、问句清单及训练分区不随安装包分发。

## 清洗、划分及数量

对话按实体、指令按原始指令的规范化汉字串计算稳定 SHA-256 分桶。每千桶中 15 桶为测试、15 桶为开发，其余用于训练。同一对话的各轮遵循同一分区。按 NFKC 归一，拒绝多行文本、明显的联系方式、身份线索、长数字、部分敏感主题及代码。保留汉字比例至少 72%、包含 5 至 112 个基本汉字的单轮文本。先处理纠错会话再处理翻译指令，按汉字串全局去重，对高频首尾各七字设置上限。相似模板仍可能跨分区。

| 预处理输出 | 纠错会话行数 | 翻译指令行数 | 总行数 | 汉字数 |
| --- | ---: | ---: | ---: | ---: |
| 训练 prompt.txt | 51,244 | 29,110 | 80,354 | 2,853,580 |
| 开发 prompt.dev.txt | 698 | 430 | 1,128 | 40,967 |
| 测试 prompt.test.txt | 759 | 426 | 1,185 | 41,639 |

数量为本部分在跨来源合并前的计数。下游还要转简、切分、去重、排除评测题及注音。最终用于模型的数量以合并训练报告为准。

## 离线复现

本机保留上述三个预处理分区和完整元数据。已有两个原始归档时，可在工程根目录用系统 Python 离线重新生成分区。指定新的输出目录，便于比对，避免覆盖已有数据。

```bash
/usr/bin/python3 -IB corpus/assistant17/prepare.py --archives /path/to/archives --output build/expand/assistant17-rebuilt
cmp corpus/assistant17/manifest.json build/expand/assistant17-rebuilt/prompt.meta.json
```

只有开发者主动把 `--archives /path/to/archives` 换成 `--fetch`，脚本才会向 Hugging Face 获取这两份公开文件并按摘要校验，临时文件会在退出时删除。输入法和本机离线训练不调用下载分支。
