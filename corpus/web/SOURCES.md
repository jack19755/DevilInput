# 网络用语与聊天搭配

`phrases.txt` 为本项目挑选与标注的简体词条，每行依次为词及其拼音、两条或更多独立编写的短句，竖线分隔。用途是补充键盘日常表达。场景包含即时消息、群聊、社交平台、短视频、游戏、职场协作、生活消费。没有使用个人聊天、用户缓存或抓取的论坛内容。

- 编写时参考了本机 ibus-libpinyin 1.15.7 的[流行词种子](https://raw.githubusercontent.com/libpinyin/ibus-libpinyin/1.15.7/data/network.txt)，对应 `/usr/share/ibus-libpinyin/network.txt`，SHA-256 为 `34f52f1034db1550a2c9444218bcb3893ed75a97bbfa727808241655c4cec98f`。所选词中 16 个与该表重合，读音逐一核对。未复制整个表。按本机包的 `/usr/share/doc/ibus-libpinyin/copyright`，相关文件归 Peng Huang、BYVoid 和 Peng Wu 等，适用 GPL-3.0-or-later。见[上游许可](https://raw.githubusercontent.com/libpinyin/ibus-libpinyin/1.15.7/COPYING)及本工程 COPYING。这里的整理稿和脚本随工程使用相同许可。
- 用本机已有的[雾凇拼音 8105 字表](https://github.com/iDvel/rime-ice/blob/1b6b7d8f02889df9a7fb17e6597bcb4b3835c8f9/cn_dicts/8105.dict.yaml)作可选逐字校验。另对照同版本 base.dict.yaml，279 个重合的词语均匹配至少一个整词读音。两份表只用来核对，未打包进脚本。逐字校验可排除拼写错误，词组多音字仍需人工确认，例如「长视频」「调休」「都行」「滤镜」「帧率」。
- 所有示例均为独立构造的口语训练句。每个词都特意搭配至少两例，分布与实际输入频率存在偏差。只用作低权重训练补充，避免把它们切分成验证或测试集。每个词的 100 为统一先验，不是实测频次。

在工程根目录执行，无需联网。第二条命令可选。

```sh
python3 -B corpus/web/build.py
python3 -B corpus/web/build.py --check-characters ../MoyuIME/dictionary/8105.dict.yaml
```

产物为 `build/corpus/web.terms.tsv` 的 354 个词音对及 `build/corpus/web.train.txt` 的 712 条句子，共 5,786 个汉字。两个文件均使用 UTF-8。程序核对音节数、大小写、示例包含目标词、词条与句子不重复。无声调拼音按空格分开，ü 统一写作 v。
