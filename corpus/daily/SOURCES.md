# 日常对话补充语料

本批用于个人离线输入法的语言建模。材料为**合成的聊天场景**，侧重课余活动、兴趣、旅行、运动、生活习惯，也有校园、职场和学习内容。对话中提问、应答较工整，与朋友即时消息仍有区别。不应把它报告成真人聊天记录，或单独拿来估计实际输入准确率。

## 来源与许可

- Jiaxin Duan、Fengyu Lu，2024，[HundredCV-Chat: A Dataset of Daily Chatting Developed on HundredCVs](https://huggingface.co/datasets/Jax-dan/HundredCV-Chat)。使用 Jax-dan 发布的[固定版本](https://huggingface.co/datasets/Jax-dan/HundredCV-Chat/tree/cece0fa1b87a8c3fdb08a7c45852863fea7ddfab)。文件 `synthesized_.jsonl`，36,310,754 字节，SHA-256 为 `92fd8acd957e6701e39aff20734253bc7159b7f39945959f4f732a87ff4b5e40`。
- 发布方[数据卡](https://huggingface.co/datasets/Jax-dan/HundredCV-Chat/blob/cece0fa1b87a8c3fdb08a7c45852863fea7ddfab/README.md)标注 [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0)，本目录附[许可全文](LICENSE-Apache-2.0.txt)。原作者说明数据以百人简历为人物背景，话题及聊天由 DeepSeek-V3 生成。项目未获取简历原文。数据卡约 24,750 组对话，本次文件实际解析出 24,755 条 JSON 记录，包含 4,950 对角色。
- 本项目修改了分组、抽样、文本归一和筛选方式。原始对话文件、角色名单、话题标签、训练发言与评测句均不随键盘安装。整理结果只用于本机训练与验证。规则过滤不能证明匿名化，不可据数据卡推断上游简历或其他资源的许可。

## 去重与划分

1. 将说话双方作为无序对，按 SHA-256 首字节固定分区。同一对角色的所有主题和对话均落在一个分区。训练、开发、测试分别有 4,383、306、261 对。不同对话中可能有一位共同角色，不能视为完全独立人群。
2. 去除每段对话的开头与结尾、说话人前缀和所有元数据。归一化为 NFKC，整条剔除包含任一已知角色姓名或两字名、数字、拉丁字母、地址和联系方式线索、明确身份介绍、单位或简历描述的句子。发言必须有 5–31 个汉字，保留其内部标点。角色名仅在清洗进程中比对。
3. 全局按汉字序列去除完全重复项。优先选择休闲生活主题的发言，每组最多取 11 条候选，其他话题每组最多 2 条。按稳定摘要排序，在测试、开发、训练三组中合计，汉字前五字或末五字相同的句子最多保留 5 条，相同前三个原文字符最多保留 180 条。仍可能存在结构相似的改写。
4. 训练发言里，18,370 条来自优先选取的休闲生活类主题。下游仍需跨来源繁转简、排除重复项并平衡权重。下表为处理脚本自身产物。

| 分区 | 发言条数 | 汉字数 | 文件 SHA-256 |
| --- | ---: | ---: | --- |
| train | 37,077 | 793,921 | `65f4d4fb2d2997db808df24f325d82f0d7cfc7b6e531e7b68600a082ecbf8935` |
| dev | 2,300 | 48,242 | `315676d72d89e73df064604fb1084577a8563b6814bc467298ac5a47061b9aaf` |
| test | 2,300 | 48,848 | `c8a451434fe56b28cf5ef95ad2c7150cfdd4393859634b2a0ca706a53ee7a31f` |

## 复现

以下命令从工程根目录执行，二选一。第一种只读本地已核对的公开快照。第二种需要显式请求下载到内存，只允许预先列出的 HTTPS 站点并校验长度和指纹，不保存原始文件。

```bash
/usr/bin/python3 -IB corpus/daily/prepare.py --input /本地路径/synthesized_.jsonl
/usr/bin/python3 -IB corpus/daily/prepare.py --fetch
```

脚本使用 Python 3 标准库。默认输出 `build/corpus/daily.{train,dev,test}.txt`，每行一条发言，先写临时文件再替换同名文件。核对时可用 `--output 其他目录`。桌面输入法不调用下载或清洗脚本。
