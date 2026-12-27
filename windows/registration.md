# Windows x64 注册和验证

本版面向 Windows 10、11 的 x64 桌面程序。键盘服务是进程内 TSF DLL。请保留安装器，卸载时需要同一份文件。只想试打时，可从免安装包运行 `DevilInput-Preview.exe`，预览窗口不会注册系统键盘。

## 使用前

微软的 [第三方输入法要求](https://learn.microsoft.com/en-us/windows/apps/develop/input/input-method-editors#requirements-for-imes) 包含数字签名。请把没有受信任 Authenticode 签名的构建视为测试版。文件摘要可核对下载是否一致，不能证明发布者身份。Windows 或组织策略可能阻止安装或加载。遇到这种情况，请保留系统防护和证书设置，改用获信任的构建。

1. 在「设置 → 时间和语言」确认已添加「中文（简体，中国）」。Windows 11 在「语言和区域」中操作，Windows 10 在「语言」中操作。
2. 双击安装器，确认管理员授权及目标目录。安装器只会使用系统提供的 `%ProgramFiles%\DevilInput`。词库和模型随包提供。
3. 按 **Win + 空格**，手动切换到「混世魔王」。若没有显示，进入简体中文的「语言选项 → 键盘 → 添加键盘」，选择「混世魔王」。必要时重开应用或注销后再登录。
4. 在 x64 桌面编辑器的新文档中输入 `haode` 和 `zhengliyixia`，检查候选、空格上屏、退格、Esc 取消及切回原输入法。预览窗口和自动化检查都不能代替这一步。

安装器会尝试给**运行安装器的账号**启用此键盘。如果在 UAC 提示中输入了另一个管理员的凭据，日常账号可能仍需手动添加。机器注册成功只说明系统已接收服务和简体中文配置，不能保证每个账号的语言列表已更新。

## 卸载与更新

切到其他输入法，关掉预览和正在使用输入法的应用。双击原安装器，在已有安装的选择框点「否」进入卸载确认。文件占用时先关闭应用，必要时注销后重试。卸载不会结束其他进程。其他账号的语言列表中若有残留条目，可以在对应账号的语言选项中移除。

同一安装器可重新注册内容一致的安装。更换版本前请先用原安装器卸载。如果安装目录含陌生文件、缺少文件、文件内容不同或包含重解析点，安装器会中止。请保留原文件，查明差异后再处理。安装器不会递归删除目录。

## 变更范围

- 安装器使用 [SHGetKnownFolderPath](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shgetknownfolderpath) 获取 Program Files。首次安装会新建目录和文件。每次注册或注销前，安装器逐字节比对磁盘文件与内嵌内容，保持文件句柄打开，以绝对路径调用 [LoadLibraryExW](https://learn.microsoft.com/en-us/windows/win32/api/libloaderapi/nf-libloaderapi-loadlibraryexw) 加载输入法，调用 DLL 导出的注册或注销函数。
- 64 位 COM 项位于 `HKLM\SOFTWARE\Classes\CLSID\{D870B776-BB1F-467B-BCAB-7FE7EDECCB5E}`。`InprocServer32` 指向已安装的 `DevilInput.dll`，线程模型为 `Apartment`。已指向不同路径的同名类会阻止操作。详见 [TSF 文本服务注册](https://learn.microsoft.com/en-us/windows/win32/tsf/text-service-registration)。
- [RegisterProfile](https://learn.microsoft.com/en-us/windows/win32/api/msctf/nf-msctf-itfinputprocessorprofilemgr-registerprofile) 注册语言 `0x0804`、配置 `{BA725024-8BBC-4951-91EE-5B77AAD302B5}` 和 DLL 的第一个图标。仅登记键盘与系统托盘[类别](https://learn.microsoft.com/en-us/windows/win32/tsf/predefined-category-values)。未声明安全桌面和沉浸式应用支持。没有搭配 32 位 DLL，详见 [TSF 的跨位数限制](https://learn.microsoft.com/en-us/windows/win32/tsf/64-bit-platform-considerations)。
- [InstallLayoutOrTip](https://learn.microsoft.com/en-us/windows/win32/tsf/installlayoutortip) 只传入本输入法配置，必要时回退到 [EnableLanguageProfile](https://learn.microsoft.com/en-us/windows/win32/api/msctf/nf-msctf-itfinputprocessorprofiles-enablelanguageprofile)。不设置默认输入法、不移除其他键盘、不修改区域、安全策略或证书，也不遍历其他用户配置。
- 注册失败时，安装器尝试撤回本次新建的文件及注册项。卸载时仅禁用本账号的对应配置、注销本服务的类别和[语言配置](https://learn.microsoft.com/en-us/windows/win32/api/msctf/nf-msctf-itfinputprocessorprofilemgr-unregisterprofile)，移除自己的 COM 项及已核对文件。删除文件失败会尝试恢复已删文件并重新注册。若系统拒绝回滚，安装器会报告错误。

## 开发者检查

安装器是 GUI 程序。自动化脚本应等待进程退出并检查退出码。成功为 0，失败为非零。安装和卸载测试会更改 Windows 配置，请使用专用 Windows 测试环境。

| 命令参数 | 行为 |
| --- | --- |
| `--verify` | 只检查内嵌文件清单、x64 PE 头、词库和模型格式标识。UAC 清单仍可能要求授权。 |
| `--install --quiet` | 无交互安装或重新注册同一版本。 |
| `--uninstall --quiet` | 无交互卸载同一版本。 |

开发构建中的 `DevilInput-ComTest.exe` 不会执行注册，也不会模拟按键。默认模式要求同目录有 `DevilInput.dll`。

| 命令 | 检查项 |
| --- | --- |
| `DevilInput-ComTest.exe` | DLL 导出、COM 类工厂、输入处理器、按键接口及释放后的可卸载状态。 |
| `DevilInput-ComTest.exe --registered` | 64 位机器 COM 项、TSF 简体中文键盘配置，以及以 COM 创建的服务和按键接口。 |
| `DevilInput-ComTest.exe --registered --activate` | 在专用测试环境中切到简体中文，调用系统 ActivateProfile，检查活动键盘及前台按键处理器，结束后停用并尝试恢复原输入语言。 |
| `DevilInput-ComTest.exe --removed` | 检查本服务的 64 位机器 COM 项已不存在。 |

跨平台编译和 Wine 中的直接加载测试都无法确认真实 Windows 中的签名策略、用户语言列表、候选窗定位或跨应用输入行为。
