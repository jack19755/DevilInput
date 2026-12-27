# 新增日常中文对话池

## 来源与许可

采用清华大学 CoAI 团队的 [LCCC-base 数据卡](https://huggingface.co/datasets/thu-coai/lccc)。原论文为 Yida Wang 等人的 [A Large-Scale Chinese Short-Text Conversation Dataset](https://arxiv.org/abs/2008.03946)，NLPCC 2020。作者在 [CDial-GPT 项目说明](https://github.com/thu-coai/CDial-GPT#data) 中介绍了微博对话来源与上游清洗方式。此处使用的是其已公开的语料归档，未采集任何个人输入记录。短回复、社交平台表达和旧网络用语的比例较高，语料仍可能含有错字、口语变体及其他噪声。

数据卡标注 MIT，版权声明为 Copyright (c) 2020 lemon234071。保留的 [LICENSE-MIT.txt](LICENSE-MIT.txt) 来自 [原项目许可证](https://github.com/thu-coai/CDial-GPT/blob/master/LICENSE)。数据集加载脚本本身另有许可，本项目独立实现读取和筛选逻辑，仅按[作者给出的数据文件位置](https://huggingface.co/datasets/thu-coai/lccc/blob/9022ba27075f75c2f59d57d7fa5f42e8d1151aec/lccc.py)读取 [silver/lccc 的固定归档](https://huggingface.co/datasets/silver/lccc/tree/5bd582fa28cd7143f2f9c852e08e23089d677c44)。

## 取样、清洗与保留集

仅取 LCCC-base。按官方归档的测试、验证、训练顺序处理。保留全部通过过滤的测试和验证键，导出时各取前 8,000 个合格轮次。训练使用压缩文件的前 48 MiB（50,331,648 字节），只读取完整 JSON 行。在合格汉字首次达到 13,000,000 后，处理完当前对话即停止。顺序前缀取样可能偏向某些话题、对话长度和原始采集批次。

每个对话轮次单独成行。去掉分词空白，做 NFKC 归一，保留限定范围内的中文与常见标点。剔除连续重复字符、明显联系方式、宣传与其他不合适的词样。将标点统一成逗号以保留分隔信息，长度限定为 4–72 个汉字。以去除标点后的整轮汉字去重，测试与验证优先，训练也不能包含未导出的合格测试和验证原轮次。此检查不排除部分短词或子串重合，也不能保证消除所有个人信息。后续训练仍需独立排除各来源的测试句和相同训练片段。

| 输出 | 官方来源 | 扫描对话 | 导出轮次 | 汉字数 |
|---|---|---:|---:|---:|
| chat.txt | train 前缀 | 394,290 | 1,098,498 | 13,000,004 |
| chat.dev.txt | valid | 20,000 | 8,000 | 90,918 |
| chat.test.txt | test | 10,000 | 8,000 | 89,923 |

统计只计汉字，不含标点和换行。这里是下游采样前的候选池大小。实际参加训练的数量应以最终去重、排除留出集并标注读音后的清单为准。[source.json](source.json) 留存来源字节片段和输出文件 SHA-256，以及具体过滤数。未在源码包中附原始归档或逐句对话。

## 复现

在 HunshiMowang 项目目录运行。脚本只用 Python 标准库，候选池保存在 `build/expand/chat17/`。已保留候选池时，无需重新获取归档。重新准备时可在本地目录放入与校验摘要一致的 `test.gz` 和 `valid.gz`，对应上游 `lccc_base_test.jsonl.gz` 和 `lccc_base_valid.jsonl.gz` 的完整文件。另放入 `train.gz`，它恰好包含 `lccc_base_train.jsonl.gz` 的前 50,331,648 字节。

```bash
/usr/bin/python3 -IB corpus/chat17/prepare.py --input /path/to/archives
```

只有手动选择开发脚本的 `--fetch` 选项才会连接公开数据源。该模式固定归档版本、检查重定向站点、核对各文件长度和 SHA-256，退出后清理临时压缩包。输入法进程与日常离线训练均不触发此下载。

```bash
/usr/bin/python3 -IB corpus/chat17/prepare.py --fetch
```
