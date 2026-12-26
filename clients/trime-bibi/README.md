# 同文17键（说点啥）v14

[安装、设置和手机测速指南](START.md)随 `dist/trime-zrm17-v14-kit.zip` 分发。测速位于「常规 → 语音测速」。三段样例由 Windows 系统语音合成，为 16 kHz 单声道 PCM16。

升级后可到「配置 → 词库服务器」开启学习词同步。每台设备单独授权，操作见 [开通指南](START.md)。默认不连接任何词库服务器。可填写 HTTPS 地址，也可导入自托管服务生成的配置。

## 在手机上使用

1. 安装 `dist/trime-zrm17-v14-arm64.apk`，打开「同文17键（说点啥）」，启用并切换到它。首次打开等「部署完成」再试打。这个 ARM64 测试包使用本机 Android 开发签名，包名为 `com.osfans.trime.bibi.zrm17`，可以和原版及此前的共存版并存。
2. 保留独立应用「说点啥」`com.brycewg.asrkb`。在它的「设置 → 输入设置」保留「允许外部输入法联动（AIDL）」。新键盘默认开启联动。第一次长按空格如出现麦克风权限提示，同意后再按住说话。
3. 新包内置公开雾凇词库和 17 键布局，不自动导入个人词库、同步信息或旧版学习记录。替换前用旧版的「用户词典」导出备份，并备份自定义短语和配置。需要个性化内容时将相应文件导入新版本并部署。确认新包能独立工作后再按需卸载旧输入法。卸载应用会删除其专用目录。
4. 保持旧共存版的用户也可以单独使用下面的本地模型设置。只有新 APK 提供改过的候选条、输入框内语音预编辑和测速和触摸处理。已有 v8 配置的旧共存版可手工备份并覆盖 `dist/v9-patch.zip` 中的 6 个配置文件后重新部署。旧版默认显示编号选音，横滑灰色选音行翻候选。新 APK 已内置所需配置，无需再套该补丁。

## 把识别放在手机上

在「说点啥」4.7.2 中进入「语音识别设置」，把「语音识别服务商」切到 **X-ASR（本地）**。这个设置会影响使用同一服务的其他入口。

| 选项 | 首次建议 |
| --- | --- |
| 模型版本 | 中英（480 ms），约 530 MB。点「一键下载模型」，等到「模型已安装」 |
| 积极加载模型 | 开。第三方输入法联动时首次仍可能需要加载 |
| 模型卸载策略 | 先用 15 分钟，若能接受内存占用可试「始终保持」 |
| 线程数 | 先用默认值 |
| AI 后处理、启用备用引擎 | 做离线测速时都关闭，避免额外处理或请求在线服务 |

按住空格时，X-ASR 连续接收音频并返回中间文字，同文在输入框内原位更新预编辑文本。松手定稿后只提交一次，键盘仅显示录音波形。480 毫秒是音频分块长度，还要计入推理和模型需要的后续音频。短句可能在松手时才出现。中英混说的准确度要用自己的语速和专有名词验证。

