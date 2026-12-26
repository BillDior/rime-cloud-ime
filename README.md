# 云词输入法 · Rime Cloud IME

一个以自然码双拼为主的 Rime 输入法项目。Android 使用 17 键布局，支持九键全拼、逐音选字、候选横滑、双手连打和滑动输入标点。Windows 和 macOS 使用 26 键配置。

**默认只在本机输入。** 无需注册或搭建服务器。项目不提供公共词库服务，安装包不带预设服务器地址、专属证书或设备凭据。

## 选择用法

| 想做什么 | 从这里开始 |
| --- | --- |
| 在 Android 上打字 | [下载 v1.1.0 ARM64 APK](https://github.com/BillDior/rime-cloud-ime/releases/download/android-v1.1.0/trime-zrm17-v1.1.0-arm64.apk) · [发布说明与校验值](https://github.com/BillDior/rime-cloud-ime/releases/tag/android-v1.1.0) · [安装指南](clients/trime-bibi/START.md) |
| 自己构建 Android 客户端 | 准备 Python 3.12、Git、JDK 17、Android SDK 36 和 Build Tools 35.0.0，[准备上游缓存及构建万象版](clients/trime-bibi/README.md) |
| 在手机和电脑间同步学习词 | [自建同步服务](deploy/mobile/README.md)，各端导入同一份服务器配置，逐台授权 |
| 在小狼毫里直接同步 | [Windows x64 托盘集成版](https://github.com/BillDior/rime-cloud-ime/releases/download/weasel-cloud-v1.0.1/WeaselCloud-0.18.0-x64-Setup-1.0.1.exe) · [安装与还原](clients/weasel-cloud/README.md)，需要已安装官方小狼毫 0.18.0 |
| 在桌面上使用独立同步工具 | [Windows / macOS 独立版](https://github.com/BillDior/rime-cloud-ime/releases/tag/desktop-sync-v1.0.0) · [接入说明](clients/desktop-sync/README.md) |
| 使用语音 | Android 长按空格输入，支持仅本地 X-ASR、自建 Qwen 服务和「说点啥」。[手机本地模型与测速](clients/trime-bibi/README.md) · [自托管 Qwen3-ASR](services/qwen3-asr/README.md) · [桌面语音](clients/desktop-voice/README.md) |

## Android

参考[构建指南](clients/trime-bibi/README.md)准备指定版本的同文源码，脚本会校验上游 ARM64 APK 并获取缺失的雾凇拼音词库。构建产物位于 `dist/`。开发签名随构建环境而异，覆盖升级前请核对签名并备份词库。手机同步和语音服务都可独立关闭。

- 点击读音后继续选下一音。退格优先撤销已选读音，可横向浏览更多候选。
- 双字母键左右滑可直接输入小写字母。长按 `WE`，滑到浮栏的 `w W e E` 之一再松手。按 `H WE L L IO` 后点选音栏「英文」，即可选 `hello`。上下滑输入数字或标点。
- v1.1.0 万象版覆盖安装后点一次「部署」。个人联想会学习常用中文搭配，长按推荐词可置顶、删除或屏蔽。联想同步默认关闭，使用前请先[更新服务端及备份脚本](deploy/mobile/README.md)。
- 支持紧凑和舒展两套主题。展开折叠屏时可在虚拟键盘设置中选择宽屏模式，关闭额外自动分割。
- 可选同步入口位于「配置 → 词库服务器」。填写系统信任的 HTTPS 地址，或导入自己的 `rime-cloud.json`。核对地址后再开启「云词库同步」。首次授权见[服务端指南](deploy/mobile/README.md)。

## 桌面和普通同文配置包

在安装 Python 3.12 的电脑上运行

```sh
python scripts/fetch_upstream.py --no-extra-dicts
python scripts/build_bundle.py --zip
```

解压对应的 `dist/rime-windows.zip` 或 `dist/rime-macos.zip` 到已备份的 Rime 用户目录，再重新部署。也可检查并使用 [Windows](scripts/install_windows.ps1) 或 [macOS](scripts/install_macos.sh) 安装脚本。普通同文可使用 `dist/rime-android.zip`，定制版的触控处理和内置同步需要编译 APK。

Windows x64 小狼毫 0.18.0 用户可安装[托盘集成版](clients/weasel-cloud/README.md)。右键小狼毫图标即可设置云词库和立即同步，空闲定时器也在小狼毫进程中运行。已有本项目方案时无须重新部署。迁移前先停用旧工具的自动任务。

桌面配置包另附[独立同步工具](clients/desktop-sync/README.md)，默认关闭。部署后打开 Rime 用户目录的 `cloud-sync` 文件夹，在 Windows 双击 `CloudSync.cmd`，macOS 双击 `CloudSync.command`。脚本版需带 Tcl/Tk 的 Python 3.12 或更高版本。两种方式均可导入手机使用的服务器配置。一次只启用一套自动同步，请勿跨设备复制运行中的数据库。

如需分类词库，运行下载命令时去掉 `--no-extra-dicts`。可选语法模型使用 `--with-grammar`。导入自己导出的百度词库见 [导入工具](scripts/import_baidu_dict.py)。生成的本地配置包可能包含个人词条，分享前请重新检查。

## 维护与隐私

授权的服务器可以读取学习词。只连接信任的服务器。不要上传运行数据、服务器配置、密钥、通讯录、个人词表或原始备份。自维护词表和快捷短语缺失时，构建器会创建空表。服务端配对和管理边界见[部署说明](deploy/mobile/README.md)。

```sh
python -m pip install PyYAML
python -m unittest discover -s tests -v
python scripts/check_release.py
```

[项目索引](INDEX.md) · [发布检查](RELEASING.md) · [上游来源与许可](NOTICE.md)
