# 构建

## TeamSpeak 3 客户端

需要 CMake 3.16+、C++17、Qt 5.15 Widgets 与 Network，以及 [TeamSpeak 3 插件 SDK 26](https://github.com/teamspeak/ts3client-pluginsdk/releases/tag/26)。Windows 使用 MSVC x64 和对应的 Qt MSVC 版本。

```bash
cmake -S integrations/teamspeak3/client -B build -DCMAKE_BUILD_TYPE=Release -DTS3_PLUGIN_SDK=/path/to/sdk26 -DCMAKE_PREFIX_PATH=/path/to/Qt
cmake --build build --config Release
python3 integrations/teamspeak3/client/package_plugin.py linux-amd64 build/music_seek.so
```

Windows 打包使用 `python integrations/teamspeak3/client/package_plugin.py windows-x64 build/Release/music_seek.dll`；路径视所用 CMake 生成器而定。安装包在 `dist/ts3/`。

## TeamSpeak 6 客户端

Linux 客户端无需编译，运行 `python3 integrations/teamspeak6/desktop/package_linux.py` 生成 `dist/ts6/` 下的独立 ZIP。GTK、X11 和 Python websockets 依赖由用户系统提供。

Windows 构建使用 [MSYS2 UCRT64](https://www.msys2.org/) 的 Python、websockets、PyGObject、GTK 3、librsvg 和 Adwaita。用干净的 UCRT64 目录作为运行时来源：

```sh
pacman -S --needed mingw-w64-ucrt-x86_64-{python,python-websockets,python-gobject,gtk3,librsvg,adwaita-icon-theme}
mkdir -p build
cp -a /ucrt64 build/windows-runtime
pacman -Q | awk '$1 ~ /^mingw-w64-ucrt-x86_64-/' > build/windows-packages.txt
pacman -S --needed mingw-w64-ucrt-x86_64-{imagemagick,nsis}
python integrations/teamspeak6/installer/windows/build.py \
  --ucrt64 build/windows-runtime --packages build/windows-packages.txt \
  --package-db "$(cygpath -am /var/lib/pacman/local)"
```

安装器包含客户端运行库、许可文件和对应的 MSYS2 源码链接。构建还会下载并校验固定上游版本的 [Noto Sans SC](https://github.com/notofonts/noto-cjk) 与 SIL OFL 许可证；它是 MusicPanel 的私有界面字体，不安装到系统。Windows 构建使用打包的 Pango 运行库验收实际字形，并对比原系统字体的文字尺寸。产物在 `dist/ts6/`，不含服务器配置或凭据；发布时一并上传运行库源码清单。

## 服务端

准备 .NET Core 3.1 SDK。将 `BOT_LIB` 设为 [原版 TS3AudioBot 0.12.0](https://github.com/Splamy/TS3AudioBot/releases/tag/0.12.0) 发行包中 `TS3AudioBot.dll`、`TSLib.dll` 和 `NLog.dll` 所在的绝对路径：

```bash
dotnet build integrations/teamspeak3/bot-plugin/MusicSeekStock.csproj -p:TS3AudioBotLib="$BOT_LIB" -c Release -o dist/server
dotnet build integrations/teamspeak6/bot-plugin/MusicPanelGateway.csproj -p:TS3AudioBotLib="$BOT_LIB" -c Release -o dist/server
```

TS3 部署使用 `MusicSeekStock.dll`；TS6 部署使用 `MusicPanelGateway.dll` 和 Python 网关，见 [TS6 管理员指南](docs/ts6-server.md)。

```bash
python3 integrations/teamspeak6/gateway/package_gateway.py
```

网关包输出到 `dist/server/MusicPanel-TS6-Gateway.zip`。验收本地构建时，在所选模式的服务端产物目录生成 `SHA256SUMS`，再运行向导：

```sh
(cd dist/server && sha256sum -- MusicSeekStock.dll MusicPanelGateway.dll MusicPanel-TS6-Gateway.zip > SHA256SUMS)
python3.11 scripts/install-server.py all --assets-dir dist/server
```

将安装模式和校验命令中的资产按需要缩减到 `ts3`（`MusicSeekStock.dll`）或 `ts6`（`MusicPanelGateway.dll` 和网关 ZIP）即可验收单套安装。

## 发布

CI 构建四个客户端安装包、两个机器人 DLL、一个网关 ZIP 和 Windows 运行库源码清单，连同安装向导汇总为 `MusicPanel-release-assets`。汇总步骤核对文件名、版本和压缩包后生成 `SHA256SUMS`。TS3 和 TS6 共用发行版本，两个 `VERSION` 文件必须与 Release 标签一致；`all` 从该 Release 获取全部服务端资产。

用当前版本标签（例如 `v0.6.0`）触发构建后，官方仓库会创建 **Release 草稿**。核对发行说明和所有资产后，从 GitHub 发布草稿。普通分支构建只生成可下载的产物。

本地也可以把八项构建资产放到一个空目录，再加入安装向导，运行相同的校验：

```bash
cp scripts/install-server.py dist/release/
python3 scripts/prepare-release.py dist/release --tag "v$(tr -d '\r\n' < integrations/teamspeak6/VERSION)"
```


## 音源插件

云音乐插件和 BiliAudio 按各自项目说明安装。B 站的上一首需要音源提供来源信息，待播需要 `!bili queue`。
