using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using TS3AudioBot;
using TS3AudioBot.Audio;
using TS3AudioBot.CommandSystem;
using TS3AudioBot.CommandSystem.Commands;
using TS3AudioBot.Config;
using TS3AudioBot.Dependency;
using TS3AudioBot.Plugins;
using TS3AudioBot.Rights;
using TSLib;
using TSLib.Commands;
using TSLib.Full;
using TSLib.Messages;

namespace MusicSeek
{
    public sealed class MusicSeekStock : IBotPlugin
    {
        private const string PluginName = "music_seek";
        private const string Protocol = "ms4";
        private static readonly string[] ControlRights = {
            "cmd.song", "cmd.seek", "cmd.pause", "cmd.volume",
            "cmd.yun.play", "cmd.yun.add", "cmd.yun.next", "cmd.yun.mode", "cmd.yun.list",
            "cmd.bili.play", "cmd.bili.list", "cmd.bili.shuffle", "cmd.bili.next", "cmd.bili.mode", "cmd.bili.queue"
        };
        private static readonly NLog.Logger Log = NLog.LogManager.GetCurrentClassLogger();
        private static readonly JsonSerializerOptions Json = new JsonSerializerOptions
        {
            Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
        };
        private readonly TsFullClient client;
        private readonly Ts3Client botClient;
        private readonly Bot bot;
        private readonly Player player;
        private readonly PlayManager playback;
        private readonly RightsManager rights;
        private readonly BotInjector injector;
        private readonly ConfBot config;
        private readonly NeteaseLyrics lyrics = new NeteaseLyrics(Environment.GetEnvironmentVariable("MUSICSEEK_NETEASE_API"));
        private readonly Dictionary<ClientId, (long State, long Seek)> lastRequest =
            new Dictionary<ClientId, (long State, long Seek)>();
        private readonly Dictionary<ClientId, long> lastHello = new Dictionary<ClientId, long>();
        private readonly Dictionary<ClientId, Guid> sessionsByClient = new Dictionary<ClientId, Guid>();
        private readonly Dictionary<Guid, Session> sessions = new Dictionary<Guid, Session>();
        private readonly List<MediaLink?> history = new List<MediaLink?>();
        private int historyIndex = -1;
        private int replayIndex = -1;
        private PlayInfoEventArgs? track;
        private Guid trackId;
        private Guid revision = Guid.NewGuid();
        private bool busy;
        private bool active;

        private sealed class Session
        {
            public readonly ClientId Client;
            public readonly Uid Uid;
            public ulong Sequence;

            public Session(ClientId client, Uid uid) => (Client, Uid) = (client, uid);
        }

        public MusicSeekStock(TsFullClient client, Ts3Client botClient, Bot bot, Player player,
            PlayManager playback, RightsManager rights, BotInjector injector, ConfBot config)
        {
            this.client = client;
            this.botClient = botClient;
            this.bot = bot;
            this.player = player;
            this.playback = playback;
            this.rights = rights;
            this.injector = injector;
            this.config = config;
        }

        public void Initialize()
        {
            active = true;
            client.OnEachPluginCommand += ReceivePluginMessage;
            botClient.OnMessageReceived += Receive;
            client.OnEachClientLeftView += Leave;
            client.OnDisconnected += Disconnected;
            playback.AfterResourceStarted += OnStarted;
            Observe(playback.CurrentPlayData);
            Log.Info("MusicSeek stock module ready");
        }

        public void Dispose()
        {
            active = false;
            client.OnEachPluginCommand -= ReceivePluginMessage;
            botClient.OnMessageReceived -= Receive;
            client.OnEachClientLeftView -= Leave;
            client.OnDisconnected -= Disconnected;
            playback.AfterResourceStarted -= OnStarted;
            ClearRequests();
            lyrics.Dispose();
        }

        private void Leave(object? sender, ClientLeftView message)
        {
            lastRequest.Remove(message.ClientId);
            lastHello.Remove(message.ClientId);
            RemoveSession(message.ClientId);
        }

