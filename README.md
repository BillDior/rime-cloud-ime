# 云词输入法 · Rime Cloud IME

一个以自然码双拼为主的 Rime 输入法项目。Android 使用 17 键布局，支持九键全拼、逐音选字、候选横滑、双手连打和滑动输入标点。Windows 和 macOS 使用 26 键配置。

**默认只在本机输入。** 无需注册或搭建服务器。项目不提供公共词库服务，安装包不带预设服务器地址、专属证书或设备凭据。

## 选择用法

| 想做什么 | 从这里开始 |
| --- | --- |
| 在 Android 上打字 | [下载 v14 ARM64 APK](https://github.com/BillDior/rime-cloud-ime/releases/download/v14/trime-zrm17-v14-arm64.apk) · [发布说明与校验值](https://github.com/BillDior/rime-cloud-ime/releases/tag/v14) · [安装指南](clients/trime-bibi/START.md) |
| 自己构建 Android 客户端 | 准备 Python 3.12、Git、JDK 17、Android SDK 36 和 Build Tools 35.0.0，运行 `python scripts/build_trime.py --fetch` |
| 在手机和电脑间同步学习词 | [自建同步服务](deploy/mobile/README.md)，各端导入同一份服务器配置，逐台授权 |
| 在桌面上使用 | 安装小狼毫或鼠须管，按下文生成配置包。已安装的可直接下载 [Windows x64 云同步](https://github.com/BillDior/rime-cloud-ime/releases/download/desktop-sync-v1.0.0/RimeCloudSync-1.0.0-windows-x64.exe) · [macOS 云同步](https://github.com/BillDior/rime-cloud-ime/releases/download/desktop-sync-v1.0.0/RimeCloudSync-1.0.0-macos.pyz) · [接入说明](clients/desktop-sync/README.md) |
| 使用语音 | Android 可选接入独立的「说点啥」应用，长按空格输入。[手机本地模型与测速](clients/trime-bibi/README.md) · [自托管 Qwen3-ASR](services/qwen3-asr/README.md) · [桌面语音](clients/desktop-voice/README.md) |

## Android

从项目根目录构建。脚本会取得指定版本的同文源码、校验上游 ARM64 APK，并获取缺失的雾凇拼音词库。构建产物位于 `dist/`。开发签名随构建环境而异，覆盖升级前请核对签名并备份词库。手机同步和语音服务都可独立关闭。

- 点击读音后继续选下一音。退格优先撤销已选读音，可横向浏览更多候选。
- 在双字母键上左右滑可直接输入英文字母。例如 `WE` 左滑输入 `w`，右滑输入 `e`。上下滑输入数字或标点。
- 支持紧凑和舒展两套主题。展开折叠屏时可在虚拟键盘设置中选择宽屏模式，关闭额外自动分割。
- 可选同步入口位于「配置 → 词库服务器」。填写系统信任的 HTTPS 地址，或导入自己的 `rime-cloud.json`。核对地址后再开启「云词库同步」。首次授权见[服务端指南](deploy/mobile/README.md)。

## 桌面和普通同文配置包

在安装 Python 3.12 的电脑上运行

```sh
python scripts/fetch_upstream.py --no-extra-dicts
python scripts/build_bundle.py --zip
```

解压对应的 `dist/rime-windows.zip` 或 `dist/rime-macos.zip` 到已备份的 Rime 用户目录，再重新部署。也可检查并使用 [Windows](scripts/install_windows.ps1) 或 [macOS](scripts/install_macos.sh) 安装脚本。普通同文可使用 `dist/rime-android.zip`，定制版的触控处理和内置同步需要编译 APK。

两个桌面配置包均内置[云词库设置](clients/desktop-sync/README.md)，默认关闭。部署后打开 Rime 用户目录的 `cloud-sync` 文件夹，在 Windows 双击 `CloudSync.cmd`，macOS 双击 `CloudSync.command`。需要带 Tcl/Tk 的 Python 3.12 或更高版本。导入手机使用的服务器配置，核对并批准电脑的独立指纹，点「立即同步」。收到回执后可开启每 30 分钟一次的空闲同步。

已经使用本项目的 `my_rime_ice` 词库时，直接使用[免解压单文件版](https://github.com/BillDior/rime-cloud-ime/releases/tag/desktop-sync-v1.0.0)即可。Windows 版自带运行环境。迁移前先停用其他自动同步工具，详见[迁移和故障排查](clients/desktop-sync/README.md)。请勿跨设备复制运行中的数据库。

如需分类词库，运行下载命令时去掉 `--no-extra-dicts`。可选语法模型使用 `--with-grammar`。导入自己导出的百度词库见 [导入工具](scripts/import_baidu_dict.py)。生成的本地配置包可能包含个人词条，分享前请重新检查。

## 维护与隐私

授权的服务器可以读取学习词。只连接信任的服务器。不要上传运行数据、服务器配置、密钥、通讯录、个人词表或原始备份。自维护词表和快捷短语缺失时，构建器会创建空表。服务端配对和管理边界见[部署说明](deploy/mobile/README.md)。

```sh
python -m pip install PyYAML
python -m unittest discover -s tests -v
python scripts/check_release.py
```

[项目索引](INDEX.md) · [发布检查](RELEASING.md) · [上游来源与许可](NOTICE.md)
