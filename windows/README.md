# 混世魔王拼音 2.2.0 · Windows x64

[安装包](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-x64-Setup.exe) · [免安装试打包](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-x64-Portable.zip) · [SHA256SUMS](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/SHA256SUMS) · [源码](https://github.com/jack19755/DevilInput/tree/v2.2.0) · [注册与卸载](registration.md)

两种包均含全部模型和词库，不需要联网、Python 或重新训练。已安装旧版时，请先切换到其他输入法，关闭正在使用的程序，用原安装器卸载，再安装 2.2.0。[2.1.0 安装器](https://github.com/jack19755/DevilInput/releases/download/v2.1.0-win/DevilInput-2.1.0-x64-Setup.exe)和[旧预览版安装器](https://github.com/jack19755/DevilInput/releases/download/v1.6.0-win-preview.1/DevilInput-1.6.0-win-preview.1-x64-Setup.exe)仅用于原版的安装和卸载。

适用于 Windows 10、11 的 x64 桌面程序。本版尚未使用 Authenticode 签名。微软的[第三方输入法要求](https://learn.microsoft.com/en-us/windows/apps/develop/input/input-method-editors#requirements-for-imes)包括数字签名，Windows 或组织策略可能阻止运行或加载。请保留系统安全设置。当前未提供 32 位、原生 ARM64、安全桌面和商店应用支持。

## 怎样试打

1. 下载文件名以 `-Portable.zip` 结尾的压缩包，完整解压。
2. 双击 `DevilInput-Preview.exe`，在窗口中输入 `nihao`、`haode`、`zhengliyixia` 或 `qingbangwogaiyixiazheduandaima`。
3. 试打程序只接收本窗口的按键，不注册系统键盘。它会在窗口内保留上屏的文字，只有点击复制按钮才把内容写入剪贴板。请勿用它试打密码。

## 怎样安装到系统

1. 确认在 Windows 设置的「时间和语言」中已添加「中文（简体，中国）」。
2. 下载并保留 `-Setup.exe`。可用 PowerShell 的 `Get-FileHash` 核对所下载文件和同版 `SHA256SUMS`。双击安装器，确认管理员授权和安装提示。安装目录为 `%ProgramFiles%\DevilInput`。
3. 用 **Win + 空格** 切换到「混世魔王」。若未出现，在简体中文的「语言选项 → 键盘 → 添加键盘」手动添加，重新打开编辑器。必要时注销并重新登录。安装器不会主动指定默认输入法。
4. 卸载时先切到其他键盘，关闭使用本输入法的程序。再次双击同一个安装器，选择「否」进入卸载确认。升级前请先用原安装器卸载。

## 常用操作

| 按键 | 操作 |
| --- | --- |
| 全拼、简拼、半角单引号 | 连打、缩写或手动分音，比如 `xi'an` |
| 空格、1 到 5、鼠标 | 提交高亮候选或选取指定候选。选中部分词后可继续处理余下拼音 |
| 上下方向键、减号和等号、Page Up 和 Page Down | 移动选择、翻页 |
| 左右方向键、Home、End、退格、Delete | 移动插入点、改拼音 |
| Enter、Esc | 上屏原拼音、取消本次输入 |
| 单按 Shift | 中英切换，未完成的拼音按原文上屏 |

## 本地推断与限制

- 与 Ubuntu 2.2.0 共用 22 份基础模型、索引、字词表及配套文件和同一份统计索引 `desktop.bin`，构建时逐项核对 SHA-256。新增词图搜索、常用词序、深翻页字表、上下文消歧和跨句模型。比如先提交「汽车。」，再输入 `youxiang`，首选为「油箱」。
- 仅在内存中保留同一输入框内本输入法刚上屏的最多 32 个汉字用于消歧。20 秒无新提交、失焦、切换模式或取消时清空。系统服务不取回宿主文档的前文，不保存打字日志。应用自身、操作系统及其他键盘的行为由各自设置决定。
- 本版使用 Windows TSF，候选与预编辑文字显示在独立浮窗中。两端都编译 `core/decoder.cpp`、`core/word_search.hpp` 和相同的神经推断源码。自 2.2.0 开始，Windows TSF 和 Ubuntu IBus 通过同一个 C++ 入口完成统计重排、神经评分、跨句消歧和纠错。Windows 输出简体中文。
- 系统服务遇到已识别的密码框、只读环境或不允许同步编辑的宿主时会让应用直接处理按键。依赖宿主正确声明输入范围。自动化测试无法覆盖所有编辑器和 Windows 语言栏配置。

## 构建与验证

从 [2.2.0 的模型和词库包](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-models.tar.gz) 恢复数据，或将 `MODEL_DIR` 指向已校验的解压目录。模型清单见 `windows/models.sha256`。构建脚本将 `language.sqlite` 的词语及上下文统计、`usage.json`、`characters.json` 和 `english.txt` 转成额外的只读查询索引 `desktop.bin`。不需要新权重或二次训练。

Ubuntu 构建主机需要 MinGW-w64 x64 GCC/G++、windres、Python 3、Pillow、Noto CJK 字体、Rust 和 `x86_64-pc-windows-gnu` 标准库。脚本不安装依赖。可以通过 `RUSTC`、`PYTHON`、`CROSS` 指定现有工具链。在项目根目录运行以下命令。前两条用于校验已放在源码根目录的资源和交叉编译，最后一条用于检查本地产物。

```bash
sha256sum --check windows/models.sha256
bash windows/build.sh
(cd build/win22/dist && sha256sum --check SHA256SUMS)
```

输出包括 `DevilInput-2.2.0-x64-Setup.exe`、`DevilInput-2.2.0-x64-Portable.zip` 和 `SHA256SUMS`。安装器中有 28 个文件，试打包另有 3 个自测工具。

安装好本机 g++ 和 Wine 64 位运行时后，可对信任的本地构建执行以下命令。脚本复核 22 个资源，独立重建辅助索引，分别运行 Linux 和 Windows 版的 C++ 解码器，比较 345 个合成输入状态的前五候选和拼音消耗长度。它还测试键盘处理、直接加载 COM 和跨句模型缺失或损坏后的降级。

```bash
/usr/bin/python3 -IB lab/core_parity.py --self-test --json build/win22/parity.json
```

2.2.0 原生 Windows CI 使用一次性 Windows Server 2022 x64 环境。它另行测试简体中文语言配置、安装器、旧版卸载后升级、实际 TSF 编辑会话、COM 注册、输入法激活、重复注册和卸载。发布后可以手动运行 `.github/workflows/windows-verify.yml` 复核。请勿在日常使用的电脑上运行 CI 安装测试。