        private void Disconnected(object? sender, DisconnectEventArgs args) => ClearRequests();

        private void ClearRequests()
        {
            lastRequest.Clear();
            lastHello.Clear();
            sessionsByClient.Clear();
            sessions.Clear();
        }

        private void RemoveSession(ClientId id)
        {
            if (sessionsByClient.Remove(id, out var key))
                sessions.Remove(key);
        }

        private async void ReceivePluginMessage(object? sender, PluginCommand message)
        {
            if (!active || message.Name != PluginName || message.Data == null || message.Data.Length > 760)
                return;
            var parts = message.Data.Split(' ');
            if (parts.Length < 4 || parts[0] != Protocol || !Guid.TryParseExact(parts[1], "N", out _))
                return;
            if (parts.Length == 4 && parts[2] == "hello")
            {
                await Discover(parts[1], parts[3]);
                return;
            }
            if (parts.Length < 6 || parts[2] != "use" ||
                !Guid.TryParseExact(parts[3], "N", out var ticket) || !sessions.TryGetValue(ticket, out var session) ||
                !ulong.TryParse(parts[4], NumberStyles.None, CultureInfo.InvariantCulture, out ulong sequence) ||
                sequence <= session.Sequence || !ClientInChannel(session.Client, session.Uid))
                return;

            var operation = parts[5];
            bool writes = operation != "state" && operation != "lyric" && operation != "queue" && operation != "details";
            var expectedParts = operation switch
            {
                "state" => 6,
                "seek" => 9,
                "lyric" => 8,
                "queue" => 8,
                "details" => 7,
                "pause" => 8,
                "volume" => 8,
                "previous" => 7,
                "next" => 7,
                "mode" => 9,
                "link" => 10,
                _ => 0
            };
            if (parts.Length != expectedParts || !AllowRequest(session.Client, writes))
                return;
            session.Sequence = sequence;
            try
            {
                await Handle(session.Client, session.Uid, parts[1], parts, session);
            }
            catch (Exception error)
            {
                Log.Warn(error, "MusicSeek request failed");
            }
        }

        private async Task Discover(string nonce, string target)
        {
            if (!ushort.TryParse(target, NumberStyles.None, CultureInfo.InvariantCulture, out ushort recipient))
                return;
            var id = (ClientId)recipient;
            if (id == client.ClientId || !client.Book.Clients.TryGetValue(id, out var peer) ||
                !(peer.Uid is Uid uid) || !ClientInChannel(id, uid))
                return;
            long now = Stopwatch.GetTimestamp();
            if (lastHello.TryGetValue(id, out long previous) && now - previous < Stopwatch.Frequency)
                return;
            lastHello[id] = now;
            try
            {
                // 探测只返回能力标记，不能用来读取进度或控制播放。
                await Reply(id, uid, nonce, new { hello = true });
            }
            catch (Exception error)
            {
                Log.Debug(error, "MusicSeek discovery reply failed");
            }
        }

        private async Task Receive(object? sender, TextMessage message)
        {
            if (!active || message.Target != TextMessageTargetMode.Private ||
                (message.TargetClientId.HasValue && message.TargetClientId.Value != client.ClientId) ||
                message.Message == null || message.Message.Length > 128 ||
                !message.Message.StartsWith(Protocol + " ", StringComparison.Ordinal) ||
                message.InvokerId == ClientId.Null || message.InvokerId == client.ClientId ||
                !(message.InvokerUid is Uid uid) || string.IsNullOrEmpty(uid.Value) ||
                !ClientInChannel(message.InvokerId, uid))
                return;

            var parts = message.Message.Split(' ');
            if (parts.Length != 3 || parts[0] != Protocol || parts[2] != "join" ||
                !Guid.TryParseExact(parts[1], "N", out _) || !AllowRequest(message.InvokerId, false))
                return;

            try
            {
                await Handle(message.InvokerId, uid, parts[1], null, null);
            }
            catch (Exception error)
            {
                Log.Warn(error, "MusicSeek request failed");
            }
        }

