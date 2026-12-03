# MusicPanel · TeamSpeak 6 客户端

MusicPanel 是与 TeamSpeak 6 并排使用的独立播放器。使用前，向管理员确认所在服务器已为机器人启用 **TS6 MusicPanel 网关**。服务器可以继续使用 TS3 Server。

## 安装与连接

- **Windows x64：** 从[最新版发行页](https://github.com/Plumess/TS3AudioBot-MusicPanel/releases/latest)运行 `MusicPanel-TS6-*-Windows-x64.exe`，随后从开始菜单打开 MusicPanel。无需单独安装中文字体。
- **Linux x64（X11）：** 准备 Python 3.9+、GTK 3、PyGObject、Xlib 和 Python websockets。Debian / Ubuntu 的依赖安装示例：

```sh
sudo apt install python3-gi python3-xlib python3-websockets gir1.2-gtk-3.0 librsvg2-common adwaita-icon-theme
```

Linux 从同一发行页下载并解压 `MusicPanel-TS6-*-Linux-x64.zip`，在解压目录运行 `sh run-linux.sh`。

1. 打开 TeamSpeak 6 的「设置 → 扩展 → 远程应用程序」，启用本机访问，端口保持 `5899`。
2. 连接语音服务器，进入机器人所在频道，打开 MusicPanel。
3. **首次授权：点 TS6 主窗口左上角带红点的铃铛 →「MusicPanel」授权请求 →「允许」。** 如果小窗提示「请在 TeamSpeak 6 允许 MusicPanel 访问远程应用」，就在这里完成授权。
4. 回到播放器，看到机器人和当前曲目或「暂无播放」即可点歌。同时连接多个服务器时，可在小窗标题栏选中要控制的服务器。

面板从 TeamSpeak 自动发现网关。首次配对可能出现一条机器人私聊；设备授权有效的 **30 天**内，重连和续期走 HTTPS。

## 使用播放器

粘贴网易云单曲、歌单、专辑，或 B 站公开的视频、短链、收藏夹、合集和系列。可以暂停、切歌、拖动进度并查看封面、网易云歌词和待播；具体操作取决于音源和管理员授予的权限。

展开「接下来」可查看待播数量；网易云循环模式显示完整循环列表的首数。机器人支持分页时，列表默认可见六行，鼠标放在列表上向下滚动可以继续加载。旧版云音乐插件和 B 站显示总数及最多三首预览。

在支持编辑的网易云队列中，把鼠标移到曲目上点右侧「⋯」，也可右键曲目，选择「移到下一首」或「从列表移除」。移除正在播放的曲目不打断播放，只会让它不再进入后续循环。编辑需要频道播控权限；若列表刚被别人改动，等它刷新后重新选择曲目。

拖标题栏可移动小窗，拖右下角可缩放。它会记住位置与尺寸。切到其他应用时收起，回到 TS6 恢复；也可用任务栏或 `Ctrl+Shift+M` 唤出。外观默认跟随 TS6，右上角设置可以切换。频道音量影响所有人，个人收听音量在 TeamSpeak 中调。

## 常见问题

| 现象 | 怎么处理 |
| --- | --- |
| 没看到授权请求 | 检查「远程应用程序」是否启用且使用端口 `5899`，再从小窗设置点「重新连接 TeamSpeak」，回 TS6 点左上角的铃铛。 |
| 提示选择服务器或等待机器人 | 在小窗标题栏选服，确认双方实际进了同一频道。仍无法连接时，向管理员确认服务器登记和频道组权限。 |
| 网关不可达、证书不匹配 | 请管理员从玩家网络检查网关地址、端口与登记的证书指纹。 |
| 能看到歌曲，无法播控 | 向管理员确认你的频道组是否为只读，并检查当前歌曲或音源是否支持该操作。 |
| Linux 启动失败或小窗行为异常 | 检查依赖是否齐全，并用 `echo "$XDG_SESSION_TYPE"` 确认桌面会话为 `x11`。 |

## 卸载

先在播放器菜单中退出 MusicPanel。Windows 在「设置 → 已安装的应用」中卸载。Linux 删除解压目录；若要清理播放器设置和授权，再删除 `${XDG_CONFIG_HOME:-$HOME/.config}/musicpanel-ts6`。可在 TeamSpeak 的远程应用列表中单独撤销授权。

[MusicPanel 项目主页](https://github.com/Plumess/TS3AudioBot-MusicPanel)
