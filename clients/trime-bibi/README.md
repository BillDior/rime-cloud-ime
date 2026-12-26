# 同文 17 键 v1.1.0

[安装与模式切换指南](START.md)随 `dist/trime-v1.1.0-grammar/trime-zrm17-v1.1.0-kit.zip` 分发。保留包名 `com.osfans.trime.bibi.zrm17` 和本机开发签名。更新后先在「常规 → 语音输入与测速」导入模型，选择仅本地，或设置家庭语音地址和密钥并自检后选择家庭优先。原 AIDL 仍可手动选择。云词库的服务器配对和凭据与语音独立。

v1.1.0 沿用 v1.0.0 万象版的模型和包名。中文 17 键下滑 Q 直接输入英文句点，底排保留中文句号。v15 至 v18 和 v1.0.0 用户均可覆盖升级。v16 的预连接与可修订预览见 [v16 验证记录](VOICE-V16.md)，同一 APK 可连接旧版家庭服务。

## v1.1.0 个人联想和英文

[使用说明](START.md)涵盖长按字母、英文优先和联想开关。[本机联想](smart/)只消费确认上屏的中文，使用从公开词库提取的高频词表切分，最多保存 1500 对。候选重排会同步映射点击、空格和删除使用的候选索引。英文匹配使用打包时生成的合键索引。两者均可离线使用。联想同步默认关闭，服务端升级方式见[同步部署](../../deploy/mobile/README.md)。

在 x86_64 测试模拟器上装好下方两个隔离 APK 后，可以在仓库根目录运行 `python tests/trime_sync_fixture.py --serial SERIAL`。需要 adb 和 OpenSSL，可用 `--adb`、`--openssl` 指定路径。脚本在回环地址运行临时 HTTPS 服务并使用一次性证书，通过 adb reverse 测试双向同步和重复回执。只操作包名以 `.typingtest` 结尾的测试应用，清空该测试应用的模拟配对配置。

## Android 版本

产品版本和 Android 升级编号统一维护在 [version.properties](version.properties)。对外使用主版本、次版本、修订号，分别对应不兼容变更、兼容的新功能、兼容的修复。每次交付递增 versionCode，延续旧版 20270104 之后的序列。上游 BiBi 版本独立记录，Git 标签使用 android-v1.0.0 这样的格式，避免与桌面版混淆。

## 实现

