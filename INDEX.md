# 云词输入法 · 项目索引

| 路径 | 职责 |
| --- | --- |
| `rime/dicts/my_custom.dict.yaml`、`rime/common/custom_phrase_double.txt` | 仅保存在本机的个人词库与快捷短语，缺失时构建空表 |
| `deploy/mobile/`、`services/rime-hub/mobile.py` | 可选自托管服务、HTTPS 配对、词库同步、私有管理入口和备份示例 |
| `rime/dicts/my_rime_ice.dict.yaml` | 统一封装词典（`import_tables: [rime_ice, my_custom]`），让三方案共享同一 `my_rime_ice.userdb` |
| `rime/common/` | 跨平台共享补丁（`rime_ice.custom.yaml`、`double_pinyin.custom.yaml`、`melt_eng.custom.yaml`、`radical_pinyin.custom.yaml`、`custom_phrase_double.txt`、`octagram.yaml`） |
| `rime/desktop/` | Windows 小狼毫 / macOS 鼠须管专用配置（26 键自然码 + 全拼，严禁启用 17 键） |
| [clients/weasel-cloud/](clients/weasel-cloud/README.md)、`scripts/build_weasel.py` | Windows x64 小狼毫托盘原生云同步、安装还原、构建和测试 |
| [clients/desktop-sync/](clients/desktop-sync/README.md) | Windows 和 macOS 独立同步工具、设备配对、词库合并和空闲定时任务 |
| `rime/android/` | Trime 专用配置：`zrm_17key.schema.yaml`、`melt_eng_17key.schema.yaml`、`zrm17.trime.yaml`（竖屏 6×3 + 展开态 9 列居中数字区） |
| `services/rime-hub/` | Python stdlib `ThreadingHTTPServer` 云端词库管理服务（WebDAV `/dav/*` + REST API + Web UI） |
| `services/voice-asr/` | Python stdlib OpenAI 兼容 SenseVoice-Small ASR 服务（`sherpa-onnx` + `POST /v1/audio/transcriptions`） |
| [services/qwen3-asr/](services/qwen3-asr/README.md) | Windows 本机 Qwen3-ASR 1.7B、说点啥 Realtime 协议适配、可选 SSH 中转、开机启动和合成音频测试 |
| `deploy/` | 手机同步服务快速启动工具和可选的独立 WebDAV、语音服务配置 |
| `clients/desktop-voice/` | 桌面端多节点故障转移语音客户端及安卓/桌面接入文档 |
| `clients/trime-bibi/`、`scripts/build_trime.py` | 独立的 17 键 Android 客户端源码补丁、构建脚本、输入框语音预编辑测试、X-ASR 离线配置与测速指南 |
| `scripts/` | `fetch_upstream.py`、`build_bundle.py`（含安卓 17 键词表折叠）、`push_android.ps1`、`import_baidu_dict.py`（二期）、`install_windows.ps1`、`install_macos.sh` |
| `tests/` | `unittest` 自动化验证：Rime 拼写代数全音节测试、Trime 布局宽度与引用校验、HTTP/WebDAV 服务集成测试、语音故障转移测试、脚本测试 |

## 常用验证命令

```bash
python -m unittest discover -s tests -v
```