        private bool AllowRequest(ClientId id, bool seek)
        {
            long now = Stopwatch.GetTimestamp();
            lastRequest.TryGetValue(id, out var last);
            long previous = seek ? last.Seek : last.State;
            if (previous != 0 && now - previous < Stopwatch.Frequency / (seek ? 2 : 4))
                return false;
            lastRequest[id] = seek ? (last.State, now) : (now, last.Seek);
            return true;
        }

        private bool ClientInChannel(ClientId id, Uid uid)
        {
            var clients = client.Book.Clients;
            return clients.TryGetValue(client.ClientId, out var own) &&
                clients.TryGetValue(id, out var peer) && peer.Uid == uid && peer.Channel == own.Channel;
        }

        private ExecutionInformation CreateRequest(ClientId id, Uid uid)
        {
            var caller = client.Book.Clients[id];
            var invoker = new ClientCall(uid, string.Empty, caller.DatabaseId, caller.Channel, id,
                caller.Name, TextMessageTargetMode.Private, caller.ServerGroups.ToArray(), caller.ChannelGroup);
            var request = new ExecutionInformation(injector);
            request.AddModule(invoker);
            request.AddModule<InvokerData>(invoker);
            request.AddModule(new CallerInfo(false) { CommandComplexityMax = config.Commands.CommandComplexity.Value });
            return request;
        }

        private bool IsCurrent(ClientId id, Uid uid, Session? session) =>
            active && ClientInChannel(id, uid) &&
            (session == null || (sessionsByClient.TryGetValue(id, out var key) &&
                sessions.TryGetValue(key, out var live) && ReferenceEquals(session, live)));

        private bool CanView(string[] allowed, Uid uid) =>
            allowed.Contains("cmd.song") && (!bot.QuizMode || playback.CurrentPlayData?.Invoker.ClientUid == uid);

        private Task OnStarted(object? sender, PlayInfoEventArgs started)
        {
            Observe(started);
            return Task.CompletedTask;
        }

        private void Observe(PlayInfoEventArgs? current)
        {
            if (ReferenceEquals(track, current))
                return;
            track = current;
            trackId = Guid.NewGuid();
            revision = Guid.NewGuid();
            if (current == null)
                return;

            var item = MediaLink.FromTrack(current);
            if (replayIndex >= 0 && replayIndex < history.Count && item != null && item.Matches(history[replayIndex]))
            {
                historyIndex = replayIndex;
                replayIndex = -1;
                return;
            }

            replayIndex = -1;
            // 未知曲目也占一个位置，避免把「上一首」悄悄跳成更早的一首。
            if (historyIndex + 1 < history.Count)
                history.RemoveRange(historyIndex + 1, history.Count - historyIndex - 1);
            history.Add(item);
            if (history.Count > 30)
                history.RemoveAt(0);
            historyIndex = history.Count - 1;
        }

        private MediaLink? Previous => historyIndex > 0 ? history[historyIndex - 1] : null;

