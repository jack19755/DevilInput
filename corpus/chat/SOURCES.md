# 对话语料的来源与处理

这里仅生成训练用的文本。输入法运行时不调用下载器。仓库不附原始对话，训练数据单独输出在 `build/corpus/chat.*.txt`，不建议把这些文件放入源码包或客户端。

## 来源

1. [清华团队 CrossWOZ](https://github.com/thu-coai/CrossWOZ/tree/df82c9fdff91b9b130f2d6b89110d3870ba6260e)，Zhu 等，*CrossWOZ: A Large-Scale Chinese Cross-Domain Task-Oriented Dialogue Dataset*，TACL 2020。使用 [data/crosswoz 目录](https://github.com/thu-coai/CrossWOZ/tree/df82c9fdff91b9b130f2d6b89110d3870ba6260e/data/crosswoz) 的 train/val/test 三个 JSON 压缩包，保留用户角色 `usr` 的 content，不取系统回答、目标、数据库查询、标注者信息或 ID。排除明确提供地址或电话的槽值。延用官方 5,012 / 500 / 500 个对话划分，并断言 ID 不重叠。[仓库许可证](https://github.com/thu-coai/CrossWOZ/blob/df82c9fdff91b9b130f2d6b89110d3870ba6260e/LICENSE)。
2. [OpenAssistant OASST1 数据卡](https://huggingface.co/datasets/OpenAssistant/oasst1)，Köpf 等，*OpenAssistant Conversations – Democratizing Large Language Model Alignment*，2023。[固定快照](https://huggingface.co/datasets/OpenAssistant/oasst1/tree/fdf72ae0827c1cda404aff25b6603abec9e3399b) 的 ready.messages 和 prompts.messages，后者只补充等待入树的根问题。限定中文、人类提问、审核通过、未删除。PII、语言错标、垃圾信息、仇恨、不合适、色情等标签须存在且为零，质量分至少 0.4。对话树 ID 的 SHA-256 整数模 10，8 用作开发，9 测试，其他训练。同树不会跨集合。[数据许可](https://huggingface.co/datasets/OpenAssistant/oasst1/blob/fdf72ae0827c1cda404aff25b6603abec9e3399b/LICENSE)。

上述两个快照所附的 Apache 2.0 文本逐字节相同，见 [保留的许可证](LICENSE-Apache-2.0.txt)。我方对公开数据做了筛选、归一、去重和重分组，不代表原作者意见。发布新增派生资料前应核对第三方文本权利，保留各项目的来源、许可、变更和适用声明。

## 重建

在工程根目录使用系统 Python 3，无需 pip。脚本只允许固定的 GitHub 原始文件、Hugging Face 和已核对的 HF CDN 地址，校验每份归档的 SHA-256，所有固定版本和哈希都列在 [prepare.py](prepare.py)。上游重定向域名变更时脚本停止，改用已校验的本地归档。

```sh
# 二选一。显式下载到一次性临时目录，或提供含五份压缩包的本地目录。
/usr/bin/python3 -IB corpus/chat/prepare.py --fetch
/usr/bin/python3 -IB corpus/chat/prepare.py --archives /path/to/local/archives
```

每条发言独立成行。全半角归一，整句剔除含明显网站、联系方式、长数字串、地址线索、身份介绍、疑似代码及控制字符的记录。只保留 2 至 160 字符且有足量汉字的行。按原汉字序列去重，优先保留训练、开发、测试中先遇到的版本。消除同句跨集合泄漏，不能排除相近模板、繁简变体及跨数据源的改写。仍需下游统一转简、跨域去重。规则过滤不等于完全匿名化。

| 划分 | CrossWOZ | OASST1 | 共计 | 字符数，不含换行 |
| --- | ---: | ---: | ---: | ---: |
| 训练 | 27,078 | 762 | 27,840 | 751,707 |
| 开发 | 2,629 | 99 | 2,728 | 74,623 |
| 测试 | 2,600 | 114 | 2,714 | 75,593 |

CrossWOZ 在训练行中约占 97%，偏向北京餐饮、酒店、景点和出行。OASST1 偏问答及向助手下指令。两者对生活请求、口头疑问和礼貌用语有帮助，不能代表亲友闲聊。建议按域限权，不应把这组样本的准确率外推为日常打字准确率。
