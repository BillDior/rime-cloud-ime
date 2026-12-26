# 同文 17 键 v14 快打回归记录

基线为仓库中的 v13，沿用了交接单所述的 v12 触摸处理。客户端源码、Android 测试和隔离测试清单均包含在 [zrm17.patch](zrm17.patch)。构建脚本固定上游版本 `378cd8d85fd855f2585701840f4ac3e84dff80a4`。

## 实测范围

MuMu 模拟器运行 Android 12（API 32），720 × 1280，320 dpi。所有触摸均为代码构造的 Android MotionEvent，使用两种抬手顺序和非连续触点编号。测试进程只使用固定短语。没有切换系统输入法，没有连接麦克风，也没有在 vivo 上安装或测量。

先在 v13 的 GestureFrame 上跑回归，再改触摸代码。原有 578 组字母组合全部通过。其余 50 条失败包括 34 组功能键倒序、6 条纠偏、5 条滑动、3 条连续点击或取消和 2 条长按。以下为增加边界测试后的结果。

| v14 测试 | 结果 |
| --- | --- |
| 字母两两组合及同键双指 | 578 / 578 |
| 字母与空格或退格互换先后 | 136 / 136，原有 34 组倒序均已修复 |
| 快速滑动、回撤、第二指抢先确认、取消 | 10 / 10 |
| 三种布局双向 H、JK 纠偏 | 6 / 6 |
| 防误改对照 | 26 / 26 |
| 连打、取消、光标与长按 | 8 / 8 和 2 / 2 |

独立测试页另用包内主题、同文 KeyboardView 和 KeyView 跑了全套 714 组短按，全部通过。WE 右滑得到 `e`，上滑得到 `1`。真实 Rime 引擎、Lua 和 EditText/InputConnection 验证了先选词后输入 W、先删末码后输入 W、撤销已锁音节及撤销已选分段。语音长按测试只核对触摸回调，另有本地 Binder 模拟和语音预编辑回归。

### 触摸规则

- 新触点落下就确认前一普通键。空格或退格先按时，后续字母立即高亮，短按结束后依次发出。连删结束时仅停止重复，随后发出暂存字母。语音长按、空格滑动或系统取消会丢弃暂存动作。输入框结束时取消未结束的触摸。
- 纠偏仅限尚未确认的后续触点。起点在字母键边缘 12% 内，进入相邻字母键至少 14%，两次采样间隔至少 16 毫秒，最多纠偏一次。明确滑动仍按原始起点判定。数字和功能键不参与纠偏。
- MOVE 和 UP 共用判定。默认速度触发关闭，达到距离阈值 T 时进入滑动，同方向回撤到 0.8T 以下恢复点击。设置显示 px 和 px/s，保留原值。样本不足以证明需要分开设置水平和垂直距离。

| 布局 | MuMu 实际 H 键宽高，px | 合成触摸测试键宽高，px | 纠偏成功 | 对照误改 |
| --- | --- | --- | --- | --- |
| 外屏六列 | 119 × 110 | 180 × 144 | 2 / 2 | 0 / 8 |
| 内屏六列 | 119 × 111 | 360 × 144 | 2 / 2 | 0 / 8 |
| 内屏九列 | 79 × 111 | 240 × 132 | 2 / 2 | 0 / 10 |

合成键宽来自 1080 和 2160 像素测试容器。对照包括主指、中心漂移、边界抖动、短暂越界、主动右滑、纠偏后转滑动和功能键。九列另测中间数字区两个方向。表中计数只说明固定轨迹的结果，不能估算用户误触率。三种实际主题也各测了一次 A、H → JK，核对高亮、发键和选音行往返。

## 选音和候选测量

用 `ywhv`、`ywhvvyyi`、`mzyifh`、`bihj`、`vsfi` 各跑 6 轮，交替执行四种模式。每次只计最后一键。以触摸分发到首次绘制遍历计高亮，以按键确认到候选测试行首次绘制遍历计候选。候选测试行用 TextView 显示 Rime 返回的前五项。未计实体触屏、系统输入法窗口合成、真实候选列表排版和屏幕扫描耗时。

- 落指到高亮共 120 次，中位数 15.84 ms，P95 为 16.17 ms。
- 优化前首次创建整张键盘的 4 个样本中位数为 28.11 ms，P95 为 35.38 ms。复用缓存时查表耗时低于 0.01 ms，未计拆装视图。
- v14 每次布局计算只读取一次可用窗口宽度。主键区和尺寸一致时，仅更新顶部按键的标签和动作。不同布局回退到整张切换。57 次行更新中位数 0.40 ms，P95 为 0.56 ms。同期重建整张键盘的对照为 1.79 和 2.20 ms。首次遇到的 3 行为 0.47 和 0.50 ms，54 次重复切换为 0.39 和 0.56 ms。每次均与重新构建的键盘比对选音标签和键码。

| 选音模式 | 候选重排 | 确认到候选绘制中位数 / P95，ms | 引擎返回中位数 / P95，ms | 前五项有单字 |
| --- | --- | --- | --- | --- |
| 实时 | 开 | 13.31 / 13.88 | 5.22 / 6.20 | 30 / 30 |
| 实时 | 关 | 13.29 / 13.82 | 4.96 / 5.63 | 12 / 30 |
| 连打 | 开 | 13.28 / 13.83 | 5.25 / 6.48 | 30 / 30 |
| 连打 | 关 | 13.08 / 13.65 | 5.21 / 6.79 | 12 / 30 |

120 次输入的首选与各自短语首次结果一致。保留实时选音和现有 Lua 重排。关闭重排的开关只注入隔离测试目录。中文逗号在受控阻塞队列中曾先于选词结果上屏，现与字母共用串行队列。测试单独核对了等待选词、直接结束组词和输入连接失效。仍需在实际输入法服务和不同应用中复测。

## 复现

先按 [构建说明](README.md) 准备 SDK、上游资源和补丁。以下命令只用于指定的测试模拟器。独立包名带 `.typingtest`，不注册系统输入法。先确认该包名未用于其他用途。在仓库根目录运行，`$serial` 应为测试模拟器的 ADB 序列号。

```powershell
python scripts/build_trime.py --assets-only
python -m unittest discover -s tests -v
Push-Location .cache/trime-bibi
try {
    .\gradlew.bat :app:assembleDebug :app:assembleDebugAndroidTest -PisolatedTypingTest=true
    if ($LASTEXITCODE -ne 0) { throw "Gradle build failed" }
    foreach ($part in 'debug','androidTest/debug') {
        $dir = "app/build/outputs/apk/$part"
        $meta = Get-Content -Raw "$dir/output-metadata.json" | ConvertFrom-Json
        $id = 'com.osfans.trime.bibi.zrm17.typingtest'
        if ($part -ne 'debug') { $id += '.test' }
        if ($meta.applicationId -cne $id) { throw "Unexpected package" }
        adb -s $serial install -r (Join-Path $dir $meta.elements[0].outputFile)
        if ($LASTEXITCODE -ne 0) { throw "Install failed" }
    }
    adb -s $serial shell am instrument -w -e typing true -e engine true com.osfans.trime.bibi.zrm17.typingtest.test/com.osfans.trime.VoicePreviewSmoke
} finally {
    Pop-Location
}
```

预期输出包括 `failures={} []`、`realKeys=714 pairs`、`composition=PASS`、`punctuation=PASS` 和 `INSTRUMENTATION_CODE: -1`。首次运行还会在测试包沙箱中部署公共词库。常规构建脚本显式关闭隔离模式并复核包名和版本。
