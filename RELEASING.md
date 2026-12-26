# 发布前检查

## 源码与历史

1. 在待发布目录运行 `git status --short`，逐项核对暂存清单。运行 `python scripts/check_release.py` 扫描 Git 索引。该脚本检查常见凭据、证书、非示例 IPv4、个人路径、敏感文件名和未经列出的二进制文件，只打印路径和问题类别。
2. 运行 `python scripts/check_release.py --history HEAD` 检查当前分支的所有祖先。需要公开多个分支或标签时逐一检查。脚本不会检查远端议题、旧附件、其他分支、自动化日志或第三方备份，也不能证明不存在敏感信息。
3. 如果历史中有部署信息，优先从已审核的单一源码快照创建新的空仓库。不要直接公开历史仓库或使用镜像推送。若曾提交真实凭据，先撤销和更换。
4. 对待发布版本再次运行 `python -m unittest discover -s tests -v`，检查上游许可证和分发材料。不要把本机的整个工作目录直接压缩发布。

## 安装包

从干净检出运行 `python scripts/build_trime.py --fetch`。对外分发前确认签名来源、版本号、上游依赖版本和相应源码。不要发布开发签名私钥。检查 APK 中无个人服务器地址、证书、真实安装 ID 或个人词库。只使用有权分发的资源。

手机配置文件需要通过可信渠道单独传给受信设备。不要把它加入公开安装包。桌面用户生成的词库包也可能带有个人数据。

## 桌面云同步单文件版

在干净的 Windows x64 环境中用带 Tcl/Tk 的 Python 3.12 创建虚拟环境。安装 `pyinstaller==6.22.3` 和 `packaging==26.4`，运行 `python scripts/build_desktop_sync.py`。在其他平台加 `--zipapp-only` 可单独生成 Python 应用。核对脚本内版本、发布标签、下载链接和校验值。只上传 `dist/desktop` 中本次生成的 EXE、PYZ、第三方许可及 SHA256SUMS.txt。

测试时可将 `RIME_DICT_MANAGER` 环境变量设为官方 librime 的 `rime_dict_manager` 可执行文件绝对路径，运行完整测试以验证原生词库合并、历史恢复和拉黑。所有测试使用临时用户目录和合成词条。

## 自托管语音

按 [Qwen3-ASR 部署说明](services/qwen3-asr/README.md) 安装依赖，另运行 `python -m unittest discover -s services/qwen3-asr -v`。只发布源代码、通用示例和文档。核对示例里的域名、SSH 路径和套接字，排除真实配置、凭据校验值、录音、测速输出及模型文件。
