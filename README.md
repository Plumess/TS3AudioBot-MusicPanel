# TS3AudioBot MusicPanel

**在 TeamSpeak 3 的机器人资料区里点歌、拖进度、切歌。**

支持网易云音乐和哔哩哔哩。选中同频道的机器人就能用，不用切到浏览器或背聊天命令。只听歌的人不用安装插件。

[安装](#安装) · [配置](#配置) · [使用](#使用) · [排查与卸载](#排查与卸载)

![MusicPanel 0.5.2 在 TeamSpeak 3 中的实拍：封面、歌词与待播](docs/player-wide.png)

[同一场景的窄栏](docs/player-narrow.png) · [B 站合集待播](docs/player-bili.png)

## 它装在哪里

```text
要点歌的电脑：TeamSpeak 3 + MusicPanel 客户端插件
                           │ TeamSpeak 消息
已有的音乐机器人：TS3AudioBot + MusicSeekStock.dll
                           ├─ 云音乐插件 → 网易云音乐
                           └─ BiliAudio  → 哔哩哔哩
```

- **客户端：** TeamSpeak **3.6.2**（插件 API 26），Windows x64 或 Linux x86_64。不是 TeamSpeak 6 插件。
- **机器人：** 已能正常播放的 [TS3AudioBot 0.12.0](https://github.com/Splamy/TS3AudioBot/releases/tag/0.12.0)。按需装 [云音乐插件](https://github.com/577fkj/TS3AudioBot-CloudMusic-plugin) 或 [BiliAudio](https://github.com/Plumess/TS3AudioBot-BiliAudio)，两者可并用；本仓库不打包音源及解析服务。
- **不需要**第二个机器人、TeamSpeak 服务器插件、机器人 Web API、额外监听端口或客户端令牌。

> 面板使用 TS3 3.6.2 的内部资料区布局。更新 TeamSpeak 前建议先停用 MusicPanel；更新后若无法加载或布局异常，保持停用或卸载即可恢复原版资料区。

## 安装

从 [Releases](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases) 下载；还没有发行包时，可用 [Actions](https://github.com/Plumess/TS3AudioBot-MusicPanel/actions) 成功构建中的同版本产物，或按[构建说明](BUILD.md)生成。Actions 的产物外层是 ZIP，先解一层。

交给 Codex 等有服务器终端权限的 Agent 时，可直接复制这句：「请按 https://github.com/Plumess/TS3AudioBot-MusicPanel 的 README，在我的现有 TS3AudioBot 上安装或升级 MusicPanel；先核对机器人版本和插件目录、备份现有文件，保留原权限和音源配置，安装后验证模块已加载，并给我对应系统的客户端安装包。」

| 文件 | 装在哪 |
| --- | --- |
| `MusicSeekStock.dll` | 已有 TS3AudioBot，管理员装一次 |
| `MusicPanel-0.5.2-windows-x64.ts3_plugin` | 每台要控制播放的 Windows 电脑 |
| `MusicPanel-0.5.2-linux-amd64.ts3_plugin` | 每台要控制播放的 Linux 电脑 |

### 1. 管理员：安装机器人模块

1. 先用对应的 `!yun play` 或 `!bili play` 确认该音源独立可播。
2. 将 `MusicSeekStock.dll` 放入 TS3AudioBot 的插件目录（`[plugins].path`，默认 `plugins/`；Compose 部署以实际挂载为准，常见为宿主机 `data/plugins/`）。
3. 管理员私聊机器人，执行 `!plugin load MusicSeekStock.dll`，再按下文配置使用者权限。

要在重连时自动加载，将命令加入该机器人实例的 `bot.toml`。已有 `[events]` 或 `onconnect` 时合并到原条目，保留原有命令。下面示例适用于两个音源都已安装的部署，DLL 名称以实际文件为准：

```toml
[events]
onconnect = "!xecute (!plugin load YunBot.dll) (!plugin load BiliAudio.dll) (!plugin load MusicSeekStock.dll)"
```

### 2. 用户：安装客户端插件

1. 完全退出 TeamSpeak。**Windows** 双击 `.ts3_plugin`，未关联时用 TeamSpeak 目录的 `package_inst.exe` 打开。**Linux** 将包内的插件解到用户配置目录：

   ```bash
   mkdir -p "$HOME/.ts3client/plugins"
   unzip -jo "/path/to/MusicPanel-0.5.2-linux-amd64.ts3_plugin" plugins/music_seek.so -d "$HOME/.ts3client/plugins"
   ```

2. 重开 TeamSpeak，在 **设置 → 选项 → 插件（Options → Addons）** 确认 **MusicPanel** 已启用。
3. 进入机器人所在频道，单击机器人名字。右侧出现播放器即安装成功。

<details>
<summary>手动安装与旧版升级</summary>

安装包是 ZIP。Windows 安装器打不开时，退出客户端后，将包内 `plugins/music_seek.dll` 解到 `%AppData%\TS3Client\plugins`。Windows 或 Linux 使用便携版时，以实际配置目录为准。

已安装旧试用版 **Music Seek** 的用户，请先在插件列表中卸载旧版，再退出客户端并安装 **MusicPanel**。机器人模块如需升级，先执行 `!plugin unload MusicSeekStock.dll`，再替换并重新加载。曾测试过早期原型的部署，移除旧的 `MusicSeekBridge.dll` 加载项；只有以前替换过 TSLib 的部署才需要恢复原版 TSLib。

</details>

## 配置

### 给谁控制播放

查看曲目和进度至少需要 `cmd.song`。修改共享播放状态会影响整个频道，建议只给指定组或用户。把下面规则加入机器人的 `rights.toml`，将 `42` 换成目标**频道组 ID**（不是频道 ID），删除不用的功能或音源权限，然后执行 `!rights reload`。

```toml
[[rule]]
channelgroupid = [42]
"+" = [
  "cmd.song", "cmd.seek", "cmd.pause", "cmd.volume",
  "cmd.yun.play", "cmd.yun.add", "cmd.yun.next", "cmd.yun.list", "cmd.yun.mode",
  "cmd.bili.play", "cmd.bili.list", "cmd.bili.shuffle", "cmd.bili.next",
  "cmd.bili.queue", "cmd.bili.mode"
]
```

只开放待播查看时，在 `cmd.song` 之外按音源添加 `cmd.yun.list` 或 `cmd.bili.queue` 即可。个人收听音量用 TeamSpeak 自己的客户端设置调整。

### 可选：网易云歌词

给**机器人进程**设置环境变量 `MUSICSEEK_NETEASE_API`，填机器人能够访问的 API 基址，例如 Compose 网络内的 `http://netease:3000`。服务需要在 `GET /lyric?id=歌曲ID` 返回 `lrc.lyric` 时间轴歌词。

Compose 用户将变量放入机器人服务的 `environment` 并重建该服务；其他部署设置后重启机器人。留空只隐藏歌词按钮，不影响播放，也不替代云音乐插件自己的 API 配置。

### B 站版本要求

完整的 B 站封面、原链接和待播支持需要 [BiliAudio v0.2.0 或更新版本](https://github.com/Plumess/TS3AudioBot-BiliAudio/releases)。升级时同时更新插件 DLL 和解析脚本。网易云不依赖 BiliAudio。

## 使用

| 操作 | 效果 |
| --- | --- |
| **进度条** | 拖动时预览位置，松手才跳转。曲目没有时长时不可拖动。 |
| **播放、暂停、切歌** | 「下一首」走当前音源的队列。「上一首」重播最近实际播放记录，可跨音源但不恢复原队列。最多保留 30 条，机器人模块重启后清空。 |
| **当前曲目** | 左侧显示可用封面，不可用时显示音符。右上角的外链图标可打开或复制原曲目链接，不会打开机器人内部音频地址。 |
| **点歌** | 粘贴 HTTPS 链接，面板自动识别网易云或 B 站，也可手动切换。窄栏的平台切换和次要按钮只显示图标，悬停可看名称。 |
| **接下来** | 最多预览三条待播，并显示可用的歌单位置或 B 站剩余条数。可切换当前音源的播放模式，不是完整的队列编辑器。 |
| **机器人资料** | 底部展开原版资料，与播放器一起滚动。 |

| 音源 | 支持的链接 | 队列操作 |
| --- | --- | --- |
| 网易云音乐 | 单曲、歌单、专辑链接，可带分享参数，无须手抄 ID | 正在播放网易云时，可用「下一首播放」把单曲排到下一首。支持顺序、顺序循环、随机和随机循环。 |
| 哔哩哔哩 | 公开视频、单视频 `b23.tv` 短链、公开收藏夹、合集和系列；视频可用 `?p=2` 指定分 P | 列表可顺序或随机开始，也可切换剩余条目的顺序。暂不支持单条追加。 |

面板不处理裸 BV 号、B 站账号登录、私密或付费内容，也不提供 QQ 音乐点歌；原来的聊天命令不受影响。

封面仅由选中机器人的客户端向对应站点的图片 CDN 请求。只加载当前曲目、不带登录信息、不落盘；封面请求失败不影响播放。

## 排查与卸载

| 现象 | 先检查 |
| --- | --- |
| 右侧仍是原版资料 | TS3 版本、MusicPanel 是否启用、是否与机器人同频道、机器人模块是否已加载，以及自己的 `cmd.song` 权限。首次连接可能出现机器人私聊标签，可以关闭。 |
| 按钮是灰色 | 对应操作权限、当前音源及链接格式。先用原聊天命令确认音源能播。 |
| 待播或模式不可读 | 先试 `!yun list` 或 `!bili queue`，确认命令存在、当前有列表且有读取权限。 |
| 歌词按钮不见了 | 当前是否为网易云单曲，机器人是否配置了歌词 API；部分歌曲没有时间轴歌词。 |

不用面板时，客户端停用或卸载 **MusicPanel**；机器人端卸载 `MusicSeekStock.dll` 并从 `onconnect` 移除对应命令。音源插件不用卸载。

## 开发与致谢

[构建说明](BUILD.md) · [版本记录](CHANGELOG.md) · [MIT 许可证](LICENSE)

感谢 [TeamSpeak 插件 SDK](https://github.com/teamspeak/ts3client-pluginsdk)、[TS3AudioBot](https://github.com/Splamy/TS3AudioBot)、[云音乐插件](https://github.com/577fkj/TS3AudioBot-CloudMusic-plugin)和 [BiliAudio](https://github.com/Plumess/TS3AudioBot-BiliAudio) 的维护者与贡献者。
