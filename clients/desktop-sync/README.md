# 桌面云词库 · 独立版

Windows x64 用户也可选择[小狼毫托盘集成版](../weasel-cloud/README.md)。迁移时请关闭本工具的自动同步，保留本机配对，避免两套任务同时读写词库。

Windows 小狼毫和 macOS 鼠须管可以与 Android 共用[自托管词库服务](https://github.com/BillDior/rime-cloud-ime/blob/master/deploy/mobile/README.md)。入口随本项目的桌面配置包安装。输入法托盘里的原生「同步」仍只负责 Rime 本地同步。云同步默认关闭，不影响离线打字。

## 已部署输入法，直接下载

已经使用本项目的 `my_rime_ice` 词库时，下载对应的[单文件版](https://github.com/BillDior/rime-cloud-ime/releases/tag/desktop-sync-v1.0.0)，无需解压或重新部署。正在使用旧同步工具的用户请先按下方迁移说明停用原任务。

- [Windows x64](https://github.com/BillDior/rime-cloud-ime/releases/download/desktop-sync-v1.0.0/RimeCloudSync-1.0.0-windows-x64.exe) 双击打开，自带 Python。选择「添加到开始菜单」或「开启自动同步」时，会把程序保存到 `%LOCALAPPDATA%\RimeCloudIME\bin`。以后可从开始菜单打开。更新单文件版后，重新点一次「添加到开始菜单」即可更新这份程序。关闭同步后如需卸载，可断开服务器，移除该程序及其开始菜单快捷方式。
- [macOS](https://github.com/BillDior/rime-cloud-ime/releases/download/desktop-sync-v1.0.0/RimeCloudSync-1.0.0-macos.pyz) 需要带 Tcl/Tk 的 Python 3.12 或更新版。将文件保存到固定目录，在该目录运行 `python3 -Es RimeCloudSync-1.0.0-macos.pyz`。开启自动同步后请保留这个文件。

打开后从下方第 3 步开始。Windows 可用 PowerShell 的 `Get-FileHash` 核对发布页提供的 SHA256SUMS.txt。单文件程序未做代码签名。

## 第一次连接

1. 安装带 Tcl/Tk 的 Python 3.12 或更高版本，使用小狼毫 0.18.0 或更新版，或支持 `--sync` 的鼠须管。先部署本项目的 26 键方案，输入中文选一次词。每台设备保留自己的 `installation.yaml`，无需改 `sync_dir`。
2. 打开 Rime 用户目录中的 `cloud-sync` 文件夹。Windows 双击 **CloudSync.cmd**，macOS 双击 **CloudSync.command**。默认目录分别是 `%APPDATA%\Rime` 和 `~/Library/Rime`。如果 Finder 解压后启动器没有执行权限，可在这个文件夹的终端运行 `bash CloudSync.command`。
3. 点击「导入配置」，选择手机使用的 `rime-cloud.json`。仅接受地址和可选的公开证书。使用系统信任的证书时，也能直接填写 HTTPS 地址。核对目标后确认。
4. 在服务端管理页逐组核对电脑显示的四组指纹，允许这台设备。30 分钟后未批准，点「重新申请配对」。电脑与手机各有自己的指纹。
5. 点击「立即同步」，确认上次回执的时间和有效词条数。两端各选一个新词后，可以依次在电脑、手机、电脑点一次同步验证互通。词条数统计快照中使用次数为正的记录，已拉黑的词不计入。
6. 按需点「开启自动同步」。登录期间每 30 分钟检查一次，空闲满 60 秒才开始，忙碌时跳过本轮。Windows 可点「添加到开始菜单」，从「云词输入法」中打开设置或「立即同步云词库」。

## 已有配置或旧的同步工具

- 已经在用本项目的 `my_rime_ice` 词库时，可直接打开源码中的启动器。也可在仓库根目录运行 `python scripts/build_bundle.py --sync-only`，把 `dist/rime-cloud-sync.zip` 里的 `cloud-sync` 文件夹解压到固定目录。无需覆盖方案、重装输入法或重新部署。开启定时任务后请保留这个路径。
- 先在原工具完成最后一次同步，备份本机配置和词库，停用原工具的自动同步。保留本机安装 ID 和用户词库。新客户端会独立生成凭据，不会读取旧工具的密钥。
- 如果服务端提示同一安装 ID 已占用，核对新旧指纹后，只撤销原来这台电脑的授权，再允许新指纹。服务端保留历史快照，第一次同步会通过 Rime 合并。不要撤销其他设备或删除云端目录。
- 配置包的脚本版升级时，直接更新文件并保留路径即可。移动目录前请先关闭自动同步，移动后重新开启并更新快捷方式。

## 数据和故障排查

只交换 `my_rime_ice.userdb.txt` 文本快照，包含学习词、词频、已合并的其他设备记录和服务端维护的词。快捷短语文件、联系人文件、语音、输入法配置和运行中的数据库都不会发送。已学到的个人信息可能出现在快照中。服务器和同一实例的授权设备可读取这些记录。

Windows 通过小狼毫的 `/dict backup` 和 `/dict restore` 导出与合并。macOS 调用鼠须管 `--sync`，会按 Rime 的配置同时处理本地同步目录内的其他词库。请避免用其他同步软件同时写入该目录。不要跨设备直接覆盖 `*.userdb`。

- 设备凭据由 Windows DPAPI 或 macOS 登录钥匙串保护。设置、最近回执和锁位于 `%LOCALAPPDATA%\RimeCloudIME` 或 `~/Library/Application Support/RimeCloudIME`。请勿分享这些数据。
- 自动同步由当前用户的 Windows 任务计划程序或 macOS LaunchAgent 执行。「关闭自动同步」保留手动入口。「断开服务器」移除本机凭据，请同时在管理页撤销授权。已合并的词仍在本机，更换服务器再同步可能将这些词传给新服务器。
- 证书校验失败时，先向管理员核对地址和证书。自签证书更换后需断开、导入新配置并重新授权。请勿关闭证书检查。
- 没有新快照时，请确认输入法已启用、最近选过中文词、词库为 `my_rime_ice`，且没有正在部署。自定义 `sync_dir` 应使用本机绝对路径。单份快照上限 4 MiB，服务端合计上限 12 MiB。
- 在本目录运行 `python cloud.py status` 查看状态，`python cloud.py sync` 手动同步。macOS 可将命令中的 `python` 改为 `python3`。其余命令见 `python cloud.py --help`。
