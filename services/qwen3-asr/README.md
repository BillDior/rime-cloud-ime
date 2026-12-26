# 自托管 Qwen3-ASR 1.7B

Android 上用「同文 17 键」长按空格，通过「说点啥」的 OpenAI Realtime 自定义渠道，把语音交给自己的 Windows 电脑识别。也可以只在电脑上运行合成音频回放，先评估显存和识别速度。词库同步、手机本地 X-ASR 和这套服务可以独立使用。

[bridge.py](bridge.py) 接收 16 kHz、单声道、16 位小端 PCM。每次按住说话对应一条 WebSocket 连接，最长 45 秒。服务每隔一段时间对当前短语重做推理，发送可追加的预览，松手后处理尾音并返回一次完整定稿。前缀变化时预览可能暂停，最后以定稿为准。长句优先在停顿切分，连续 6 秒没有合适停顿时会选择音量较低的位置，可能切到词中间。

服务使用 [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13721) 的 Vulkan 后端。分块重识别与 [Qwen 官方 vLLM 增量流式推理](https://github.com/QwenLM/Qwen3-ASR#streaming-inference) 的实现不同。默认单用户，建议先用本地回放评估效果。

## 1. 在 Windows 上运行

用 Windows x64、Python 3.12 和支持 Vulkan 的显卡。从仓库根目录打开 PowerShell。以下命令将运行数据放在用户目录下，避免把模型、密钥校验值或测试输出放进 Git。

```powershell
$src = (Resolve-Path .\services\qwen3-asr).Path
. "$src\runtime-root.ps1"
$root = Get-VoiceRuntimeRoot
python -m venv "$root\venv"
$python = "$root\venv\Scripts\python.exe"
& $python -m pip install -r "$src\requirements.txt"
New-Item -ItemType Directory -Force -Path "$root\bin","$root\models"
```

可在 `$HOME\.rime-cloud-ime\voice.json` 设置 `root` 为其他绝对路径。脚本的 `-Root` 参数优先。自定义目录需限制写入权限，尤其是可执行文件、开机校验值和转发配置。

下载下列文件并用 `Get-FileHash -Algorithm SHA256` 校验。将压缩包解到 `$root\bin`，使 `llama-server.exe` 直接位于其中。两个 GGUF 放入 `$root\models`。模型来源为 [ggml-org/Qwen3-ASR-1.7B-GGUF 固定版本](https://huggingface.co/ggml-org/Qwen3-ASR-1.7B-GGUF/tree/3b2c29585c2180452ccb14d3b6b58127f352400d)。

| 文件 | SHA-256 |
|---|---|
| [llama-b13721-bin-win-vulkan-x64.zip](https://github.com/ggml-org/llama.cpp/releases/download/b13721/llama-b13721-bin-win-vulkan-x64.zip) | `3f70ff3e095674ff18579206c09eaf1a19f662b59fdea535fca6d7a589bdc2f5` |
| Qwen3-ASR-1.7B-Q8_0.gguf | `cd5f5ce9d7c9c03ff47d54d7f2726e63a39e61e3001640c5d08b6e4d3aed1e6d` |
| mmproj-Qwen3-ASR-1.7B-BF16.gguf | `bcce9cc8214aa8b853e379df109f9c809d65857e2f20e26603d600a89f0e0ec2` |

```powershell
& "$src\local.ps1" -Action Start
& "$src\local.ps1" -Action Status
Invoke-RestMethod http://127.0.0.1:8781/health
& $python -X utf8 "$src\bench.py" --live --rounds 3
```

首次启动会用仓库内的合成语音预热。健康检查返回 `status=ok` 后再测试。使用 `local.ps1 -Action Restart -Chunk 0.64` 调整分块，使用 `local.ps1 -Action Stop` 关闭手动启动的本地服务。

| 本机端口 | 用途 |
|---|---|
| 18782 | llama-server 推理后端。默认使用 chat 接口传 WAV，可用 `-Mode audio` 切换 |
| 8781 | 无鉴权的本机回放和健康检查 |
| 18783 | 可选的带 Bearer 鉴权的手机语音入口，仅由 SSH 隧道连接 |

三者都只监听 IPv4 回环地址。请勿把这些端口直接映射到公网。启用手机入口后，模型在开机时保持加载，休眠、断网或关机期间无法远程使用。

## 2. 可选的手机中转

手机通过 HTTPS/WSS 连接一台具有可信证书的 Linux 中转机。Caddy 终止 TLS，将指定的 WebSocket 请求交给 Unix 套接字。Windows 主动建立 SSH 反向转发，抵达 [relay.py](relay.py) 后先校验密钥，再接收音频。中转机能看到语音、请求头和识别内容，请只使用可信主机，并确认访问日志不会记录这些数据。

### Linux 端

1. 为语音创建独立的非管理员账号 `rime-voice` 和专用 SSH 密钥。把 [clear_stale.py](clear_stale.py) 安装在管理员控制的目录，设置为该公钥的固定命令。使用 SSH 的密钥和账号限制，禁止交互式登录、代理转发、PTY 和无关端口转发，只允许需要的远程 Unix 套接字转发。不要授予网站或管理员凭据。
2. 创建仅供该账号写入的 `/run/rime-voice`。如果使用临时文件系统，需配置系统启动时重建该目录。让 Caddy 能访问套接字，容器部署时只挂载相应目录。清理命令只会移除属于该账号且连接明确被拒绝的旧套接字。已在监听时会拒绝第二条隧道。
3. 参考 [relay.caddy](relay.caddy) 为自己的域名配置站点。替换示例域名，校验 Caddy 配置后再加载。若修改套接字路径，同步更新清理脚本、Caddy 的容器内路径和 Windows 配置里的宿主机路径。仅开放 `/rime-voice/v1/realtime?intent=transcription`，其余语音路径返回 404。

### Windows 端

在前面的 PowerShell 窗口继续操作。第一次使用时把 [relay.example.json](relay.example.json) 复制到仓库外的 `$root\relay\config.json`，填入 HTTPS 域名 `name`、SSH 主机 `host`、专用私钥文件路径 `identity`、已核验的 SSH 主机公钥文件路径 `known_hosts` 和远端套接字 `socket`。配置中不放私钥内容、密码或手机 API Key。

```powershell
New-Item -ItemType Directory -Force -Path "$root\relay"
if (!(Test-Path "$root\relay\config.json")) {
    Copy-Item "$src\relay.example.json" "$root\relay\config.json"
}
# 先编辑上述配置，然后登记密钥并启动服务
& "$src\enroll-mobile.cmd"
& "$src\hk.ps1" -Action Status
& "$src\hk.ps1" -Action Verify
```

用密码管理器生成 32～64 位随机英文字母和数字，在隐藏提示中登记。默认使用 Windows 凭据管理器，服务名为 `rime-cloud-ime`，条目名为 `qwen-asr`。已有凭据不会被覆盖。可在本机运行 `& $python -I "$src\mobile-key.py" --choose` 显示临时二维码或复制到剪贴板。请在可信环境下操作，不要截图分享。

如果已有本地凭据工具，可在前述用户级 `voice.json` 中配置可执行文件的绝对路径 `credential_helper`。该工具要支持 `has`、`set` 和 `with <标签> -- <程序> [参数]`，只通过子进程的 `T3_SECRET` 环境变量传值。指定的工具缺失时不会切换到其他凭据来源。

- `Status` 的 `key` 应为 `ready`。`ssh_pid` 只表示有进程。用 `Verify` 检验实际连通性、错误密钥拒绝和撤销。它临时启用一次随机测试凭据，回放合成语音并在结束时撤销。结果写到运行目录中的 `relay/probe.json`，不会验证你在手机输入的正式密钥。
- 轮换或删除密钥后，在交互会话运行 `hk.ps1 -Action Refresh`，同步更新或删除启动校验值。若使用第三方凭据工具，在对应工具里管理条目。
- `hk.ps1 -Action Stop` 停止中转。手动启动模式可加 `-StopModel` 同时释放显存。中转过程断开会自动重连。不要在听写过程中并发测速。

### 手机端

在「说点啥」4.7.2 的设置 → 智能 → 语音识别设置 → OpenAI 中新增渠道。「同文 17 键」继续作为默认输入法。

| 设置 | 填写内容 |
|---|---|
| Endpoint | `https://voice.example.com/rime-voice/v1/audio/transcriptions`，先替换成自己的域名 |
| API Key | 登记的密钥原值，客户端会加 Bearer |
| 识别模型 | `Qwen3-ASR-1.7B` |
| 流式识别 | 开启 |
| 使用 Completions 接口、自定义 Prompt、AI 后处理 | 关闭 |

该版本从 HTTPS 地址构造同主机的 WSS 地址。不要直接填写 WSS 地址。无效 URL 存在回退到客户端默认服务的风险。先用非私密短句检查目标主机、预览和松手定稿。保留手机本地 X-ASR 以便网络不佳时手动切回。

## 3. 可选的登录前启动

先完成交互模式验证，再配置开机任务。任务使用当前用户的 S4U 非交互令牌和普通权限，不保存 Windows 登录密码。由于这个会话无法解锁用户凭据库，需要另备独立 Python 运行时和高熵密钥的校验值。

1. 将与虚拟环境相同版本、架构的 [Python 嵌入式发行包](https://www.python.org/downloads/release/python-31210/) 解压到 `$root\boot\runtime`。保留 `python312._pth` 原有条目，另加 `..\..\venv\Lib\site-packages` 和 `$src` 实际绝对路径，各占一行。
2. 正常用户会话运行 `& "$src\hk.ps1" -Action Refresh`，确认 `$root\boot\mobile.sha256` 已生成。此文件仅含校验值，也应保密。移动目录后需同步检查 Python 路径和任务配置。
3. 用同一账号以管理员身份打开 PowerShell，在仓库根目录运行以下命令。脚本只注册启动任务，不会覆盖同名任务。

```powershell
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
.\services\qwen3-asr\register-boot.ps1 -UserSid $sid
```

开机后延迟 10 秒启动。可在任务计划程序中手动运行或禁用 `RimeQwenVoice-Boot`。普通登录会话可能无权停止后台会话的模型进程。需要下线时先停中转，禁用启动任务，再由有权限的管理员停止对应进程。

## 4. 回归测试与测速

```powershell
& $python -X utf8 -m unittest discover -s $src -p 'test_*.py'
& $python -X utf8 "$src\bench.py" --chunks 2 0.8 0.64 0.48 --rounds 3
```

单元测试使用模拟凭据与音频，无需 GPU 或真实服务器。分块对照需要本机模型运行。每轮以 20 ms 音频帧回放同文的合成样本 0、0、1、2。首字从收到会话就绪到第一条预览，定稿从最后一帧发送后到完成，连接耗时另计。英文关键词匹配忽略大小写、空格和标点，不代表完整拼写都正确。

可选的 [tech-samples.ps1](tech-samples.ps1) 使用 Windows 的 Microsoft Huihui Desktop 在空目录合成四个技术词样本。用 `bench.py --live --tech <样本目录>` 回放。仅用合成数据做对比，输出不应入库。