- `voice/` 和 `voice-test/` 由补丁中的 Gradle 源集直接引用。入口、共享录音、权限、按键取消和生命周期接线见 `zrm17.patch`。独立模式在服务绑定和上下文协商之前分流，并禁用原剪贴板桥。
- `VoiceSession` 在串行队列上管理一次录音，保留最多 1,440,000 字节 PCM。只在 session.updated 之后发送缓存。连接、提交和松手后总期限分别为 3、3、5 秒。故障先撤销远程资格，再从第 0 帧开始本地解码。引擎只返回文本，由原输入框的 VoiceInputDraft 负责预编辑和最终提交。
- v17 对轻声录音也会请求定稿。若本地补识别刚开始，仅识别出几个字，会暂时保留较长的家庭预览。任一引擎的有效定稿优先。所有可用引擎都失败时，仅在松手或到达时长上限后保留本次最后的有效预览。测速页会标记预览恢复，这种结果不算家庭自检通过。取消、切换输入框、未采到音频或全程数字静音时不提交文字。
- `LocalSpeech` 用 [sherpa-onnx X-ASR](https://k2-fsa.github.io/sherpa/onnx/x-asr/index.html) 的流式识别器。单独的串行解码线程持有识别器，每句重新建流。模型 SHA-256、条目白名单、样例自检和原子切换都在导入时完成。`QwenRealtime` 只连接你配置的 HTTPS 语音服务，使用 WSS 并禁止重定向。密钥只允许在设备上输入。
- [依赖和授权](VOICE-NOTICES.md)。独立语音不依赖其他应用，不写用户录音或识别文本日志。测速页的文字来自内置合成样例。

## v1.0.0 分次上屏和万象模型

使用 `python scripts/fetch_upstream.py --with-grammar` 准备公开语法模型，运行 `python scripts/build_trime.py --with-grammar --offline`。安装包位于 `dist/trime-v1.1.0-grammar/`。构建脚本会核验模型、专用配置和校验清单，使用单独的 Gradle 资源目录。省略 `--with-grammar` 可生成不含模型的普通版。隔离测试需要先用 `--with-grammar --assets-only` 准备资源，再给下方 Gradle 命令加 `-PwithWanxiang=true`。

模型为 [amzxyz / RIME-LMDG](https://github.com/amzxyz/RIME-LMDG) 的原版 wanxiang-lts-zh-hans.gram。保留 v17 调整的搭配权重，开启 Rime 上下文候选。输入下一段前只取 Rime 提交历史末尾的连续汉字，最多 5 字。输入框与隐私边界由输入法服务通知 Lua。此功能只影响自然码 17 键的中文候选，不需要网络。详见[操作说明](START.md)。

## v17 灰色选音栏

自然码 17 键在连续输入时按音节分组。拖动灰色拼音区域可浏览前后读音，点击对应组即可直接选择，点已选组的其他读音可改选。长按进入选字，右侧保留下音、清空和宽屏切换。白色汉字候选行独立滚动。

构建时从 Lua 生成读音表，在独立 APK 中启用横向滚动。已选汉字、分隔符和已锁音节都由 Rime 处理。测试用同一个音节连续出现的长串验证跨组选择，并检查切换输入后旧点击失效。普通配置包仍可在未修改的同文中部署。

## 键盘复测

[v14 快打回归记录和复现步骤](TYPING-V14.md)包括独立测试包、按键顺序、键缝纠偏、组词撤销和候选耗时。

- 按 `YU WE H V`，选 `she` 后可以再点 `hui`。退格一次回到上一处选音，不删除末尾编码。
- 按 `M Z YU IO FG H`，第一音是 `mei`，点「选字」选「美」后进入下一个音节。选音行有多个读音时可长按最左边的读音进入选字，或直接点候选中的单字。
- 输入「社会主义」时保留首选，首屏优先放「社会」和「射、设、舍」等同音候选。滑动白色候选行查看更多。实际顺序受学习记录影响。
- 横滑 `WE` 可直接输入 `w` 或 `e`，仍在中文模式。未确认的编码会保留。单字母键左右滑都输出该字母。
- 相邻两指交叠时，下一键落下会先结算上一键。两种松手顺序均应保留落键顺序。同一个键收到两个触点也应输出两次。连按 `YU WE H V V YU YU IO` 应得到 `yw hv vy yi`。

## 从源码构建

基于 [Trime BiBi 3.3.13](https://github.com/BryceWG/trime-bibi-keyboard/tree/378cd8d85fd855f2585701840f4ac3e84dff80a4)，补丁在 `zrm17.patch`，沿用上游 GPL-3.0-or-later。源标签中的 JNI 声明与该版本的发布库不同，补丁按同文 v3.3.13 的统一响应接口适配。Gradle 编译修改后的 Kotlin 客户端，复用经过 SHA-256 校验的上游 ARM64 原生库及基础资源。

用 Android SDK 36、Build Tools 35.0.0、JDK 17 或更高版本和 Python 3.12+。先准备已获准使用的固定上游缓存目录 `.cache/trime-bibi`。脚本不会克隆或重置源码。下面的命令下载缺失的公开依赖，校验基础 APK、AAR 和 JAR 的 SHA-256。手动准备时，将[对应的上游 APK](https://github.com/BryceWG/trime-bibi-keyboard/releases/tag/3.3.13) 放入 `.cache/apk/trime-bibi-3.3.13-arm64-v8a.apk`。在项目根目录运行以下命令，已有缓存会自动复用。

```powershell
python scripts/build_trime.py --fetch
python -m unittest discover -s tests -v
```

构建脚本在 `.cache/trime-bibi` 核实固定版本，检查并应用源码补丁，在单独的目录组装公共词库，并生成 `dist/trime-zrm17-v1.1.0-arm64.apk`。更新键盘时需使用与上次相同的签名，保留本机的签名密钥。

## 语音输入和测速回归测试

[测试记录与限制](VOICE-V15.md)区分手机、模拟器和电脑联调。独立测试应用 ID 以 `.typingtest` 结尾，没有输入法服务声明。只把这个包和 instrumentation 装到指定模拟器，保留用户的常用键盘。切回交付构建时必须使用 `scripts/build_trime.py`，脚本显式关闭隔离模式、校验包名、版本和原生库。

先在仓库根目录运行 `python scripts/build_trime.py --assets-only --fetch`。随后进入 `.cache/trime-bibi`，在 PowerShell 使用已有授权模拟器的序列号。确认目标仅用于测试。

```powershell
$testId = 'com.osfans.trime.bibi.zrm17.typingtest'
.\gradlew.bat :app:assembleDebug :app:assembleDebugAndroidTest -PisolatedTypingTest=true
foreach ($variant in 'debug','androidTest/debug') {
    $folder = "app/build/outputs/apk/$variant"
    $metadata = Get-Content "$folder/output-metadata.json" -Raw | ConvertFrom-Json
    $expected = if ($variant -eq 'debug') { $testId } else { "$testId.test" }
    if ($metadata.applicationId -cne $expected) { throw "Unexpected package" }
    adb -s $serial install -r (Join-Path $folder $metadata.elements[0].outputFile)
    if ($LASTEXITCODE) { throw "Failed to install $expected" }
}
adb -s $serial shell am instrument -w -e typing true -e engine true "$testId.test/com.osfans.trime.VoicePreviewSmoke"
```

测试使用 Android 文本框验证分段显示、修订、单次定稿、取消、切换输入框和选区保护。故障用假时钟和假引擎注入。兼容路径由本地 Binder 模拟，不需要真实麦克风或第三方服务。

要测真实 X-ASR，把已核验的公开 ZIP 复制到隔离测试包自己的 `cache/voice-test.zip`。首次自检成功后会删除这份缓存 ZIP。不要将个人密钥、录音或正式应用目录提供给测试包。

```powershell
$source = 'sherpa-onnx-streaming-x-asr-480ms-zh-en.zip'
$staging = '/data/local/tmp/zrm17-v15-model-test.zip'
adb -s $serial push -Z $source $staging
adb -s $serial shell run-as $testId cp $staging cache/voice-test.zip
adb -s $serial shell rm /data/local/tmp/zrm17-v15-model-test.zip
adb -s $serial shell am instrument -w -e model true "$testId.test/com.osfans.trime.VoicePreviewSmoke"
```

本地测试对比正常识别和前一秒后模拟断线的整句结果，验证成功导入后拒绝损坏的模型、未配置密钥时离线识别、不同分块尾部和 Keystore 加解密。自托管服务协议见[家庭 Qwen 文档](../../services/qwen3-asr/README.md)。切勿使用带身份信息的个人音频做测试。