        private async Task Handle(ClientId id, Uid uid, string nonce, string[]? args, Session? session)
        {
            var request = CreateRequest(id, uid);
            var allowed = await rights.GetRightsSubset(request, ControlRights);
            if (!IsCurrent(id, uid, session))
                return;
            if (!CanView(allowed, uid))
            {
                await Reply(id, uid, nonce, new { error = "denied" });
                return;
            }

            Observe(playback.CurrentPlayData);
            var media = MediaLink.FromTrack(track);
            var action = args?[5];
            if (action == "lyric")
            {
                await ReplyLyrics(id, uid, nonce, args!, session!, media);
                return;
            }
            if (action == "queue")
            {
                await ReplyQueue(id, uid, nonce, args!, session!, request, allowed, media);
                return;
            }
            if (action == "details")
            {
                if (media == null || !Guid.TryParseExact(args![6], "N", out var requestedTrack) || requestedTrack != trackId)
                    await Reply(id, uid, nonce, new { error = "unavailable" });
                else
                    await Reply(id, uid, nonce, new { url = media.PublicUrl(), cover = media.CoverFor(track) });
                return;
            }
            if (action != null && action != "state")
            {
                var error = await ChangePlayback(request, allowed, args!, media);
                await Reply(id, uid, nonce, new { error, mode = action == "mode" && error == null ? args![8] : null });
                return;
            }

            string title = new string((track?.ResourceData.ResourceTitle ?? "").Where(c => !char.IsControl(c)).Take(96).ToArray());
            while (Encoding.UTF8.GetByteCount(JsonSerializer.Serialize(title, Json)) > 260)
                title = title.Substring(0, title.Length - 1);
            string? ticketText = null;
            if (session == null)
            {
                // 只有经过原版私聊验证的身份能获得一次连接期凭据。
                RemoveSession(id);
                var ticket = Guid.NewGuid();
                sessionsByClient[id] = ticket;
                sessions[ticket] = new Session(id, uid);
                ticketText = ticket.ToString("N");
            }
            var previous = Previous;
            int vol = Math.Clamp((int)Math.Round(player.Volume), 0, 100);
            int maxVolume = Math.Clamp((int)Math.Floor(Math.Max(config.Audio.MaxUserVolume.Value, player.Volume)), 0, 100);
            await Reply(id, uid, nonce, new
            {
                session = ticketText,
                title,
                source = media?.Source ?? "",
                track = track == null ? string.Empty : trackId.ToString("N"),
                revision = revision.ToString("N"),
                position = Seconds(player.Position),
                duration = Seconds(player.Length ?? track?.PlayResource.SongInfo?.Length),
                paused = player.Paused,
                seek = !busy && allowed.Contains("cmd.seek") && player.Length > TimeSpan.Zero && track != null,
                pause = !busy && track != null && allowed.Contains("cmd.pause"),
                previous = !busy && previous != null && allowed.Contains("cmd." + previous.Source + ".play"),
                next = !busy && media != null && allowed.Contains("cmd." + media.Source + ".next"),
                mode = !busy && media != null && allowed.Contains("cmd." + media.Source + ".mode"),
                queue = media != null && QueueCommand(allowed, media.Source) != null,
                details = media != null,
                volume = vol,
                volumeMax = maxVolume,
                adjust = !busy && allowed.Contains("cmd.volume"),
                lyrics = lyrics.Enabled && media?.SongId != null,
                yplay = !busy && allowed.Contains("cmd.yun.play"),
                yadd = !busy && media?.Source == MediaLink.Yun && allowed.Contains("cmd.yun.add"),
                bplay = !busy && allowed.Contains("cmd.bili.play"),
                bseq = !busy && allowed.Contains("cmd.bili.list"),
                brand = !busy && allowed.Contains("cmd.bili.shuffle")
            });
        }

