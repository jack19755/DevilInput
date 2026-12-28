# 混世魔王 2.2.0 · Android、Ubuntu 与 Windows 离线拼音输入法

Android 提供九宫格拼音键盘，Ubuntu 使用 IBus，Windows 使用 TSF。三端共用 C++17 解码器，候选排序、整句输入、简拼、拼写纠错和跨句消歧都在本机运行。无需重新训练或安装 libpinyin。详见 [2.2 与 2.1 对照](docs/2.2性能对比.md) 和[模型与词库来源](NOTICE.md)。

**[手机下载 Android 试用版 APK（51.5 MiB）](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-Android.apk)** · [安装、试打与源码](android/README.md)

支持 Android 7.0 及以上的 ARM64 和 x86-64 系统。安装后打开「混世魔王」，依次启用并选择键盘。试打区输入 `64426`，按空格上屏「你好」。APK 内含完整词库和模型，未申请联网权限。

[2.2.0 正式发布页](https://github.com/jack19755/DevilInput/releases/tag/v2.2.0) · [Ubuntu 一键安装](#ubuntu-一键安装) · [Windows 安装与升级](windows/README.md)

| 平台 | 完整安装包 | 免安装试打包 |
| --- | --- | --- |
| Ubuntu GNOME | [Ubuntu 完整包](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-ubuntu.tar.gz) | [Ubuntu amd64 试打](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-ubuntu-portable.tar.gz) |
| Windows x64 | [Windows 安装器](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-x64-Setup.exe) | [Windows 试打](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-x64-Portable.zip) |

所有安装包和试打包都带有完整模型与词库。开发者可单独下载 [模型与词库包](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-models.tar.gz)。[SHA256SUMS](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/SHA256SUMS) 包含两个桌面平台的四个安装与试打包、模型与词库包和 [Ubuntu 安装脚本](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/install.sh) 的校验值。

## Ubuntu 一键安装

在 GNOME 桌面的终端以普通用户运行。脚本下载固定版本的完整包，核对 SHA-256 后安装到当前用户目录，重连 IBus 并恢复原输入源。无需重新训练。

```bash
wget -qO- https://github.com/jack19755/DevilInput/releases/download/v2.2.0/install.sh | bash
```

按 **Super + 空格** 切换到「混世魔王」。重连会让输入短暂停顿，请先完成正在编辑的拼音。仅在缺少系统依赖且允许联网时，安装程序会用 `sudo` 调用 APT。请勿对整个脚本使用 `sudo`。可先阅读 [install.sh](install.sh) 和 [setup.sh](setup.sh)。

### 免安装试打

**Ubuntu amd64** 用户可将试打包完整解压，在解压目录运行 `./try.sh`。图形窗口需要系统 Python 3、`python3-gi` 和 `gir1.2-gtk-3.0`。没有图形环境时可用 `./try.sh --text` 逐行试打，每行单独解码。两种方式都不修改系统输入法。若已下载 `install.sh`，也可使用以下命令只下载并启动试打包。

```bash
bash install.sh --preview
```

**Windows x64** 用户解压试打 ZIP 后打开 `DevilInput-Preview.exe`。试打窗口仅处理自己收到的按键，不注册系统键盘。

### 离线安装

从 [发布页](https://github.com/jack19755/DevilInput/releases/tag/v2.2.0) 下载 `install.sh` 和 `DevilInput-2.2.0-ubuntu.tar.gz`，将它们放在同一目录，确认目标电脑已装好下列系统依赖。GitHub 自动生成的 Source code 归档不含完整模型。

```bash
bash install.sh --offline --check && bash install.sh --offline
```

只试打时请改用 `DevilInput-2.2.0-ubuntu-portable.tar.gz`，与脚本放在同一目录后执行 `bash install.sh --preview --offline`。也可加 `--check` 做无界面自检。

只下载完整包和 `SHA256SUMS` 时，可在两个文件所在目录运行以下命令。

```bash
grep '  DevilInput-2\.2\.0-ubuntu\.tar\.gz$' SHA256SUMS | sha256sum --check --strict &&
tar -xzf DevilInput-2.2.0-ubuntu.tar.gz &&
cd DevilInput-2.2.0 &&
bash setup.sh --offline
```

在解压后的目录中运行 `bash setup.sh --offline --check` 仅自检，`bash setup.sh --offline --no-restart` 在下次登录生效，`bash setup.sh --offline --uninstall` 卸载当前用户的输入法，保留其他输入源和系统软件包。离线模式不调用 APT。

### 系统要求

- Ubuntu 22.04 或更高版本的 GNOME 桌面，使用当前用户的 IBus 服务。在 Ubuntu 24.04 amd64 上完成了测试。其他架构和系统版本未经完整桌面验证。
- amd64 使用随包提供的动态库。arm64 需要本机 `g++` 编译，使用相同权重。
- 依赖为 `ibus`、`gir1.2-ibus-1.0`、`python3-gi`、`gsettings-desktop-schemas`、`libopencc1.1`、`libopencc-data` 和 `libstdc++6`。

## 为源码恢复模型和词库

在干净的 [v2.2.0 源码](https://github.com/jack19755/DevilInput/tree/v2.2.0) 目录上一级放置 `DevilInput-2.2.0-models.tar.gz` 和发布附件 `SHA256SUMS`。从源码根目录执行以下命令。只解压运行资源，避免把模型包内部的校验清单写入源码根目录。源码编译需要 g++。

```bash
(cd .. && grep '  DevilInput-2\.2\.0-models\.tar\.gz$' SHA256SUMS | sha256sum --check --strict) &&
tar -xzf ../DevilInput-2.2.0-models.tar.gz --strip-components=1 --wildcards \
  'DevilInput-2.2.0-models/*.nn' 'DevilInput-2.2.0-models/*.bin' \
  'DevilInput-2.2.0-models/*.json' 'DevilInput-2.2.0-models/english.txt' \
  'DevilInput-2.2.0-models/language.sqlite' &&
bash neural/build.sh &&
bash setup.sh --check --offline
```

自检通过后可执行 `bash setup.sh --offline`。来源和许可见 [NOTICE.md](NOTICE.md)。自行重建请看 [MODEL.md](MODEL.md) 和[词库重建步骤](docs/1.2评测与重建.md)。

## Windows x64 2.2.0

[Windows 发布页](https://github.com/jack19755/DevilInput/releases/tag/v2.2.0) · [单文件安装器](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-x64-Setup.exe) · [免安装试打包](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-x64-Portable.zip) · [安装、卸载与构建](windows/README.md)

共用 22 份基础资源和同一份统计索引 `desktop.bin`，Windows 运行时无需 Python。升级请先用原安装器卸载旧版，再运行 2.2.0 安装器。安装后按 **Win + 空格** 切换。安装包尚未进行 Authenticode 签名，部分 Windows 策略可能限制加载。

## 生成发行附件

在同版本源码目录恢复模型后执行 `bash neural/build.sh` 和 `bash windows/build.sh`。完整打包命令如下。它会检查 Windows 文件摘要和两端的模型一致性，生成两个 Ubuntu 包、模型和词库包、安装脚本及统一校验清单。源码文件需已加入 Git。发布前记得提交更新了校验值的安装脚本。

```bash
/usr/bin/python3 -IB scripts/build_release.py --windows-dir build/win22/dist --pin
(cd build/release/DevilInput-2.2.0 && sha256sum -c SHA256SUMS)
```

## 上下文与输入性能

输入法只参考同一输入框内刚由混世魔王提交的最多 32 个汉字，20 秒后或失焦时清空。先打「我想吃火锅。你有什么推荐？」再输入 `meishi`，可以观察首选「美食」。参考 [1.7 跨句评测](docs/1.7跨句模型评测.md)、[1.8 增量解码](docs/1.8性能对比.md)、[2.0 共享核心](docs/2.0性能对比.md)和 [2.1 自研词图](docs/2.1性能对比.md)。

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

当前源码支持跨句排序。先打 `qiche`，直接按句号提交「汽车。」或先按空格再打句号，接着输入 `youxiang`，首选是「油箱」。改打 `youxiangdizhi` 时，首选仍是「邮箱地址」。标点前的文字可提供话题线索，紧邻搭配则在标点处断开。例如「手机。」后的 `haode` 仍是「好的」。

引擎只参考本输入框里刚由本输入法提交的中文候选及本轮已选的词，几句话共用 32 个汉字的限额。前文仅存内存，距上次确认汉字 20 秒后清空。单独输入标点不会延长时间。IBus 通知失焦、重置、进入密码或隐私字段时立即清空。中英文切换、空闲时移动光标或回车等也会清空。不读取应用内原有内容、剪贴板或其他键盘输入。焦点及字段类型识别依赖应用发给 IBus 的事件，无法检测未通知的编辑操作。

输入 `会议` 后再打 `shijian`，当前模型会把「时间」排在「事件」前面。输入「重大」后再打同一串拼音，首选是「事件」。模型也能利用较远的邮件和汽车主题区分「邮箱」和「油箱」。详见[试打示例、模型与来源](MODEL.md)。

新版只在输入拼音后显示候选。关闭「上下文排序」后不再记住刚上屏的内容，停止神经网络整句优化和前文重排，仍保留静态词库扩展。离线训练和评测只在工程目录运行。

## 架构与数据

混世魔王是独立的 IBus 引擎。GNOME 显示候选窗口，Python 负责 IBus 事件、简繁显示及候选页的呈现，C++17 返回已排序的文本、消费长度、纠错提示和编辑类型。

- 2.2 依赖 IBus、Python 3、PyGObject、GNOME 设置、OpenCC 和 C++ 运行库。amd64 提供编译好的动态库，其他支持的架构需用本机 g++ 编译。系统智能拼音可与本输入法共存。
- 本地生成的词图、单字表、英文原词和模型在运行时只读。重建公开语料索引所需的开发依赖见 [MODEL.md](MODEL.md)。
- 不访问旧输入法的个人数据，不保存按键日志，不读剪贴板或应用已有文字。密码、PIN 或私密输入框按 IBus 标记透传。已提交的内容由接收文字的应用处理。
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

开发阶段使用本机 Ubuntu 的公开拼音表构建静态索引。旧版对照实验还需要对应版本的系统 libpinyin，2.2 日常使用无需安装它。程序授权为 GPL-3.0-or-later，见 COPYING。系统软件包按各自许可提供。个人版附带本地统计模型，来源与限制见 MODEL.md。