若应用内下载失败，可选「从本地导入模型」，选择[说点啥发布的 X-ASR 中英 480 ms 模型 ZIP](https://github.com/BryceWG/BiBi-Keyboard/releases/download/models/sherpa-onnx-streaming-x-asr-480ms-zh-en.zip)，无需解压。SHA-256 为 `56b5be59a57aa7893b98040690c87238f026cb1c9cd58db98547be9ecd43ee87`。

### 较小的备选模型

选 **SenseVoice → Small（int8）**，约 160 MB。设「识别语言」为「自动」，开启「启用伪流式预览（固定时长分句）」。这个模型约每积累 800 毫秒音频尝试一次分段预览，松手后重新识别整段。可直接下载或选择[官方模型 ZIP](https://github.com/BryceWG/BiBi-Keyboard/releases/download/models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.zip)。SHA-256 为 `1076e5a7db512f5c40c3103da4e6c9a14bd04be535c65a603fddccafc8e48cdc`。

### 验证离线效果

下载后可开飞行模式，连续两次说「请在 Android 上打开 Wi-Fi 设置」，对比首次和再次按住到出字、松手到上屏的等待时间。这样能区分模型启动时间与识别时间。想切回原服务，在「语音识别服务商」改回之前的选项即可。

本次只对备选 SenseVoice Small int8 做了电脑端离线识别试验。用 Windows 自带中文合成语音、16 kHz 单声道、自动语言和 ITN，整句识别保留了 Android 和 WiFi，但把 Teams 写成了 tams，把 GitHub 写成了 gitthub。按 800 毫秒分割后的预览错误更多。样例不能代表真人录音，也不能用来估算手机上 X-ASR 的速度或准确率。

[X-ASR 模型说明](https://github.com/Gilgamesh-J/X-ASR) · [说点啥本地模型选项](https://github.com/BryceWG/BiBi-Keyboard/blob/v4.7.2/app/src/main/java/com/brycewg/asrkb/ui/settings/compose/screens/AsrLocalModelSpecs.kt) · [X-ASR 流式处理](https://github.com/BryceWG/BiBi-Keyboard/blob/v4.7.2/app/src/main/java/com/brycewg/asrkb/asr/XAsrStreamSession.kt) · [SenseVoice 分段预览](https://github.com/BryceWG/BiBi-Keyboard/blob/v4.7.2/app/src/main/java/com/brycewg/asrkb/asr/PushPcmPseudoStreamAsrEngine.kt)

## 键盘复测

[v14 快打回归记录和复现步骤](TYPING-V14.md)包括独立测试包、按键顺序、键缝纠偏、组词撤销和候选耗时。

- 按 `YU WE H V`，选 `she` 后可以再点 `hui`。退格一次回到上一处选音，不删除末尾编码。
- 按 `M Z YU IO FG H`，第一音是 `mei`，点「选字」选「美」后进入下一个音节。选音行有多个读音时可长按最左边的读音进入选字，或直接点候选中的单字。
- 输入「社会主义」时保留首选，首屏优先放「社会」和「射、设、舍」等同音候选。滑动白色候选行查看更多。实际顺序受学习记录影响。
- 横滑 `WE` 可直接输入 `w` 或 `e`，仍在中文模式。未确认的编码会保留。单字母键左右滑都输出该字母。
- 相邻两指交叠时，下一键落下会先结算上一键。两种松手顺序均应保留落键顺序。同一个键收到两个触点也应输出两次。连按 `YU WE H V V YU YU IO` 应得到 `yw hv vy yi`。

## 从源码构建

基于 [Trime BiBi 3.3.13](https://github.com/BryceWG/trime-bibi-keyboard/tree/378cd8d85fd855f2585701840f4ac3e84dff80a4)，补丁在 `zrm17.patch`，沿用上游 GPL-3.0-or-later。源标签中的 JNI 声明与该版本的发布库不同，补丁按同文 v3.3.13 的统一响应接口适配。Gradle 编译修改后的 Kotlin 客户端，复用经过 SHA-256 校验的上游 ARM64 原生库及基础资源。

用 Android SDK 36、Build Tools 35.0.0、JDK 17 或更高版本和 Python 3.12+。下面的命令会自动下载所需文件并检查 APK 的 SHA-256。手动准备时，将[对应的上游 APK](https://github.com/BryceWG/trime-bibi-keyboard/releases/tag/3.3.13) 放入 `.cache/apk/trime-bibi-3.3.13-arm64-v8a.apk`。在项目根目录运行以下命令，已有缓存会自动复用。

```powershell
python scripts/build_trime.py --fetch
python -m unittest discover -s tests -v
```

构建脚本在 `.cache/trime-bibi` 拉取固定版本，检查并应用源码补丁，在单独的目录组装公共词库，并生成 `dist/trime-zrm17-v14-arm64.apk`。更新键盘时需使用与上次相同的签名，保留本机的签名密钥。

## 语音输入和测速回归测试

在已安装对应 APK 的 Android 测试设备上，在 `.cache/trime-bibi` 运行下面的命令。测试使用 Android 文本框验证临时结果替换、单次定稿、取消、切换输入框和选区保护，用 Android 触摸分发验证异键连打、同键重叠、触点取消与滑动，并用本地 Binder 模拟语音回调和帧传输。不会访问真实麦克风。用 `adb -s` 指定测试设备。

```powershell
.\gradlew.bat :app:assembleDebugAndroidTest
adb -s $serial install -r app/build/outputs/apk/androidTest/debug/com.osfans.trime.bibi-3.3.13-zrm17-debug-androidTest.apk
adb -s $serial shell am instrument -w com.osfans.trime.bibi.zrm17.test/com.osfans.trime.VoicePreviewSmoke
```