        private async Task<string?> ChangePlayback(ExecutionInformation context, string[] allowed, string[] args, MediaLink? media)
        {
            var action = args[5];
            var expectedRevision = action == "seek" ? args[7] : args[6];
            if (action == "seek" && (track == null || !Guid.TryParseExact(args[6], "N", out var expectedTrack) || expectedTrack != trackId))
                return "changed";
            if (!Guid.TryParseExact(expectedRevision, "N", out var expected) || expected != revision)
                return "conflict";
            if (busy)
                return "busy";

            MediaLink? link = null;
            string? group = null;
            string? subcommand = null;
            object? mode = null;
            int value = 0;
            switch (action)
            {
                case "seek":
                    if (!allowed.Contains("cmd.seek")) return "denied";
                    if (!int.TryParse(args[8], NumberStyles.None, CultureInfo.InvariantCulture, out value) ||
                        player.Length == null || value > player.Length.Value.TotalSeconds) return "range";
                    break;
                case "pause":
                    if (!allowed.Contains("cmd.pause")) return "denied";
                    if (track == null || (args[7] != "0" && args[7] != "1")) return "invalid";
                    break;
                case "volume":
                    if (!allowed.Contains("cmd.volume")) return "denied";
                    if (!int.TryParse(args[7], NumberStyles.None, CultureInfo.InvariantCulture, out value) || value > 100 ||
                        (value > config.Audio.MaxUserVolume.Value && value > player.Volume)) return "range";
                    break;
                case "previous":
                    link = Previous;
                    if (link == null) return "empty";
                    group = link.Source;
                    subcommand = "play";
                    break;
                case "next":
                    group = media?.Source;
                    if (group == null) return "empty";
                    subcommand = "next";
                    break;
                case "mode":
                    group = args[7];
                    if (media?.Source != group) return "changed";
                    subcommand = "mode";
                    if (group == MediaLink.Yun && args[8].Length == 1 &&
                        int.TryParse(args[8], NumberStyles.None, CultureInfo.InvariantCulture, out value) &&
                        value <= 3)
                        mode = value;
                    else if (group == MediaLink.Bili && (args[8] == "seq" || args[8] == "random"))
                        mode = args[8];
                    else
                        return "invalid";
                    break;
                case "link":
                    group = args[7];
                    link = MediaLink.Parse(group, DecodeLink(args[9]));
                    if (link == null) return "invalid";
                    subcommand = args[8];
                    if (group == MediaLink.Yun && subcommand == "add")
                    {
                        if (link.SongId == null || media?.Source != group) return "invalid";
                    }
                    else if (subcommand != "play" &&
                        !(group == MediaLink.Bili && (subcommand == "list" || subcommand == "shuffle") && link.Collection))
                    {
                        return "invalid";
                    }
                    break;
                default:
                    return "invalid";
            }

            BotCommand? existing = null;
            if (group != null)
            {
                if (!allowed.Contains("cmd." + group + "." + subcommand))
                    return "denied";
                existing = FindCommand(group, subcommand!);
                if (existing == null)
                    return "unavailable";
            }

            // 先更新版本，再执行，其他用户的旧操作不会在耗时解析后覆盖它。
            revision = Guid.NewGuid();
            busy = true;
            try
            {
                switch (action)
                {
                    case "seek":
                        await MainCommands.CommandSeek(player, TimeSpan.FromSeconds(value));
                        break;
                    case "pause":
                        player.Paused = args[7] == "1";
                        break;
                    case "volume":
                        MainCommands.CommandVolume(context, player, context.GetModuleOrThrow<CallerInfo>(), config,
                            value.ToString(CultureInfo.InvariantCulture));
                        break;
                    default:
                        var before = playback.CurrentPlayData;
                        if (action == "previous")
                            replayIndex = historyIndex - 1;
                        // 链接与播放模式直接交给原命令的参数绑定器。
                        var argument = mode ?? link?.Url;
                        var result = await existing!.Execute(context, argument == null
                            ? Array.Empty<ICommand>() : new ICommand[] { new ResultCommand(argument) });
                        Observe(playback.CurrentPlayData);
                        if (action == "mode")
                            return ModeResult(group!, args[8], result);
                        if (subcommand == "add")
                            return result is string added && added == "已添加到下一首播放" ? null : "failed";
                        if (ReferenceEquals(before, playback.CurrentPlayData))
                            return action == "next" ? "empty" : "failed";
                        break;
                }
                return null;
            }
            catch (CommandException ex) when (ex.Reason == CommandExceptionReason.MissingRights)
            {
                return "denied";
            }
            catch (Exception ex)
            {
                Log.Debug(ex, "MusicSeek playback operation failed");
                return "failed";
            }
            finally
            {
                replayIndex = -1;
                busy = false;
            }
        }

        private BotCommand? FindCommand(string group, string name)
        {
            var dispatcher = injector.GetModuleOrThrow<CommandManager>().RootGroup;
            return (dispatcher.GetCommand(group) as CommandGroup)?.GetCommand(name) as BotCommand;
        }

        private BotCommand? QueueCommand(string[] allowed, string source)
        {
            var name = source == MediaLink.Yun ? "list" : "queue";
            return allowed.Contains("cmd." + source + "." + name) ? FindCommand(source, name) : null;
        }

