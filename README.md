# 混世魔王 1.6.0

Ubuntu GNOME 桌面的离线中文拼音输入法，基于 IBus。支持全拼、简拼、同音消歧、多处错拼纠正和简繁切换。首装时可下载发行包和缺少的系统依赖，日常打字完全在本机运行。

## Windows x64 预览版

[Windows 安装包与免安装试打工具](https://github.com/jack19755/DevilInput/releases/tag/v1.6.0-win-preview.1) · [安装、操作与构建说明](windows/README.md)。使用 Windows TSF，随包提供词库和模型。预览版尚未签名，部分 Windows 环境会限制加载。

## Ubuntu 一键安装

在 Ubuntu 的 GNOME 桌面终端中，以普通用户运行下列命令。安装包已带训练好的模型、拼音词库和推断库，无需重新训练。默认安装到当前用户目录，安装完成后重连 IBus，保留之前选中的输入法。

```bash
wget -qO- https://github.com/jack19755/DevilInput/releases/download/v1.6.0/install.sh | bash
```

按 **Super + 空格** 切到「混世魔王」。重连会让输入短暂停顿，请先完成正在编辑的拼音。脚本仅在安装缺少的 Ubuntu 依赖时通过 `sudo` 调用 APT，请勿对整个脚本使用 `sudo`。需要先阅读脚本时，可查看 [install.sh](install.sh) 和 [setup.sh](setup.sh)。

### 离线安装和卸载

从 [v1.6.0 发布页](https://github.com/jack19755/DevilInput/releases/tag/v1.6.0) 下载下列文件。GitHub 自动生成的 Source code 包不包含模型。

| 文件 | 用途 |
| --- | --- |
| [DevilInput-1.6.0-ubuntu.tar.gz](https://github.com/jack19755/DevilInput/releases/download/v1.6.0/DevilInput-1.6.0-ubuntu.tar.gz) | 完整安装包，普通用户只需这一份 |
| [DevilInput-1.6.0-models.tar.gz](https://github.com/jack19755/DevilInput/releases/download/v1.6.0/DevilInput-1.6.0-models.tar.gz) | 单独的训练权重、统计词库、字音表及元数据，适合已有同版本源码的开发者 |
| [install.sh](https://github.com/jack19755/DevilInput/releases/download/v1.6.0/install.sh) | 自动下载并核对完整包的 SHA-256，也可以读取本地归档 |
| [SHA256SUMS](https://github.com/jack19755/DevilInput/releases/download/v1.6.0/SHA256SUMS) | 发布附件的 SHA-256 校验值 |

如果已经装好系统依赖，可以把完整包和 SHA256SUMS 放在同一目录，从该目录执行下列命令。只有第一行校验成功才继续解压。

```bash
sha256sum --check --ignore-missing SHA256SUMS &&
tar -xzf DevilInput-1.6.0-ubuntu.tar.gz &&
cd DevilInput-1.6.0 &&
bash setup.sh --offline
```

也可把 `install.sh` 和完整安装包放在同一目录，执行 `bash install.sh --offline`。在解压后的目录使用 `bash setup.sh --check` 只运行自检，`bash setup.sh --no-restart` 会在注销并重新登录后生效，`bash setup.sh --uninstall` 可卸载当前用户的输入法，保留系统软件包。离线模式不会运行 APT，缺包时会显示缺少的依赖。

### 系统要求

- Ubuntu GNOME 桌面及当前用户的 IBus 服务。已在 Ubuntu 24.04 amd64 验证模型加载和键盘输入。Ubuntu 22.04 的 libpinyin 13 和配套词库做过隔离解码测试，其他版本或架构未做完整桌面测试。
- amd64 随包提供推断库。arm64 会使用 `g++` 在临时目录编译推断库，复用同一套权重。安装时会核对 libpinyin 数据格式，不兼容时会在更改输入源前停止。
- 依赖包括 `ibus`、`ibus-libpinyin`、`libpinyin-data`、`gir1.2-ibus-1.0`、`python3-gi`、`gsettings-desktop-schemas`、`libopencc1.1`、`libopencc-data` 和 `libstdc++6`。系统拼音数据和共享库由 APT 管理。

## 从源码准备运行环境

开发者可以从干净的同版本源码目录恢复单独的模型包。把 `DevilInput-1.6.0-models.tar.gz` 和 `SHA256SUMS` 放到源码目录**上一级**，发行附件的清单要与解压后的包内清单分开。然后在源码根目录执行以下命令。脚本会在临时目录编译推断库，复用现成模型。

```bash
(cd .. && sha256sum --check --ignore-missing SHA256SUMS) &&
tar -xzf ../DevilInput-1.6.0-models.tar.gz --strip-components=1 --wildcards \
  'DevilInput-1.6.0-models/*.nn' 'DevilInput-1.6.0-models/*.bin' \
  'DevilInput-1.6.0-models/language.sqlite' 'DevilInput-1.6.0-models/usage.json' &&
bash setup.sh
```

来源和许可见 [NOTICE.md](NOTICE.md)。如需自行训练，请从[模型说明](MODEL.md)和[词库重建步骤](docs/1.2评测与重建.md)开始，按版本准备对应的公开数据快照与分区。最新模型见[整句消歧评测与重建](docs/1.6整句消歧评测.md)。

## 整句同音消歧

1.6 在本机用 1,449 万个汉字训练了新的上下文消歧网络。全拼输入完整句子时，输入法可以结合前后几个词判断同音字。例如下列两句。

| 键入 | 新版首选 |
| --- | --- |
| `qingbangwogaiyixiazheduandaima` | 请帮我改一下这段代码 |
| `xianquchifanbaxiawuzailiao` | 先去吃饭吧下午再聊 |

输入拼音后，在顶栏切换「整句同音消歧」可比较新版与 1.5.1 的首选。默认开启，依赖「上下文排序」「神经网络整句优化」「全拼首选优化」。如果新模型调整了首选，原候选通常在第二项。对技术文本较多的场景，可单独关掉「整句同音消歧」。所有开关只在当前引擎进程生效。

模型使用 CPU 离线推断，不要求网络、账号、GPU 或训练工具。仍只会使用本次输入里的拼音和本输入法刚刚提交的短前文，不读取应用里的原文。详见 [模型说明](MODEL.md)及源码包内的 [整句对照测试](docs/1.6整句消歧评测.md)。

## 日常用语和同音字

1.5.1 对「在／再」「用语／用于」「打错字／大错」增加前后文判断。可以分别试试 `zaiduozhaojige`（再多找几个）、`nizaiduolunduo`（你在多伦多）、`richangyongyu`（日常用语）和 `richangyongyubangong`（日常用于办公）。

只键入 `nizai` 时还没有动作线索，首选可能是「你在」。可以多输入几个音节再选词。若先选了「在」并上屏，输入法不会回头改写已经提交的字。原来的候选仍可手动选择。源码包附 [120 条日常输入样本](corpus/contrast/everyday.tsv)及[对照分析](docs/1.5.1日常用语评测.md)。

## 全拼首选优化

顶栏菜单新增「全拼首选优化」，默认打开。输入拼音后可以直接切换开关，对比 1.4 的排序。启用此功能需同时打开「上下文排序」和「神经网络整句优化」。选项仅在当前进程有效。

| 输入 | 本机首选 |
| --- | --- |
| `nizaima` | 你在吗 |
| `chilema` | 吃了吗 |
| `shoudaole` | 收到了 |
| `wodehaoma` | 我的号码 |
| `zuijinhaoma` | 最近好吗 |
| `pinyinshurufa` | 拼音输入法 |
| `qingjianchaqicheyouxiang` | 请检查汽车油箱 |

不带前文的短回复会倾向聊天用法。单独输入 `meishi` 首选「没事」，同一输入框先提交「当地」再输入 `meishi` 首选「美食」。遇到其他意思，可手选原候选。回车提交原拼音的操作不变。

模型和隐私边界见 [MODEL.md](MODEL.md)。完整源码包提供 [1.5 全拼评测](docs/1.5全拼首选评测.md)。上述人工样例用于试打，不能代表个人准确率。

## 多处纠错与混合简拼

顶栏输入法菜单中的「多处纠错与混合简拼」默认开启。需要同时启用「拼音容错」「上下文排序」和「神经网络整句优化」。关闭此开关和「全拼首选优化」可对照 1.3.1 的候选路径。开关只在当前进程生效。

| 键入 | 操作 | 本机首选 |
| --- | --- | --- |
| `nimingtainyoukognma` | 两处相邻字母颠倒 | 你明天有空吗 |
| `nimingtnyoukongma` | 连续漏掉两个字母 | 你明天有空吗 |
| `zhnegliyixai` | 两处字母颠倒 | 整理一下 |
| `qingjcyixiadaima` | 用 jc 表示检查 | 请检查一下代码 |
| `xbyiqichifnba` | 用 xb 表示下班，fan 漏敲 a | 下班一起吃饭吧 |
| `pinyinsrf` | 技术词混合简拼 | 拼音输入法 |

这些是手工试打样例。还可以在同一输入框先提交「汽车」，再提交「请告诉我你的」，最后键入 `yxiang`。首选为「油箱」。用「电子邮件」作为第一段时首选为「邮箱」。

多错模型只为 4–64 个小写字母的部分输入补充建议。它跳过正常全拼、纯声母、固定短码和有单引号的输入。能完整切成全拼的错字串也可能因此得不到新建议。若同一候选既能修正整串又能按原有方式选前半段，标为「〔分段〕」的候选保留原按键范围，标记不随文字上屏。回车始终可提交未转换的拼音。

## 短语与拼音容错

- 回复时输入 `hao`、`haode` 默认优先「好」「好的」，「号」「号的」仍可选。紧接「手机」「编」「账」等编号前文时优先用「号」。
- `zhengliyixia` 和 `zhengli'yixia` 优先「整理一下」。先选「整理」再输入 `yixia` 也优先「一下」。数量上限、列举语境仍可输入「以下」。
- 「拼音容错」开关可在 GNOME 输入法菜单中切换。常见的颠倒、遗漏、多敲和邻键误触都可以试。例如 `haoed`、`zhengliyixa`、`nihoa`。高亮修正候选时可在支持的桌面面板看到建议拼音。用数字选词或空格确认。回车仍提交未转换的原拼音。
- 自适应只对接下来的一次输入提供弱提示。确认单处纠错建议后，暂存的是上一种错误类型，不保存原始按键或错词表。它与上下文一起在失焦、重置、进入隐私字段或 20 秒超时后清除。关掉上下文时不使用此提示。多处纠错与混合简拼不记为单处错误。切换「拼音容错」不影响原有系统拼音的基本纠错。

## 整句试打

- `nihaimeishuima` → 你还没睡吗
- `nimingtianyoukongma` → 你明天有空吗
- `xiabanyiqichifanba` → 下班一起吃饭吧
- `womingtianxiangquxi'an` → 我明天想去西安

在顶栏菜单可切换「神经网络整句优化」。使用时完全离线，不需要安装训练框架。模型和隐私说明见 [MODEL.md](MODEL.md)。完整工程另附 [1.4 纠错评测](docs/1.4纠错评测与重建.md)和 [1.3 整句评测](docs/1.3评测与重建.md)。示例是人工功能检查，不代表真实打字准确率。

## 使用

按 **Super（Windows 徽标键）+ 空格** 切换到「混世魔王」，也可以从桌面顶栏输入源菜单选择它。输入 `hunshimowang` 或 `hsmw`，第一项都是「混世魔王」。再次使用系统切换键可切回「智能拼音」。

| 按键 | 功能 |
| --- | --- |
| Shift 单击 | 切换中文和英文，放弃未确认拼音 |
| 空格、1 至 5、鼠标左键 | 选中高亮候选或指定候选 |
| 减号、等号或 Page Up、Page Down | 前一页、后一页，每页 5 个候选 |
| 上下方向键 | 改变高亮候选 |
| 左右方向键、Home、End | 移动拼音编辑光标 |
| 回车、Esc | 提交拼音原文、取消本次输入 |
| 退格、Delete | 刚选中短词时退格撤销选词。继续编辑后退格删除光标前的字母，Delete 删除光标后的字母 |
| Ctrl + . | 切换中文和英文标点 |
| Ctrl + Shift + F | 使用本机 OpenCC 切换简繁输出 |

连打 `nihaoshijie` 后用空格可提交「你好世界」。也可以先选「你好」，再选「世界」。拼音中间可加单引号，如 `xi'an`。首选额外支持少量固定简拼，如 `nh` 对应「你好」、`zg` 对应「中国」、`srf` 对应「输入法」。

## 上下文排序

新版本默认开启。在普通文本框先输入 `yonghu`，按空格提交「用户」，再键入 `denglu`，可观察到「登录」排在「登陆」之前。也可以试试「重大」加 `shijian` 得「事件」。在 GNOME 顶栏输入法菜单中可关闭「上下文排序」。关闭时清空前文，设置仅在当前进程内有效。

引擎只使用自己刚在本输入框提交的连续中文候选及本轮已选的词，合计最多参考 32 个汉字。上一段文字只在内存中保留 20 秒。IBus 通知失焦、重置、进入密码或隐私字段时立即清空。中英文切换、句末标点、空闲时移动光标等也会清空。不读取应用内原有内容、剪贴板或其他键盘输入。焦点及字段类型识别依赖应用发给 IBus 的事件，无法检测未通知的编辑操作。

输入 `会议` 后再打 `shijian`，当前模型会把「时间」排在「事件」前面。输入「重大」后再打同一串拼音，首选是「事件」。模型也能利用较远的邮件和汽车主题区分「邮箱」和「油箱」。详见[试打示例、模型与来源](MODEL.md)。

新版只在输入拼音后显示候选。关闭「上下文排序」后不再记住刚上屏的内容，停止神经网络整句优化和前文重排，仍保留静态词库扩展。离线训练和评测只在工程目录运行。

## 架构与数据

原输入法为 [IBus 智能拼音](https://github.com/libpinyin/ibus-libpinyin)。本项目为独立的 Python IBus 引擎，由 GNOME 显示候选窗口，直接调用 [libpinyin](https://github.com/libpinyin/libpinyin/blob/2.8.1/src/pinyin.cpp#L299-L411) 进行分词与整句解码。使用本机已有软件包，无需另外下载词库。

- 系统数据包为 `libpinyin-data`，本机目录为 `/usr/lib/x86_64-linux-gnu/libpinyin/data/`。默认载入表以该目录的 `table.conf` 为准。
- `gb_char.bin`、`gbk_char.bin` 提供字表，`opengram.bin`、`merged.bin` 提供词表，`bigram.db` 为二元语言模型。通过 `phrase_index.bin` 和 `pinyin_index.bin` 检索。
- 按照[系统智能拼音的做法](https://github.com/libpinyin/ibus-libpinyin/blob/1.15.7/src/PYLibPinyin.cc#L59-L95)，从本机 `/usr/share/ibus-libpinyin/network.txt` 载入随包提供的流行语。英文原词匹配只读 `/usr/share/ibus-libpinyin/db/english.db`。不调用网络服务。
- 复用公共数据，不读取或改写原输入法的 `~/.cache/ibus/libpinyin/` 个人数据。引擎初始化时只在临时目录中写入系统词库的版本头，随即清理。没有按键日志、历史学习、云候选或剪贴板读取，不请求周围文本。应用标记为密码、PIN 或私密的输入框直接透传。已提交内容由接收文字的应用处理。
- 已开启全拼、简拼、拼写纠错及候选分段。个人调频、双拼、表情联想及原版 Lua 扩展没有移植，候选顺序与智能拼音可能不同。顶部菜单切换的模式随引擎进程退出而重置。

## 管理

从工作区工程根目录运行以下命令，使用系统 Python 3，无需 sudo。带 `--now` 的安装和卸载会短暂重启当前用户的 IBus 会话，其他输入源会保留。不带该选项则下次登录载入。

```bash
./manage.py status
./tests/test-ibus.sh
/usr/bin/python3 -IB tests/test_ranker.py
/usr/bin/python3 -IB tests/test_neural.py
/usr/bin/python3 -IB tests/test_short_phrases.py
/usr/bin/python3 -IB tests/test_spelling.py
/usr/bin/python3 -IB tests/test_robust.py
/usr/bin/python3 -IB tests/test_full_pinyin.py
/usr/bin/python3 -IB tests/test_usage.py
/usr/bin/python3 -IB tests/test_context_lm.py
/usr/bin/python3 -IB tests/test_manage.py
/usr/bin/python3 -B lab/test_train.py
./manage.py install --now
./manage.py uninstall --now
```

测试会运行单独的 IBus 和 D-Bus 会话，只输入预设的测试内容。

用户级安装位置为 `~/.local/share/hunshimowang/`。当前版本的 [IBus 1.5.29](https://github.com/ibus/ibus/blob/1.5.29/src/ibusregistry.c#L228-L262) 需要显式扩展组件搜索路径。安装器通过 `~/.config/systemd/user/org.freedesktop.IBus.session.GNOME.service.d/70-hunshimowang.conf` 将本组件目录追加到原有路径，重建 IBus 引擎注册缓存，并在 GNOME 输入源列表中追加本引擎。卸载仅移除本项目对应的条目和文件。

开发与测试使用本机 `ibus`、`ibus-libpinyin`、`libpinyin15`、`libpinyin-data`、`python3-gi`、`gir1.2-ibus-1.0` 和 OpenCC。程序授权为 GPL-3.0-or-later，见 COPYING。系统软件包按各自许可提供。个人版附带本地统计模型，来源与限制见 MODEL.md。
