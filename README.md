# TS3AudioBot MusicPanel

给 TeamSpeak 里的音乐机器人加一个播放器：粘贴网易云或哔哩哔哩链接点歌，拖进度、切歌、看封面、歌词和待播。只听歌的玩家用原来的 TeamSpeak 客户端进频道即可。

[下载最新版](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest) · [客户端安装](#客户端安装) · [管理员部署](#管理员部署) · [支持的音源](#支持的音源) · [构建与目录](#构建与目录)

## 客户端安装

在[最新版发行页](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest)按**你电脑上的 TeamSpeak 版本**选择安装包。TS3 和 TS6 玩家可以在同一台 TS3 Server 上体验各自的面板，控制同一个已经配置好的音乐机器人。

| 你的客户端 | 安装包 | 安装后怎么打开 |
| --- | --- | --- |
| **TeamSpeak 3.6.2** · Windows x64 | `MusicPanel-*-windows-x64.ts3_plugin` | 安装后进机器人频道，点机器人名字 |
| **TeamSpeak 3.6.2** · Linux x64 | `MusicPanel-*-linux-amd64.ts3_plugin` | 按指南安装后进机器人频道，点机器人名字 |
| **TeamSpeak 6** · Windows x64 | `MusicPanel-TS6-*-Windows-x64.exe` | 从开始菜单打开 MusicPanel |
| **TeamSpeak 6** · Linux x64（X11） | `MusicPanel-TS6-*-Linux-x64.zip` | 解压后运行 `sh run-linux.sh` |

[文件校验表](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest/download/SHA256SUMS)和 Windows 运行库源码清单也在发行页。需要自行编译时，参见[构建说明](BUILD.md)。

### TS3：内嵌播放器

向管理员确认机器人已支持 TS3 面板，按 [TS3 客户端指南](docs/ts3.md#客户端安装)安装并启用插件。面板适配 **TS3 3.6.2** 的资料区布局；如果更新 TeamSpeak 后面板显示异常，停用或卸载插件即可恢复原版布局。

![TeamSpeak 3 的机器人资料区，显示播放进度、点歌和待播](docs/player.png)

### TS6：独立播放器

向管理员确认服务器已[启用 TS6 面板](docs/ts6-server.md)。

1. 在 TS6 启用「远程应用程序」，进入机器人所在频道，再打开 MusicPanel。
2. **首次授权：点 TS6 主窗口左上角带红点的铃铛，打开 MusicPanel 的授权请求，点「允许」。** 面板随后自动连接同频道的机器人。

安装依赖、选服和连接排查见 [TS6 客户端指南](docs/ts6-client.md)。

![Windows 上的 TeamSpeak 6 与独立 MusicPanel，正在播放并显示点歌和待播](docs/ts6-player.png)

## 管理员部署

先准备一台已连入 TeamSpeak 的 [TS3AudioBot 0.12.0](https://github.com/Splamy/TS3AudioBot/releases/tag/0.12.0)，并用 `!yun play` 或 `!bili play` 播放一条已知可播的链接。两套面板可以接在同一个机器人上。

| 服务端支持 | 向导模式 | 要部署的组件 |
| --- | --- | --- |
| TS3 和 TS6 | `all` | TS3 机器人模块 + TS6 机器人模块和网关 |
| 只支持 TS3 | `ts3` | [MusicSeekStock.dll](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest/download/MusicSeekStock.dll) 和使用者权限 |
| 只支持 TS6 | `ts6` | [MusicPanelGateway.dll](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest/download/MusicPanelGateway.dll)、[HTTPS 网关](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest/download/MusicPanel-TS6-Gateway.zip)和使用者权限 |

已经部署 0.6.2 的 TS6 管理员，若遇到网易云待播删除或移动失败，只需[更新机器人模块](docs/ts6-server.md#更新已有部署)。播放器继续使用 0.6.2，无需重新安装、授权或配对。新部署直接使用发行页当前资产。

### Linux 一键安装

在机器人宿主机上，用有权写入机器人数据目录的普通账号运行。准备 **Python 3.11+**；直连部署 TS6 时还需要 **OpenSSL**。向导会校验文件、列出部署计划，经确认后备份并安装。

直接从 GitHub 下载同版本向导并运行。把 `all` 换成你需要的模式：

```sh
(p=$(mktemp) || exit; trap 'rm -f "$p"' EXIT; curl -fsSL --proto '=https' -o "$p" https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest/download/install-server.py && python3.11 "$p" all)
```

已下载源码时，可从项目根目录运行 `python3.11 scripts/install-server.py all`，向导会选择该模式最新的完整稳定发行版。可用 `--release <标签>` 固定版本，或用 `--assets-dir dist/server` 安装[本地构建](BUILD.md#服务端)。

**交给 Agent 安装**（把 `all` 换成需要的模式）：

> 请按 [MusicPanel README](https://github.com/Plumess/TS3AudioBot-MusicPanel) 在我现有的 TS3 Server 和 TS3AudioBot 上安装 MusicPanel，模式选 `all`。先核对机器人、音源和网络，列出计划并在我确认后备份、安装。管理接口保持现有访问范围，凭据由我在本机终端输入。最后用普通用户权限验证，并告诉我客户端怎么安装、还有哪些步骤需要我完成。

### 谁能使用面板

**朋友服推荐按频道开放。** 用 TeamSpeak 的频道密码或加入权限决定谁能进入机器人所在频道。同频道用户可用 TS6 面板点歌和播控，不需要提前分组；TS3 面板沿用已有的机器人命令权限。面板权限不会授予 TeamSpeak 管理权限。

向导给新启用的 TS6 默认选「同频道」，给 TS3 默认选「沿用现有机器人命令权限」。已有 TS6 权限默认保留。已安装的服务器可以直接按[同频道授权](docs/ts6-server.md#面板授权)调整，不需要重装。

### 按需限制播控

| 需求 | 推荐设置 |
| --- | --- |
| 只让频道管理员播控 | 选择本服的 `Channel Admin`，或建一个只分配给少数人的专用点歌组 |
| 大家能看，只有部分人能控制 | 同频道或 `Guest` 设为只读，再单独给专用组播控 |

定制时用本服的**频道组 ID**，不是频道 ID 或服务器组 ID。按 [TS3 授权](docs/ts3.md#授权与验收)或 [TS6 授权](docs/ts6-server.md#面板授权)修改机器人数据目录里的 `rights.toml`，再由机器人管理员私聊执行 `!rights reload`。**也要检查已有的聊天点歌权限**：两者分别有授权来源，限制面板不会自动收回聊天命令，TS3 面板还会复用这些命令权限。

### 配置与验收

- **[TS3 管理员指南](docs/ts3.md#管理员部署)**：配置机器人模块和频道组。进同一频道后，用普通玩家账号确认面板能读到曲目、能按授权控制播放。
- **[TS6 管理员指南](docs/ts6-server.md)**：网关默认复用能访问到它的域名或 IP，监听 `18443/TCP`。放行或转发这个端口，再把向导输出填入服务器的「主机消息」，显示模式选「不显示」。从玩家网络完成一次连接和播控验收。

两份指南均提供手动安装步骤和常见问题。

## 支持的音源

| 音源 | 支持的链接 | 播放列表 |
| --- | --- | --- |
| **网易云音乐** | 单曲、歌单、专辑，支持原样粘贴分享链接 | 播放网易云时，可把单曲设为「下一首播放」。支持顺序、循环和随机模式 |
| **哔哩哔哩** | 公开视频、短链、公开收藏夹、合集和系列；视频可带 `?p=2` | 列表可顺序或随机播放 |

机器人按需安装 [云音乐插件](https://github.com/577fkj/TS3AudioBot-CloudMusic-plugin) 或 [BiliAudio](https://github.com/Plumess/TS3AudioBot-BiliAudio)。B 站封面和待播需要 **BiliAudio v0.2.0 或更新版本**；网易云歌词依赖可用的歌词 API。TS3 和 B 站预览前三首；TS6 的网易云可在[支持分页的机器人](docs/ts6-server.md#网易云完整待播)上滚动查看完整列表。频道音量影响所有人，个人收听音量在 TeamSpeak 里调。

## 构建与目录

TS3 与 TS6 独立构建，按客户端选择安装包。源码按接入方式划分：

```text
integrations/
├── teamspeak3/          内嵌客户端插件、机器人模块
└── teamspeak6/          桌面端、Windows 安装器、网关、机器人模块和通信协议
libs/ts3audiobot/        两个机器人模块共用的音源识别
scripts/                 管理员安装向导和发布校验
docs/                    安装和使用指南
```

[构建说明](BUILD.md) · [版本记录](CHANGELOG.md) · [MIT 许可证](LICENSE)

感谢 [TeamSpeak 插件 SDK](https://github.com/teamspeak/ts3client-pluginsdk)、[TS3AudioBot](https://github.com/Splamy/TS3AudioBot)、云音乐插件和 BiliAudio 的维护者与贡献者。
