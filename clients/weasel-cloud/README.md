# 小狼毫 0.18.0 · 云词库集成版

[下载安装程序 1.0.1](https://github.com/BillDior/rime-cloud-ime/releases/download/weasel-cloud-v1.0.1/WeaselCloud-0.18.0-x64-Setup-1.0.1.exe) · [发布说明、校验值和对应源码](https://github.com/BillDior/rime-cloud-ime/releases/tag/weasel-cloud-v1.0.1)

**遇到 Windows 错误 299 或 ReadProcessMemory 提示时**，关闭旧安装程序，改用 1.0.1。新版只在小狼毫运行时核对一次程序路径，随后等待正常退出。若提示仍在运行，可先在托盘退出小狼毫，安装后从开始菜单打开。1.0.1 和 1.0.0 包含相同的小狼毫服务程序。已看到「云词库设置」的用户无需重装。若安装框显示「还原官方小狼毫」，点「取消」即可保留集成版。

这是基于[官方小狼毫 0.18.0](https://github.com/rime/weasel/releases/tag/0.18.0) 的社区修改版，适用于 Windows 10 / 11 x64。右键小狼毫托盘图标即可打开「云词库设置」或「立即同步云词库」。原来的「用户资料同步」继续执行 Rime 本地同步。

服务器连接、配置界面和空闲定时器编译在 `WeaselServer.exe` 内。词库合并由小狼毫自带的 `WeaselDeployer.exe` 完成。无需 Python、额外常驻程序或 Windows 计划任务。

## 安装和还原

1. 需要已安装官方 x64 小狼毫 0.18.0，并使用本项目的 `my_rime_ice` 词库。新用户先按[项目说明](../../README.md)部署 26 键方案并选一次中文词。已有用户可保留当前设置和设备 ID。
2. 备份用户目录，完成当前输入。若另有同步工具，先完成最后一次同步并停用旧任务。用过「桌面云词库 1.0.0」的用户只需关闭其自动同步，**不要点断开服务器**，以便继续使用这台电脑的授权。
3. 从上方发布页下载 EXE，核对 SHA256SUMS.txt。安装程序未做代码签名。以普通用户双击，检查目录，确认后允许 Windows 的管理员权限请求。安装程序会校验官方服务、部署工具和配套 DLL，短暂停止小狼毫，将原文件备份为 `WeaselServer.official-0.18.0.bak`，只替换服务程序。安装前正在运行的小狼毫会由普通用户进程重新启动。
4. 若小狼毫未运行，从开始菜单打开。无需解压、重装输入法或重新部署已有的 Rime 配置。遇到版本或文件不匹配时安装会停止，请勿手动替换其他版本的文件。
5. 还原时在云词库设置里关闭自动同步，再运行**同一份**安装程序。词库和本机配对信息保留。安装其他版本的官方小狼毫可能覆盖集成功能，建议升级前先还原。

## 连接手机使用的服务器

- 打开「云词库设置」。已有独立版 1.0.0 配对时先核对地址和指纹，直接点「立即同步」。使用其他工具的旧凭据不会自动迁移。
- 新设备可点「导入配置」选择手机使用的 `rime-cloud.json`，或填写使用系统信任证书的 HTTPS 地址。公开安装包没有预设私服。自签证书必须由可信渠道导入。
- 在[自托管服务管理页](../../deploy/mobile/README.md)核对四组指纹后允许同步。若同一安装 ID 被旧工具占用，只撤销这台电脑对应的旧授权，服务器会保留历史快照。申请超时后点击「重新配对」。
- 点「立即同步」查看回执时间和正词频记录数。之后可开启自动同步。小狼毫运行期间每 30 分钟检查一次，空闲满 60 秒才执行。失败时保留上次成功回执，可以手动重试。
- 仅交换 `my_rime_ice.userdb.txt` 快照。服务器和同一实例的授权设备可读取学习词、使用频次和已合并的记录。配置和凭据存放在当前用户的 `%LOCALAPPDATA%\RimeCloudIME`，凭据由 Windows DPAPI 保护。断开会删除本机凭据，仍需在服务端撤销授权。已合并的词保留在本机。

## 构建与测试

修改以 [构建脚本](../../scripts/build_weasel.py) 中的 `integrate` 函数和本目录 C++ 代码为准。脚本对指定版本的菜单和事件处理代码逐处检查，在输出目录生成修改版源码，不改动上游检出。C# 安装程序只负责一次性升级或还原。

在 Windows x64 的 VS 2022 开发者终端中使用 MSVC 14.44、ATL、Windows SDK 10.0.26100、.NET Framework 4.8 和 Python 3.12。检出上游提交 `4a21139c6cbd7157da36e404369e9ab596b931e6`。准备 [Boost 1.86.0](https://archives.boost.io/release/1.86.0/source/boost_1_86_0.tar.bz2) 源码和 [librime 1.19.0 Windows clang x64](https://github.com/rime/librime/releases/tag/1.19.0) 的 dist 目录。下面命令假定三者分别在 deps 下，发布页的源码附件已含上游所需源文件和 librime 接口文件。

```powershell
python scripts/build_weasel.py --source deps/weasel --boost deps/boost_1_86_0 --rime deps/rime --tests
```

安装程序生成在 `dist/weasel`。仅在无运行中小狼毫及自定义用户目录的隔离 Windows 测试机上运行集成测试。设置 `WEASEL_TEST_BUILD` 为上述输出目录，`WEASEL_TEST_STOCK` 为官方安装包解出的 x64 文件目录，包含原版 WeaselServer、WeaselDeployer、rime.dll、WinSparkle.dll 和 data。测试使用临时词库和本机 HTTPS 服务器，需 OpenSSL。

```powershell
python -m unittest discover -s tests -p test_weasel_cloud.py -v
```

上游小狼毫由 RIME 开发者维护，按 GPLv3 授权。本项目在 2026 年 12 月修改了托盘菜单、同步逻辑和升级流程。请保留 [GPLv3](../../licenses/Trime-GPL-3.0.txt) 和上游许可声明。
