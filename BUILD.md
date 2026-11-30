# 构建

## 客户端

需要 CMake 3.16+、C++17、Qt 5.15 Widgets 与 Network，以及 [TeamSpeak 3 插件 SDK 26](https://github.com/teamspeak/ts3client-pluginsdk/releases/tag/26)。Windows 使用 MSVC x64 和对应的 Qt MSVC 版本。

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DTS3_PLUGIN_SDK=/path/to/sdk26 -DCMAKE_PREFIX_PATH=/path/to/Qt
cmake --build build --config Release
python3 package_plugin.py linux-amd64 build/music_seek.so
```

Windows 打包使用 `python package_plugin.py windows-x64 build/Release/music_seek.dll`；路径视所用 CMake 生成器而定。

## 服务端

准备 .NET Core 3.1 SDK。将 `BOT_LIB` 设为 [原版 TS3AudioBot 0.12.0](https://github.com/Splamy/TS3AudioBot/releases/tag/0.12.0) 发行包中 `TS3AudioBot.dll`、`TSLib.dll` 和 `NLog.dll` 所在的绝对路径：

```bash
dotnet build server/MusicSeekStock.csproj -p:TS3AudioBotLib="$BOT_LIB" -c Release -o dist/server
```

部署只需要生成的 `dist/server/MusicSeekStock.dll`，不改原版依赖。

GitHub Actions 从同一份源码分别构建 Linux、Windows 与机器人模块。正式仓库无需预置 `sdk/`、`server/lib/` 或本地测试目录；这些都可以从上面列出的依赖重新准备。

## 音源插件

MusicPanel 不编译也不打包云音乐或 BiliAudio。按各自项目的说明安装；B 站历史回退需要带来源元数据的 BiliAudio，待播还需要它支持 `!bili queue`。
