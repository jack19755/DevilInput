# 补充语料 · MOSS 中文多轮提问

## 来源与用途

本地输入法使用 OpenMOSS-Team 的 [MOSS-002 数据卡及快照](https://huggingface.co/datasets/OpenMOSS-Team/moss-002-sft-data/tree/d530c921add4c7551b4e2309e0e7fe9468278311) 中的 `zh_helpfulness.json`。[上游说明](https://huggingface.co/datasets/OpenMOSS-Team/moss-002-sft-data/blob/d530c921add4c7551b4e2309e0e7fe9468278311/README.md)将它描述为从人工种子扩写用户问题、由 text-davinci-003 生成回答的合成对话，并标注 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。保留了一份[许可证文本](LICENSE-CC-BY-4.0.txt)，取自 [SPDX 对应版本](https://github.com/spdx/license-list-data/blob/main/text/CC-BY-4.0.txt)。本项目对原始资料做了下述抽样、筛选、切分和统计，原作者未参与本项目。

仅取固定版本中文帮助类文件的前 128 MiB，其中有 57,922 条完整多轮对话。末尾截断的记录全部丢弃。该顺序切片可能有排序偏差，适合补充请求、追问和改写场景，不能代表真人打字的频率。输入法端没有用户对话档案或下载器。

## 处理

1. 逐条解析，按首问的连续汉字序列生成稳定分组，同一会话及相同首问始终分配给同一个分区。训练占 48 个哈希桶，开发和测试各占一个。
2. 做 NFKC 归一化。筛除疑似联系方式、身份介绍、长数字、链接、代码、换行、过长文本、特定安全风险内容、模板和汉字比例不足的样本。规则筛选无法保证检查到所有噪声或近似重复。
3. 汇总三个分区按汉字序列全局去重。若相同文本已在更早的有效回答中出现，后续重复提问也不保留。仅写出 Human 角色的首问及追问，每行一个轮次。
4. 仅把训练分区交给主流程继续做简体化、分段和跨语料去重。这里的数字为本来源在合并前的数量，不应直接与其他源相加作为最终训练量。

| 分区 | 首问 | 追问 | 轮次 | 汉字数 |
| --- | ---: | ---: | ---: | ---: |
| 训练 | 48,126 | 63,481 | 111,607 | 1,505,399 |
| 开发 | 988 | 1,366 | 2,354 | 32,043 |
| 测试 | 981 | 1,360 | 2,341 | 31,543 |

## 重建

从工程根目录运行。使用本地完整快照或该文件的原始前 134,217,728 字节，脚本只读所需范围。开发者也可显式采用 `--fetch` 获取这个固定字节段，临时下载会自动清除。两种方式均检查源段摘要。发布包只附预处理代码、来源、许可证与统计摘要，不含原始文本。

```bash
/usr/bin/python3 -IB corpus/extra17/prepare.py --input /path/to/zh_helpfulness.json
# 或单独在准备数据阶段运行
/usr/bin/python3 -IB corpus/extra17/prepare.py --fetch
```

输出至 `build/expand/extra17/`。训练文件为 `extra.txt`，开发、测试分别为 `extra.dev.txt`、`extra.test.txt`。与该脚本一起保存的 [summary.json](summary.json) 记录了源段和三个输出文件的 SHA-256 摘要及各类筛除数量。
