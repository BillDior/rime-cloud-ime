# 来源与许可

- [小狼毫托盘集成版](clients/weasel-cloud/README.md) 修改自 [rime/weasel 0.18.0](https://github.com/rime/weasel/tree/4a21139c6cbd7157da36e404369e9ab596b931e6)，沿用 GPLv3。修改集中在托盘菜单、进程内云词库设置及同步、安装和还原。发布附件提供相应源码、构建方法和第三方许可。

- Android 客户端以 [Trime BiBi 3.3.13](https://github.com/BryceWG/trime-bibi-keyboard/tree/378cd8d85fd855f2585701840f4ac3e84dff80a4) 为基础，继承自 [同文输入法](https://github.com/osfans/trime)。对应的改动位于 [zrm17.patch](clients/trime-bibi/zrm17.patch)，保留上游署名和 GPL-3.0-or-later 标识。[GPL 第三版文本](licenses/Trime-GPL-3.0.txt)。
- [构建脚本](scripts/build_trime.py) 会校验所使用的上游 APK，提取其 ARM64 JNI 和配套资源，使用 [雾凇拼音](https://github.com/iDvel/rime-ice) 的公开词库。雾凇的许可文件随 Android 资源一起复制。仓库不存放上游 APK、编译后的用户数据库或模型。
- Android 测速的三段 PCM 是系统合成的示例语音，内容见补丁中的 `SpeechBenchmarkActivity`。不含用户录音。
- 可选扩展词表、语法模型和语音模型由用户另行下载。请在重新分发前核对所使用版本的上游条款、数据许可和署名，保留对应源码、构建步骤及许可文本。
- 本说明不为整个仓库另行指定统一许可证。
