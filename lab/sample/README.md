# 演示素材

三份文本与小词表为此实验手写，仅用于检验处理流程。句子有意重复使“文件”和“稳健”在不同前文下区分明显，不能用作真实评测集。每个 txt 文件对应一个文档。不要把本说明或词表当成训练文本。

以下命令在工程根目录运行。每次构建请指定尚不存在的数据库。

```sh
python3 lab/train.py build --lexicon lab/sample/words.tsv --output demo.db lab/sample/*.txt
python3 lab/train.py query demo.db --pinyin wen jian
python3 lab/train.py query demo.db --prev 打开 --pinyin wen jian
python3 lab/train.py query demo.db --prev 保持 --pinyin wen jian
python3 lab/train.py query demo.db --prev 请 打开
python3 lab/train.py query demo.db --prev 首先 打开
```

带拼音时按音节精确筛选。省略拼音并给出前词时，列出观察到的后续词。按三元、二元、单词频次和文档数依次降序，字典序打破平局。此规则只便于观察计数，没有平滑或置信度估计。没有前文或拼音则展示高频词。

标准化采用 NFKC。每次遇到标点、数字、拉丁字母、空白或换行都会重置上下文。去重针对标准化并折叠空白后完全相同的整份文档，保留文档内的重复用法。分词用动态规划选总成本最低路径，已知词成本为 1 加上 0 至 2.5 的低权重惩罚，同一词只用最高词表权重。未知字按成本 8 单字切分，不臆测读音。只对实际出现的词保留词表读音。原始文本不足以推断多音词的读音分布。

数据库不写入原文、文件名和文档指纹，但词、二元或三元搭配可能泄露局部内容。使用获准使用的公开文本，按需要加 `--min-docs 2` 或更高门槛。最小文档频率过滤不能代替匿名化。

若本机已有雾凇拼音两个源表，可把词表替换为以下命令指定的源文件。工具只保留语料实际命中的词和对应读音，不复制完整源表。不同词表对复合词的切分会有差异，需单独验证。再次使用原词表及派生数据前应核对对应版本和上游许可。

```sh
python3 lab/train.py build \
  --lexicon ../MoyuIME/build/dictionary/8105.dict.yaml \
  --lexicon ../MoyuIME/build/dictionary/base.dict.yaml \
  --output rime-demo.db lab/sample/*.txt
python3 lab/train.py query rime-demo.db --prev 打开 --pinyin wen jian
python3 -B lab/test_train.py
```

词表输入规格为 UTF-8、三列 TSV，顺序为全汉字词条、用空格分开的无声调拼音、非负整数权重。雾凇源表只读 `...` 之后符合要求的记录，排除含非汉字的词条。这是轻量研究工具，一次载入一个文本文件和词表索引，长篇语料请按真实文档边界拆分，避免把每句都当成独立文档。
