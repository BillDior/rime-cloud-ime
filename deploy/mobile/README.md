# 自托管词库同步

适用于 v13 起的 Android 客户端和 [Windows、macOS 桌面云同步](../../clients/desktop-sync/README.md)，可独立于 WebDAV 和语音识别使用。每个实例供一个用户的多台可信设备共享。所有已授权设备都能获得同一实例的学习词，请勿把不相关的用户接入同一个实例。

## 从零开始

准备一台手机可以访问的电脑或服务器，安装 Python 3.12 和 OpenSSL 1.1.1 或更高版本。Windows 也可使用 Git for Windows 自带的 OpenSSL。以下命令在项目根目录运行。将示例域名换成手机能访问的实际 IP 或域名，地址需要和证书匹配。

```sh
python deploy/mobile/hub.py init https://ime.example.com:18780
python deploy/mobile/hub.py run
```

首次命令会创建 `.local/hub/`，生成自签证书、私钥和手机配置，不覆盖已有设置。服务使用配置中的端口，默认监听所有 IPv4 网卡。只允许所需网络访问该端口。先在家庭网络试用时可直接填电脑的局域网 IP，无需开公网端口或配置转发。重启只运行第二条命令。

如果已有受系统信任的证书，初始化时改用以下命令。服务从指定路径读取证书链和私钥，更新证书后重启服务。

```sh
python deploy/mobile/hub.py init https://ime.example.com:18780 --cert /path/to/fullchain.pem --key /path/to/privkey.pem
```

自定义数据目录时，在每条命令的 `init` 或 `run` 前添加同一参数，如 `--dir /srv/my-ime`。在同一机器上运行多个实例时应分配不同的目录和端口。

## 配对

桌面端在「云词库设置」导入同一份 `rime-cloud.json`，按下方第 3 步核对电脑的指纹并授权，再点「立即同步」。一台设备一个凭据，切换工具时请先阅读[迁移说明](../../clients/desktop-sync/README.md)。

1. 用可信渠道把 **仅有的手机配置文件** `.local/hub/rime-cloud.json` 传给自己的手机。配置中只含服务器地址和可选的公开证书。不要发送整个目录，也不要发送 `server.key`。有系统信任的证书时也可直接填写地址。
2. 在手机的「配置 → 词库服务器」中点「导入配置」，选择该 JSON，检查来源、地址并保存，开启「云词库同步」。
3. 在运行服务的终端输入 `list`。逐组比对设备指纹，确认一致后输入 `approve AAAA-BBBB-CCCC-DDDD`，将示例替换为手机显示的指纹。配对请求 30 分钟后失效，可重新请求。
4. 收起键盘，点击手机的「立即同步云词库」。正常时显示时间和有效词条数。离线时任务会等待网络恢复。
5. 可在终端输入 `revoke AAAA-BBBB-CCCC-DDDD` 撤销访问，`quit` 退出。撤销不会清空已经上传的快照。丢失设备或重新安装时应先撤销旧设备。变更自签证书后需重新导入配置并授权。

HTTPS 接口只提供健康检查、发起配对和已授权设备的词库交换。未知设备不能下载词库。服务端能读取学习词，适合个人自托管。正式使用前请安排备份并妥善保护服务器。

## Android v1.1.0 可选联想同步

已部署的独立 Linux 服务请先更新备份机的 [pull-backup.sh](pull-backup.sh)，旧脚本会拒绝带联想文件的归档。备份现有数据后更新服务端 [mobile.py](../../services/rime-hub/mobile.py)，重启原服务，沿用原证书、数据目录和授权。快速模式更新源码后用原参数重启。无需新端口或新账号。最后在手机「配置」里开启「同步个人联想」并点「立即同步云词库」，核对回执中「联想 N 条」。旧客户端仍只交换词库。

启用后，`/v1/sync` 可接收设备自己的 `linksV1` 快照。每行是两个 1 到 4 字的中文词、次数、最近使用日（UTC 纪元日）、状态和手动修改时间（毫秒）。状态 1 表示置顶，0 表示普通，-1 表示屏蔽，-2 表示删除后允许重新学习。按设备覆盖，返回其他设备合计，手动操作按最新时间合并。每台设备最多 1500 行。服务端可读取词对，请把 `sync/<设备>/associations-v1.json` 与用户词库同等保护。禁用或撤销不会擦除已上传数据。历史备份也可能包含词对。

## Linux 或 macOS 管理页

快速启动模式的管理套接字位于数据目录下的 `control.sock`。使用绝对路径。可以加 `run --background` 让程序不读取终端输入，由进程管理器接管。用已有的 SSH 账户建立本地转发，例如

```sh
ssh -NT -o ExitOnForwardFailure=yes -L 127.0.0.1:18781:/srv/my-ime/control.sock user@ime.example.com
```

在管理电脑浏览器打开 [本地管理页](http://127.0.0.1:18781/)，用完断开 SSH。Windows 管理电脑也可运行 [open-admin.cmd](open-admin.cmd)，填写已有 SSH 别名和服务端打印的套接字路径。管理页可授权、撤销、查看同步状态、自维护词条和拉黑误学词。普通用户的 Windows 服务端可直接在终端配对。不要把管理端口开放到公网。

## 升级与运维

- 快速模式将正式数据保存在数据目录的 `data/dicts` 与 `data/sync`。定期备份这两个目录。恢复之前保留现状，先在隔离目录检查备份，只替换已确认的数据，再重新授权设备。不要分享 `devices.json`、服务端日志或用户快照。
- 现有独立 Linux 服务可继续使用 [systemd 模板](rime-hub.service)。它使用 `/opt/rime-hub`、`/var/lib/rime-hub`、`/etc/rime-hub`，与快速模式目录分开。使用专门服务账号，管理及备份套接字目录分别授予对应组，证书文件名为 `public.crt` 和 `server.key`。管理页转发路径为 `/var/lib/rime-admin/control.sock`。
- [备份导出](export.py) 和 [Dropbear 拉取脚本](pull-backup.sh) 仅供上述独立 Linux 模式选用。使用独立的只读 SSH 账号，公钥限制到固定导出命令，核对主机密钥。把脚本和专用密钥放入仓库外的私有目录，设置 `RIME_BACKUP_HOST` 后运行。脚本保留最近 14 个日期的归档，执行时间由自己的调度器决定。
- [旧版 Compose](../docker-compose.yml) 提供独立的 WebDAV 与可选语音服务。其 WebDAV 地址不能填入手机的内置同步设置。
