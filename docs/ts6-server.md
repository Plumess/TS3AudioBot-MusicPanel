# MusicPanel · TeamSpeak 6 管理员指南

在运行 **TS3AudioBot 0.12.0** 的 Linux 主机上安装 MusicPanel 机器人模块和 HTTPS 网关。客户端连同一台 TeamSpeak 语音服务器，网关负责播控，音频仍由机器人在频道里播放。

```text
TeamSpeak 6 + MusicPanel → HTTPS → 本机网关 → Unix 套接字 → TS3AudioBot
```

## 用向导部署

1. **准备机器人和权限。** 用 `!yun play` 或 `!bili play` 验证现有音源。备好机器人数据目录和运行方式（原生或 Docker）。Docker 使用宿主机的持久化挂载目录。若要按组授权，还需准备 TeamSpeak **频道组 ID**。
2. **运行[安装向导](../README.md#linux-一键安装)。** 选 `ts6`；同时支持 TS3 客户端则选 `all`。填玩家能访问网关的域名或 IP；进服地址能直达这台主机时就填同一个地址。向导生成证书，并按你的选择加载机器人模块和启动网关。
3. **放通入口。** 根据部署环境，在主机防火墙、云安全组或路由器上放行或转发 **`18443/TCP`** 到网关主机。端口冲突时，用 `--gateway-port` 指定网关监听端口；外部端口和本机端口不同时，把带外部端口的地址交给向导。
4. **[登记机器人](#登记机器人)**，然后从玩家网络打开 TS6 和 MusicPanel 试一次。

## 更新已有部署

已部署 0.6.2，但在有播控权限时仍无法删除待播或移到下一首，可以单独更新机器人模块。已正常使用的播放器、HTTPS 网关、云音乐插件和授权配置可以保留。

1. 从 [0.6.2 发行页](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/tag/v0.6.2)下载最新的 `MusicPanelGateway.dll` 和 `SHA256SUMS`，在下载目录执行 `grep '  MusicPanelGateway.dll$' SHA256SUMS | sha256sum -c -`。
2. 备份 TS3AudioBot 插件目录里的旧 DLL，替换为刚校验的版本。安排一次 **TS3AudioBot** 重启；重启会清空内存中的待播，TeamSpeak 语音服务器可保持运行。使用共享机器人网络的 B 站解析容器时，通过 Compose 一并重启解析器。
3. 用同频道、有播控权限的玩家账号，确认网易云待播可以移除和移动。客户端无需重新安装或配对。

## 网易云完整待播

已有部署请用向导升级 TS6 机器人模块和 HTTPS 网关，并让玩家更新桌面端。现有云音乐插件仍可显示真实总数和三首预览。完整滚动和编辑需要安装 [CloudMusic 的 MusicPanel 兼容版](https://github.com/Plumess/TS3AudioBot-CloudMusic-plugin/releases/tag/musicpanel-queue-v1)；也可从 [兼容分支](https://github.com/Plumess/TS3AudioBot-CloudMusic-plugin/tree/fix/playback-and-queue)自行构建。

备份现有 `YunBot.dll` 和音源配置，校验下载的 DLL 并放入机器人插件目录。重启机器人后，用网易云播放一份超过六首的列表验证滚动加载、移动和移除。查看和编辑分别沿用 MusicPanel 的同频道查看及播控权限。聊天里的 `!yun list` 仍显示三首预览。

## 登记机器人

在 TS3 里以管理员身份连接服务器。右键左侧的服务器名，打开「编辑虚拟服务器 → 更多 → 主机」。把向导输出的整行 `MusicPanel-TS6-v2 …` 填入 **主机消息（Host Message）**，将显示模式设为 **不显示**，然后应用。面板进服后读取这项登记，欢迎语照常显示。

已使用主机公告时，请先为原公告安排合适的展示位置，再把空出来的字段用于登记。

已有**本机管理 ServerQuery** 的管理员也可给安装命令加 `--register-host-message`。向导会核对目标服和机器人，在一次安装会话内写入并读回登记；检测到已有公告时会保留原设置。管理员在本机终端输入凭据，安装结束后凭据不留存。

## 手动部署

1. 从[最新版发行页](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest)下载 `MusicPanelGateway.dll`、`MusicPanel-TS6-Gateway.zip` 和 `SHA256SUMS`，或按[构建说明](../BUILD.md#服务端)生成。校验文件后，把 DLL 放入机器人插件目录，把网关解压到运行用户的私有目录。
2. 在 `bots/<实例名>/` 下创建 `.musicpanel-socket`（`0700`），所有者设为网关的运行账号。机器人和网关使用同一个宿主机 UID；Docker 部署时，这个目录位于机器人数据的绑定挂载中。
3. 使用 `openssl rand -base64 20` 生成登记 ID，使用 `openssl rand -hex 32` 生成握手密钥。把两者按「登记 ID、空格、握手密钥」写入实例下的 `musicpanel-ts6-pair.key`，文件权限设为 `0600`。在机器人实例 `bot.toml` 的 `[events].onconnect` 里合并 `!plugin load MusicPanelGateway.dll`；多条加载命令可用 `!xecute` 合并。
4. 按[面板授权](#面板授权)配置机器人权限。重启机器人，或由机器人管理员私聊执行 `!rights reload` 和 `!plugin load MusicPanelGateway.dll`。

5. 在网关目录生成 TLS 证书和私钥。把证书、私钥和配置存放在该用户的私有目录，私钥和配置使用 `0600`。

```sh
umask 077
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
  -sha256 -days 3650 -subj '/CN=MusicPanel Gateway' \
  -out direct-cert.pem -keyout direct-key.pem
```

示例 `gateway.json`：`origin` 是玩家访问的地址，`bot_uid` 是 TeamSpeak 机器人 UID，`server_uid` 和 `pair_secret` 是第 3 步生成的两个值。

```json
{
  "origin": "https://ts.example.org:18443",
  "bridge": {
    "server_uid": "REGISTRATION_ID",
    "bot_uid": "BOT_UID",
    "socket": "/absolute/bot/data/bots/instance/.musicpanel-socket/panel.sock"
  },
  "pair_secret": "PRIVATE_64_HEX_KEY",
  "tls": {
    "cert": "/absolute/gateway/direct-cert.pem",
    "key": "/absolute/gateway/direct-key.pem"
  }
}
```

6. 在网关目录启动服务。如需开机常驻，可交给 systemd 用户服务托管；需要在用户退出后保持运行时，启用该账号的 linger。

```sh
MUSICPANEL_PYTHON=python3.11 sh gateway/gateway.sh --db grants.sqlite3 serve --config gateway.json --port 18443
```

7. 执行 `openssl x509 -in direct-cert.pem -noout -fingerprint -sha256`。把等号右侧的指纹去掉冒号、转成小写，和登记 ID、机器人 UID、玩家访问地址一起填入[主机消息](#登记机器人)：

```text
MusicPanel-TS6-v2 REGISTRATION_ID BOT_UID https://ts.example.org:18443 SHA256_FINGERPRINT
```

   放通或转发网关端口，再用普通用户权限验收。公开登记行只包含标识、地址和证书指纹，握手密钥只由网关和机器人读取。

## 面板授权

**按频道开放（朋友服推荐）：** 同频道的人都能打开面板、点歌和控制播放，离开频道后权限失效。使用频道密码或加入权限控制谁能进来。向导给新启用的 TS6 默认选择 `channel`。已部署时，将 `rights.toml` 现有的 TS6 面板规则替换为下面这一段，然后执行 `!rights reload`：

```toml
[[rule]]
isapi = false
"+" = ["cmd.ts6panel.join", "cmd.ts6panel.control"]
```

**按频道组定制：** 在 TeamSpeak 的频道组管理里查看本服的**频道组 ID**。已有权限的 ServerQuery 也可运行 `channelgrouplist`、读取 `cgid`。向导中选择指定组，或用下面的手动规则。常用选择是 `Channel Admin` 或只分配给部分玩家的专用点歌组。

将 `42` 换成实际组 ID。要限制播控给指定组，先移除全频道规则中的 `cmd.ts6panel.control`；若其他人也不应查看，则删除整段全频道规则。在现有配置之外再开一组时，把新增规则放在向导的 `BEGIN MusicPanel` / `END MusicPanel` 标记之外。

```toml
[[rule]]
channelgroupid = [42]

  [[rule.rule]]
  isapi = false
  "+" = ["cmd.ts6panel.join", "cmd.ts6panel.control"]
```

- **只读：** 只保留 `cmd.ts6panel.join`，可连接并查看曲目、进度和待播。
- **播控：** 同时保留 `cmd.ts6panel.control`，可点歌、切歌、拖进度和调频道音量。
- **收回：** 删除新增规则，再由机器人管理员私聊执行 `!rights reload`。已有面板会话也会重新检查当前频道和权限。

已启用面板的服务器改权限后，执行 `!rights reload` 即可生效，无需重新登记或重启网关。给 `Guest` 开放时，任何以该频道组和机器人同频道的人都能按授权使用面板，但不会获得 TeamSpeak 管理权限。聊天点歌的命令权限和面板权限分别配置。

## 验收与排查

从实际玩家网络用 [TS6 客户端](ts6-client.md)进入机器人频道。面板能显示当前曲目或「暂无播放」后，试播一条已知可用的链接并拖一次进度。只读账号用来确认曲目能查看、播控仍受限。

| 现象 | 怎么处理 |
| --- | --- |
| 向导找不到该模式的完整发行包 | 使用同一版本构建的服务端文件和校验表，再给安装命令加 `--assets-dir`。 |
| 本机正常，外网连不上 | 核对公网地址、云安全组或 WAN 端口转发；用玩家所在网络重试。若外网可用、家里使用公网地址失败，再检查路由器的 NAT 回流设置。 |
| 向导找不到机器人 | 用 `!plugin list` 核对模块，检查实例是否在线，以及网关账号和机器人对 `.musicpanel-socket` 的访问权限。 |
| 面板找不到支持的频道 | 核对实际同频道、登记中的机器人 UID 和主机消息模式。保存后重新进服测试。 |
| 机器人未确认连接 | 检查使用者在机器人所在频道的实际频道组是否获得 `cmd.ts6panel.join`。授予权限并重载后，在小窗设置中点「重新连接 TeamSpeak」。 |
| 证书指纹不匹配 | 将当前网关证书的 SHA-256 指纹更新到主机消息，再用客户端验证。保留原证书和私钥可维持已有登记。 |
| 只能看曲目 | 核对该用户的频道组 ID 和 `cmd.ts6panel.control`。 |

## 可选配置

- **已有 HTTPS 反代：** 向导加 `--reverse-proxy`，网关默认只监听本机回环 `18063`。将 HTTPS 站点的 `/musicpanel/v1/*` 转发到 `127.0.0.1:18063/v1/*`，使用站点的受信任证书和向导给出的 `v1` 登记行。向导会生成 Nginx 和 Caddy 片段，其他代理可按相同路径转发。
- **网易云歌词：** 在 `gateway.json` 增加 `"lyrics_api": "http://127.0.0.1:3000"`，地址换成网关可达的歌词服务。接口 `GET /lyric?id=歌曲ID` 应返回 `lrc.lyric`。保存后重启网关。
- **设备授权：** 首次配对使用一条机器人私聊；之后 **30 天**内通过 HTTPS 续期。用 `sh gateway/gateway.sh --db grants.sqlite3 devices` 查看授权 ID，再用 `sh gateway/gateway.sh --db grants.sqlite3 revoke <授权ID>` 撤销对应设备。要收回该用户今后的面板访问权，同时移除其 `cmd.ts6panel.join` 授权。

## 卸载

停止网关，移除 MusicPanel 的端口放行或反代与主机消息登记。机器人侧卸载 `MusicPanelGateway.dll`，移除它在 `onconnect` 中的加载命令以及对应权限。语音、音源插件和 TS3 内嵌面板继续按原方式使用。
