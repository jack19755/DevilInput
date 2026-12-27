# 混世魔王拼音 · Windows x64 预览版

[下载 1.6.0-win-preview.1](https://github.com/jack19755/DevilInput/releases/tag/v1.6.0-win-preview.1) · [对应源码](https://github.com/jack19755/DevilInput/tree/v1.6.0-win-preview.1/windows) · [注册范围和卸载说明](registration.md)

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

- 词典含 546,407 条去重的字词读音记录。自带 1.6.0 的正反向语言模型、上下文模型和两份纠错权重，模型按需加载。安装及输入都无需联网、下载依赖或重新训练。
- 仅在内存中保留同一输入框内本输入法刚上屏的最多 32 个汉字用于消歧。20 秒无新提交、失焦、切换模式或取消时清空。系统服务不取回宿主文档的前文，不保存打字日志。应用自身、操作系统及其他键盘的行为由各自设置决定。
- 本版使用 Windows TSF，候选与预编辑文字显示在独立浮窗中。与 Ubuntu 版共享神经网络权重，切分、词频和部分排序规则有差异。目前输出简体中文。复杂错拼和简拼混用仍可能需要手选，如 `xbyiqichifnba` 的「下班一起吃饭吧」可能在第二位。
- 系统服务遇到已识别的密码框、只读环境或不允许同步编辑的宿主时会让应用直接处理按键。依赖宿主正确声明输入范围。自动化测试无法覆盖所有编辑器和 Windows 语言栏配置。

## 从源码构建

Ubuntu 主机需要 MinGW-w64 x64 GCC/G++、windres、Python 3 及 Pillow、Noto CJK 字体、Rust 和 `x86_64-pc-windows-gnu` 标准库。构建脚本不安装依赖。可以用环境变量 `RUSTC`、`PYTHON` 和 `CROSS` 指定本机工具链。在对应标签的干净仓库根目录准备模型和固定版雾凇拼音文件。

```bash
mkdir -p build/windows/rime
cd build/windows
curl -fLO https://github.com/jack19755/DevilInput/releases/download/v1.6.0/DevilInput-1.6.0-models.tar.gz
echo '7194c4b7c641f7bfeedc9cdb9dedff30f26be8a796cb0c6942086e99d6acca27  DevilInput-1.6.0-models.tar.gz' | sha256sum -c -
tar -xzf DevilInput-1.6.0-models.tar.gz
for file in base 8105; do
    curl -fL "https://raw.githubusercontent.com/iDvel/rime-ice/1b6b7d8f02889df9a7fb17e6597bcb4b3835c8f9/cn_dicts/$file.dict.yaml" -o "rime/$file.dict.yaml"
done
cd ../..
MODEL_DIR=build/windows/DevilInput-1.6.0-models RIME_DIR=build/windows/rime windows/build.sh
```

`windows/lexbuild.py` 核对原词表摘要并生成内存映射索引。输出在 `build/windows/dist`。仅在独立 Windows 测试机执行 `windows/ci.ps1`，它会实际安装和卸载测试版。更多细节见 [registration.md](registration.md)。第三方资料与许可见 [NOTICE.md](../NOTICE.md) 和 [COPYING](../COPYING)。
