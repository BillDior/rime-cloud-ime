# 语音输入客户端配置指南（Windows / macOS / Android）

## 1. 桌面端（Windows / macOS）

1. 复制 [config.example.json](config.example.json) 为 `config.json`（已忽略入 Git），填入真实端点与 `api_key`：
   - 第 1 优先级：局域网 / Tailscale 直连 自托管服务器（如 `http://100.64.0.10:8781`）
   - 第 2 优先级：5G IPv6 直连域名（如 `https://rime.example.com`）
   - 第 3 优先级：公网 VPS 回退域名（如 `https://rime-fallback.example.com`，经 Tailscale 回源 自托管服务器）
2. 测试音频转写：
   ```bash
   python voice_input.py --file test.wav --copy
   ```
3. 麦克风录音（可选安装 `sounddevice`）：
   ```bash
   pip install sounddevice numpy
   python voice_input.py --duration 4 --copy
   ```
   可绑定到 AutoHotkey（Windows）或 Raycast / Hammerspoon / 快捷指令（macOS），说完自动复制并粘贴到当前光标处。

## 2. 安卓端（搭配 Trime 17 键一键切换）

### 路线 A：走自托管服务器部署 SenseVoice（推荐，手机零体积）
1. 安装支持自定义 OpenAI Endpoint 的开源语音输入法（如 **Whisper To Input**）。
2. 在语音输入法设置中填入：
   - Endpoint：`https://rime-fallback.example.com/v1/audio/transcriptions`（或双通道域名，推荐回退域名在纯 IPv4 Wi-Fi 与 5G 下均稳定可达）
   - API Key：与 `deploy/.env` 中的 `ASR_API_KEY` 一致
   - Model：`sensevoice-small`
   - Language：`zh`（或 `auto`）
3. 在 Trime 中：
   - 点顶栏 `🎤` 图标，或长按空格键，会弹出输入法切换器（或直接切回上一输入法）
   - 说完文字自动上屏后，点语音输入法切回键即可返回 Trime。

### 路线 B：完全离线兜底（地铁/电梯无网场景）
安装基于 `sherpa-onnx` 的本地 SenseVoice 输入法，无需联网即可完成端侧语音识别（约占用 200MB 存储）。