        private async Task ReplyQueue(ClientId id, Uid uid, string nonce, string[] args, Session session,
            ExecutionInformation request, string[] allowed, MediaLink? media)
        {
            var query = media == null ? null : QueueCommand(allowed, media.Source);
            if (query == null || !Guid.TryParseExact(args[6], "N", out var requestedTrack) ||
                requestedTrack != trackId || !Guid.TryParseExact(args[7], "N", out var requestedRevision) ||
                requestedRevision != revision || busy)
            {
                await Reply(id, uid, nonce, new { error = "unavailable" });
                return;
            }
            (string mode, string[] entries, string? name, int? remaining, int? index, int? total) result;
            try
            {
                var text = await query.Execute(request, Array.Empty<ICommand>()) as string;
                result = ReadQueue(media!.Source, text ?? string.Empty);
            }
            catch (Exception ex)
            {
                Log.Debug(ex, "MusicSeek queue query failed");
                await Reply(id, uid, nonce, new { error = "unavailable" });
                return;
            }
            Observe(playback.CurrentPlayData);
            if (!IsCurrent(id, uid, session) || requestedTrack != trackId || requestedRevision != revision)
                return;
            var latestRights = await rights.GetRightsSubset(CreateRequest(id, uid), ControlRights);
            if (!CanView(latestRights, uid) || QueueCommand(latestRights, media!.Source) == null ||
                !IsCurrent(id, uid, session) || requestedRevision != revision ||
                !ReferenceEquals(track, playback.CurrentPlayData))
                return;

            var titles = new List<string>();
            foreach (var entry in result.entries.Take(3))
            {
                var title = new string(entry.Where(c => !char.IsControl(c)).Take(72).ToArray());
                while (Encoding.UTF8.GetByteCount(JsonSerializer.Serialize(title, Json)) > 136)
                    title = title.Substring(0, title.Length - 1);
                if (!string.IsNullOrWhiteSpace(title))
                    titles.Add(title);
            }
            var name = new string((result.name ?? "").Where(c => !char.IsControl(c)).Take(48).ToArray());
            while (Encoding.UTF8.GetByteCount(JsonSerializer.Serialize(name, Json)) > 110)
                name = name.Substring(0, name.Length - 1);
            await Reply(id, uid, nonce, new { mode = result.mode, titles, name, result.remaining, result.index, result.total });
        }

        private static (string mode, string[] entries, string? name, int? remaining, int? index, int? total)
            ReadQueue(string source, string text)
        {
            if (source == MediaLink.Bili)
            {
                using var json = JsonDocument.Parse(text);
                var root = json.RootElement;
                var mode = root.TryGetProperty("mode", out var field) ? field.GetString() : null;
                var entries = root.TryGetProperty("titles", out field)
                    ? field.EnumerateArray().Take(3).Select(title => title.GetString() ?? string.Empty).ToArray()
                    : Array.Empty<string>();
                int? remaining = root.TryGetProperty("remaining", out field) &&
                    field.ValueKind == JsonValueKind.Number && field.TryGetInt32(out var count) && count >= 0 ? count : (int?)null;
                return (mode ?? string.Empty, entries, null, remaining, null, null);
            }
            var lines = text.Split('\n');
            const string header = "当前播放模式：";
            var modeText = lines.FirstOrDefault(line => line.StartsWith(header, StringComparison.Ordinal))
                ?.Substring(header.Length).Trim();
            var yunMode = modeText switch
            {
                "顺序播放" => "0",
                "顺序循环" => "1",
                "当顺序循环" => "1",
                "随机播放" => "2",
                "随机循环" => "3",
                _ => string.Empty
            };
            var yunEntries = lines.Select(line => Regex.Match(line.TrimEnd(), @"^\d{1,2}:\s+(.+)$"))
                .Where(match => match.Success).Take(3)
                .Select(match => Regex.Replace(match.Groups[1].Value, @"\[/?URL(?:=[^\]]*)?\]", "", RegexOptions.IgnoreCase))
                .ToArray();
            var summary = Regex.Match(text, @"^播放列表[ \t]+(?:\[URL=[^\]\r\n]+\](?<name>[^\r\n]*?)\[/URL\][ \t]*)?\[(?<index>\d{1,7})/(?<total>\d{1,7})\][ \t\r]*$",
                RegexOptions.Multiline | RegexOptions.IgnoreCase);
            if (summary.Success && int.TryParse(summary.Groups["index"].Value, out var index) &&
                int.TryParse(summary.Groups["total"].Value, out var total) && total > 0 && index <= total)
                return (yunMode, yunEntries, summary.Groups["name"].Value, null, index, total);
            return (yunMode, yunEntries, null, null, null, null);
        }

