# MusicPanel · TeamSpeak 3

MusicPanel 把播放器放在 **TeamSpeak 3.6.2** 的机器人资料区，支持 Windows 和 Linux x64。使用面板需要客户端插件，以及由管理员装在 TS3AudioBot 上的 `MusicSeekStock.dll`。

[客户端安装](#客户端安装) · [管理员部署](#管理员部署) · [使用方式](#使用方式) · [常见问题](#常见问题) · [卸载](#卸载)

## 客户端安装

向管理员确认服务器已支持 TS3 面板。从[最新版发行页](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest)下载对应系统的 `.ts3_plugin`，然后完全退出 TeamSpeak。

- **Windows：** 双击 `MusicPanel-*-windows-x64.ts3_plugin`。如果系统未关联，使用 TeamSpeak 安装目录里的 `package_inst.exe` 打开；也可以将包内的 `plugins/music_seek.dll` 解压到 `%AppData%\TS3Client\plugins`。
- **Linux：** 将包内的 `plugins/music_seek.so` 解压到 TeamSpeak 的用户插件目录。默认路径示例：

```sh
mkdir -p "$HOME/.ts3client/plugins"
unzip -jo MusicPanel-*-linux-amd64.ts3_plugin plugins/music_seek.so -d "$HOME/.ts3client/plugins"
```

重开 TeamSpeak，在「设置 → 选项 → 插件」（Options → Addons）确认 **MusicPanel** 已启用。进入机器人所在频道，单击机器人名字，右侧出现播放器即安装成功。便携版以该客户端实际使用的配置目录为准。

**兼容性：** 插件使用 TS3 3.6.2 的内部资料区布局。更新 TeamSpeak 后若面板异常，停用或卸载 MusicPanel 即可恢复原版资料区。

## 管理员部署

准备一台已进服的 [TS3AudioBot 0.12.0](https://github.com/Splamy/TS3AudioBot/releases/tag/0.12.0)，按需安装[云音乐插件](https://github.com/577fkj/TS3AudioBot-CloudMusic-plugin)或 [BiliAudio](https://github.com/Plumess/TS3AudioBot-BiliAudio)。先用 `!yun play` 或 `!bili play` 确认音源可播。Linux 可以使用[安装向导](../README.md#linux-一键安装)，选择 `ts3`。

### 手动安装

1. 从同一[发行页](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest)获取 `MusicSeekStock.dll` 和对应客户端插件。按版本提供的 `SHA256SUMS` 校验下载文件，也可按[构建说明](../BUILD.md#服务端)编译。
2. 在 `ts3audiobot.toml` 查看 `[plugins].path` 和 `[rights].path`。默认是数据目录下的 `plugins/` 与 `rights.toml`。Docker 部署在宿主机的持久化数据目录操作。备份配置，将 DLL 放进插件目录。
3. 把 `!plugin load MusicSeekStock.dll` 合并到该实例 `bots/<实例名>/bot.toml` 中已有的 `[events].onconnect`。如果实例继承全局 `[bot.events].onconnect`，把原命令与新命令一起写入实例配置。以下为同时使用两种音源的示例：

```toml
[events]
onconnect = "!xecute (!plugin load YunBot.dll) (!plugin load BiliAudio.dll) (!plugin load MusicSeekStock.dll)"
```

### 授权与验收

TS3 面板要求玩家和机器人同频道，并沿用机器人现有命令权限。朋友服可以保持现有设定，用频道密码或加入权限控制谁能进入。需要指定用户时，在 TeamSpeak 的频道组管理里查看本服的**频道组 ID**，选择 `Channel Admin` 或自建点歌组。在 `rights.toml` 加入以下规则，把 `42` 换成实际 ID，并按启用的音源和功能选取权限。外层匹配频道组，内层匹配来自 TeamSpeak 的操作。

```toml
[[rule]]
channelgroupid = [42]

  [[rule.rule]]
  isapi = false
  "+" = [
    "cmd.song", "cmd.seek", "cmd.pause", "cmd.volume",
    "cmd.yun.play", "cmd.yun.add", "cmd.yun.next", "cmd.yun.list", "cmd.yun.mode",
    "cmd.bili.play", "cmd.bili.list", "cmd.bili.shuffle", "cmd.bili.next",
    "cmd.bili.queue", "cmd.bili.mode"
  ]
```

只读组保留 `cmd.song`，需要待播时再加 `cmd.yun.list` 或 `cmd.bili.queue`。规则可以叠加：如果公共规则还给所有人 `cmd.yun.*`、`cmd.bili.*` 或 `cmd.bplay`，应先把这些播控权限移出公共规则、放到允许播控的组，否则只读用户仍可能有对应的聊天或面板操作权限。

已部署时，在现有规则中更换组 ID 可以调整开放对象；想给另一组不同权限，可在向导标记的权限块之外另加一段规则。临时开放后删除新增规则，再由机器人管理员私聊执行 `!rights reload` 即可收回；已加载模块时不用重新加载插件。

重启机器人，或以管理员身份私聊机器人执行 `!rights reload` 和 `!plugin load MusicSeekStock.dll`。用 `!plugin list` 确认模块已加载，然后用普通玩家账号在同一频道查看曲目、试点一首歌并拖一次进度。只读账号应能查看曲目，但不会获得播放控制。

### 可选：网易云歌词

给机器人进程设置 `MUSICSEEK_NETEASE_API`，值为可访问的歌词 API 基址，例如 Compose 网络里的 `http://netease:3000`。接口 `GET /lyric?id=歌曲ID` 应返回含 `lrc.lyric` 的时间轴歌词。Compose 部署可把变量写进机器人服务的 `environment` 并重建服务。

## 使用方式

- **点歌：** 粘贴网易云单曲、歌单、专辑，或 B 站公开的视频、短链、收藏夹、合集和系列。面板自动识别平台，也支持手动切换。用 `?p=2` 指定视频分 P。
- **播控：** 拖动进度条后松手跳转。「下一首」走当前音源的队列，「上一首」重播上一条实际播放记录。频道音量影响所有人，个人听感用 TeamSpeak 的音量设置调整。
- **接下来：** 查看最多三条待播，调整当前音源的播放模式。播放网易云时，用「下一首播放」把一首网易云单曲排到下一首；B 站列表可按顺序或随机播放。
- **曲目信息：** 可用封面显示在曲目左侧，右上角可打开或复制原链接。底部「机器人资料」会展开 TeamSpeak 的原版资料。

## 常见问题

| 现象 | 先检查 |
| --- | --- |
| 右侧仍是原版资料 | 确认客户端是 **3.6.2**、插件已启用、自己和机器人同频道。管理员可查 `!plugin list` 和你的 `cmd.song` 权限。 |
| 能看曲目，按钮灰色 | 检查频道组对该操作的授权，以及该音源能否通过原聊天指令播放。 |
| 待播或模式没有数据 | 先试 `!yun list` 或 `!bili queue`，确认有队列和读取权限。B 站完整的封面、原链接和待播依赖 [BiliAudio v0.2.0 或更新版本](https://github.com/Plumess/TS3AudioBot-BiliAudio/releases)。 |
| 没有歌词 | 检查当前是否在播放网易云单曲、歌词 API 是否可达，以及该曲目本身是否有时间轴歌词。 |

首次连接可能出现机器人的私聊标签，关闭标签即可。

## 卸载

客户端在「选项 → 插件」停用或卸载 MusicPanel。管理员执行 `!plugin unload MusicSeekStock.dll`，移除面板在 `onconnect` 里的加载命令及对应权限，再执行 `!rights reload`；现有音源仍可通过聊天控制。
