# 混世魔王 2.2.0 · Android 九宫格试用版

**[下载 Android APK（51.5 MiB）](https://github.com/jack19755/DevilInput/releases/download/v2.2.0/DevilInput-2.2.0-Android.apk)** · [查看 2.2.0 发布页](https://github.com/jack19755/DevilInput/releases/tag/v2.2.0)

APK 的 SHA-256 为 `3ae89626eea704be28010af6d3133eba5d1dbb416f73e187c8d0adb0aa787455`。

适用于 Android 7.0 及以上的 64 位 ARM 或 x86 系统。应用 ID 为 `org.devilinput.ime`，可与「默语」并存。APK 包含模型和词库，安装和输入均无需联网。初次启用时会在应用私有目录校验并解压约 71 MiB 的只读运行资源，请为安装包和运行资源预留空间。

## 安装和试打

1. 把 `DevilInput-2.2.0-Android.apk` 复制到手机后安装，打开「混世魔王」。
2. 点「在系统中启用键盘」一行的按钮，在系统输入法列表启用「混世魔王」。返回后点「选择混世魔王」一行的按钮，切换到该键盘。
3. 在试打区输入 `64426`，按空格应上屏「你好」。离开试打区会清空内容。Android 的输入法授权提醒适用于系统键盘，请用普通文字试打，并保留备用键盘。
4. 可调节键盘高度、外观和按键振动。要停用上文消歧，关闭「参考上文选词」。

| 九宫格操作 | 预期效果 |
| --- | --- |
| `42633`、`943645494942` | 好的、整理一下 |
| `4769` | 按首字母简拼，混世魔王 |
| 输入 `64`，左侧选 `mi` | 从「你」切换到「米」 |
| `94`、分词、`26` | 显示「西安」。展开候选只选「西」，还能继续选「安」 |
| `326434` 按空格，再打 `634744` | 前文「当地」让「美食」排在「没事」之前 |
| `64462` | 末两键按反时仍可选「你好」 |
| 横滑候选栏、点右侧箭头 | 浏览或展开更多候选 |
| 长按或上滑字母键 | 输入对应数字 |
| 在删除键左滑、点「重输」 | 清空待选拼音 |
| 未组词时左右滑动空格 | 移动光标 |

英文采用 QWERTY。九宫格沿用常见的手机拼音习惯和本地「默语」项目的部分交互设计，使用原创界面与图标。数字对应的拼音可能有多种切法，首选和桌面全拼会有差异。数字错键的额外修复只在没有完整匹配、没有锁音和分词的条件下尝试，不能识别所有错拼。

## 隐私与核心

应用没有声明任何应用权限。服务上的 `BIND_INPUT_METHOD` 用于限制系统对输入法服务的绑定。应用不读剪贴板或编辑器里的原文，不保存输入日志，不使用云联想。设置保存在本机，已关闭应用备份。上屏后的文字由收到它的应用处理。

只有本键盘刚在同一文本框上屏的短前文才用于上下文消歧，最多 32 个汉字，部分标点也占长度。20 秒无新汉字、失焦、收起键盘或改变输入位置时清空。识别编辑器状态依赖 Android 和宿主应用发出的事件。密码框禁用中文候选，标记为禁止个性化学习的文本框不沿用上文。

- `native/t9.cpp` 从共享字典和拼写模型构建九键索引，以数字、分词符和锁定读音筛选拼音，再调用同一份 `core/decoder.cpp` 及 `neural/` 做解码、纠错、上下文排序。
- `native/jni.cpp` 将结果交给 Android 的 `InputMethodService`。模型加载与查询在单独线程串行执行，输入框变化后丢弃过时的查询结果。
- `package.py` 核对 Ubuntu 和 Windows 共用的 22 份资源与 `desktop.bin`。来源、许可见仓库的 `NOTICE.md`、`COPYING` 和应用内「模型、词库与开源许可」。

## 从源码构建

在 Ubuntu 的项目根目录执行。复用本机 JDK 17 以上、Android SDK Platform 35、Build Tools 35.0.0、NDK r27c、CMake 3.22 以上、Ninja 和 Python 3。可以用 `ANDROID_HOME` 和 `ANDROID_NDK_HOME` 指明 SDK 和 NDK。构建直接使用本地 SDK 工具，无需 Gradle 插件下载。

Android 移植在桌面版 `v2.2.0` 标签发布后并入 `main`。从包含 `android/` 目录的提交检出源码，将 APK 放在项目根目录的上一级。以下命令核对安装包并恢复模型，无需训练。已有完整资源的工作区可跳过此步。

```bash
echo '3ae89626eea704be28010af6d3133eba5d1dbb416f73e187c8d0adb0aa787455  ../DevilInput-2.2.0-Android.apk' | sha256sum --check --strict &&
unzip -n -j ../DevilInput-2.2.0-Android.apk 'assets/models/*' -d . &&
sha256sum --check windows/models.sha256
```

首次建立自己的签名身份时用 `bash android/init-signing.sh`。原签名位于当前用户的 `~/.android/devilinput/`，请把该目录单独私密备份，避免丢失升级能力。不要将其打进源码包。不同证书签名的 APK 无法直接覆盖安装。

```bash
bash android/test.sh
bash android/build.sh
bash android/check-apk.sh build/android/DevilInput-2.2.0-Android.apk
```

本次实测使用 Android 17 x86-64 模拟器，在飞行模式下分别加载 x86-64 库和经系统转译的 ARM64 库。已验证系统注册、同签名更新、独立应用切换文本框、密码框、短语、分词、部分选词、超时及拼音锁定。尚未在实体手机上验证系统兼容性、延迟或续航。