        private static string? ModeResult(string source, string mode, object? result)
        {
            if (source == MediaLink.Bili)
            {
                if (result is string unavailable && unavailable == "当前没有 Bilibili 列表")
                    return "no-list";
                var expected = mode == "seq" ? "已改为顺序播放剩余条目" : "已改为随机播放剩余条目";
                return Equals(result, expected) ? null : "failed";
            }
            var yunMode = mode switch
            {
                "0" => "顺序播放",
                "1" => "顺序循环",
                "2" => "随机播放",
                _ => "随机循环"
            };
            return Equals(result, "当前播放模式为" + yunMode) ? null : "failed";
        }

        private async Task ReplyLyrics(ClientId id, Uid uid, string nonce, string[] args, Session session, MediaLink? media)
        {
            if (media?.SongId == null || !lyrics.Enabled ||
                !Guid.TryParseExact(args[6], "N", out var requestedTrack) || requestedTrack != trackId ||
                !int.TryParse(args[7], NumberStyles.None, CultureInfo.InvariantCulture, out var offset) || offset > 240)
            {
                await Reply(id, uid, nonce, new { error = "unavailable" });
                return;
            }

            NeteaseLyrics.Line[] lines;
            try { lines = await lyrics.Get(media.SongId); }
            catch (Exception ex)
            {
                Log.Debug(ex, "MusicSeek lyric fetch failed");
                await Reply(id, uid, nonce, new { error = "failed" });
                return;
            }
            if (!IsCurrent(id, uid, session))
                return;
            Observe(playback.CurrentPlayData);
            var allowed = await rights.GetRightsSubset(CreateRequest(id, uid), "cmd.song");
            if (requestedTrack != trackId || !CanView(allowed, uid) || !IsCurrent(id, uid, session) ||
                !ReferenceEquals(track, playback.CurrentPlayData))
                return;

            var result = new List<object[]>();
            int bytes = 0;
            int i = offset;
            for (; i < lines.Length && i < offset + 12; i++)
            {
                var row = new object[] { lines[i].At, lines[i].Text };
                bytes += Encoding.UTF8.GetByteCount(JsonSerializer.Serialize(row, Json)) + 1;
                if (bytes > 670)
                    break;
                result.Add(row);
            }
            await Reply(id, uid, nonce, new { lines = result, next = i < lines.Length ? i : -1 });
        }

        private static string? DecodeLink(string arg)
        {
            if (arg.Length > 520 || arg.Length % 4 == 1)
                return null;
            try
            {
                return Encoding.UTF8.GetString(Convert.FromBase64String(arg.Replace('-', '+').Replace('_', '/')
                    .PadRight((arg.Length + 3) / 4 * 4, '=')));
            }
            catch (FormatException) { return null; }
        }

        private static int Seconds(TimeSpan? time) => (int)Math.Clamp(time?.TotalSeconds ?? 0, 0, 86400);

        private async Task Reply(ClientId id, Uid uid, string nonce, object payload)
        {
            if (!active || !client.Connected || !ClientInChannel(id, uid))
                return;
            string message = Protocol + " " + nonce + " " + JsonSerializer.Serialize(payload, Json);
            await client.SendVoid(new TsCommand("plugincmd")
            {
                { "name", PluginName },
                { "data", message },
                { "targetmode", (int)PluginTargetMode.Client },
                { "target", id }
            });
        }
    }
}
