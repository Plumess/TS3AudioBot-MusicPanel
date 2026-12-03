using System;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using MusicSeek;
using TS3AudioBot;
using TS3AudioBot.CommandSystem;
using TS3AudioBot.CommandSystem.Commands;
using TS3AudioBot.Dependency;
using TSLib;
using TSLib.Messages;

namespace MusicPanel.Ts6
{
    public sealed partial class MusicPanelGateway
    {
        private Socket? listener;
        private string? boundPath;
        private readonly SemaphoreSlim slots = new SemaphoreSlim(12);

        [DllImport("libc", SetLastError = true)]
        private static extern int chmod(string path, uint mode);

        private void StartSocket(string path)
        {
            if (!RuntimeInformation.IsOSPlatform(OSPlatform.Linux))
                return;
            if ((File.GetAttributes(Path.GetDirectoryName(path)!) & FileAttributes.ReparsePoint) != 0)
                return;
            var socket = new Socket(AddressFamily.Unix, SocketType.Stream, ProtocolType.Unspecified);
            var endpoint = new UnixDomainSocketEndPoint(path);
            try
            {
                try { socket.Bind(endpoint); }
                catch (SocketException error) when (error.SocketErrorCode == SocketError.AddressAlreadyInUse)
                {
                    using var probe = new Socket(AddressFamily.Unix, SocketType.Stream, ProtocolType.Unspecified);
                    try { probe.Connect(endpoint); }
                    catch (SocketException probeError) when (probeError.SocketErrorCode == SocketError.ConnectionRefused)
                    {
                        File.Delete(path);
                        socket.Bind(endpoint);
                    }
                }
                // The installer owns the private directory. The socket is shared with a containerized bot.
                if (!socket.IsBound || chmod(path, 438) != 0)
                    throw new IOException();
                boundPath = path;
                socket.Listen(12);
                listener = socket;
                var scheduler = TaskScheduler.Current;
                _ = Task.Run(() => Listen(socket, scheduler));
            }
            catch (Exception error) when (error is SocketException || error is IOException)
            {
                socket.Dispose();
                Log.Warn("MusicPanel TS6 could not start its local socket");
            }
        }

        private void StopSocket()
        {
            listener?.Dispose();
            listener = null;
            if (boundPath is string path)
            {
                try { File.Delete(path); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
                boundPath = null;
            }
        }

        private async Task Listen(Socket socket, TaskScheduler scheduler)
        {
            try
            {
                while (true)
                {
                    var peer = await socket.AcceptAsync();
                    if (!slots.Wait(0))
                        peer.Dispose();
                    else
                        _ = Serve(peer, scheduler);
                }
            }
            catch (Exception error) when (error is ObjectDisposedException || error is SocketException) { }
        }

        private async Task Serve(Socket peer, TaskScheduler scheduler)
        {
            try
            {
                using var stream = new NetworkStream(peer, ownsSocket: true);
                using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(3));
                var bytes = new byte[4096];
                int count = 0, end = -1;
                while (count < bytes.Length && end < 0)
                {
                    int size = await stream.ReadAsync(bytes, count, bytes.Length - count, deadline.Token);
                    if (size == 0)
                        return;
                    end = Array.IndexOf(bytes, (byte)'\n', count, size);
                    count += size;
                }
                if (end < 0 || end + 1 != count)
                    return;
                using var message = JsonDocument.Parse(bytes.AsMemory(0, end), new JsonDocumentOptions { MaxDepth = 6 });
                var root = message.RootElement;
                var key = root.GetProperty("key").GetString();
                var secret = pairSecret;
                if (key == null || key.Length != 64 || secret == null ||
                    !CryptographicOperations.FixedTimeEquals(Encoding.ASCII.GetBytes(key), secret))
                    return;
                object reply = await Task.Factory.StartNew(
                    () => SocketCommand(root), CancellationToken.None, TaskCreationOptions.None, scheduler).Unwrap();
                byte[] result = Encoding.UTF8.GetBytes(JsonSerializer.Serialize(reply) + "\n");
                if (result.Length <= 128 * 1024)
                {
                    using var writeLimit = new CancellationTokenSource(TimeSpan.FromSeconds(3));
                    await stream.WriteAsync(result, 0, result.Length, writeLimit.Token);
                }
            }
            catch (Exception error) when (error is IOException || error is OperationCanceledException
                || error is SocketException || error is ObjectDisposedException || error is JsonException
                || error is InvalidOperationException || error is System.Collections.Generic.KeyNotFoundException) { }
            finally { slots.Release(); }
        }

        private async Task<object> SocketCommand(JsonElement root)
        {
            string? action = root.GetProperty("op").GetString();
            if (action == "identity")
                return new { ok = true, value = new { botUid = client.Connected ? client.Identity?.ClientUid.Value : null,
                    serverUid = pairServer } };
            string? uid = root.GetProperty("uid").GetString();
            string? expectedChannel = root.GetProperty("channel").GetString();
            if (uid == null || !UidFormat.IsMatch(uid) || uid == client.Identity?.ClientUid.Value || listener == null)
                return new { error = "different_channel" };
            var candidate = client.Book.Clients.Values.FirstOrDefault(peer => peer.Uid?.Value == uid);
            if (candidate == null || !(candidate.Uid is Uid identity) || !SameChannel(candidate.Id, identity))
                return new { error = "different_channel" };
            var channel = candidate.Channel;
            string channelText = channel.Value.ToString(CultureInfo.InvariantCulture);
            if (expectedChannel != null && expectedChannel != channelText)
                return new { error = "different_channel" };
            var caller = new ClientCall(identity, string.Empty, candidate.DatabaseId, channel, candidate.Id,
                candidate.Name, TextMessageTargetMode.Private, candidate.ServerGroups.ToArray(), candidate.ChannelGroup);
            var context = new ExecutionInformation(injector);
            context.AddModule(caller);
            context.AddModule<InvokerData>(caller);
            var policy = new CallerInfo(false) { CommandComplexityMax = config.Commands.CommandComplexity.Value };
            context.AddModule(policy);
            var allowed = await rights.GetRightsSubset(context, PairRights);
            if (listener == null || !allowed.Contains(PairRights[0]) || !SameChannel(candidate.Id, identity) ||
                client.Book.Clients[candidate.Id].Channel != channel)
                return new { error = "different_channel" };
            if (action == "presence")
                return new { ok = true, value = channelText, controls = allowed.Contains(PairRights[1]) };

            try
            {
                var args = root.GetProperty("args").EnumerateArray().Select(item => item.GetString() ?? "").ToArray();
                bool read = action == "ts6panel.state" || action == "yun.list" || action == "yun.panelqueue" || action == "bili.queue"
                    || (action == "volume" && args.Length == 0);
                if (!read && !allowed.Contains(PairRights[1]))
                    return new { error = "read_only" };
                var value = await ExecutePanelCommand(action, args, caller);
                return new { ok = true, value };
            }
            catch (ArgumentException) { return new { error = "invalid" }; }
            catch (Exception error)
            {
                Log.Debug("MusicPanel TS6 local operation failed: {0}", error.GetType().Name);
                return new { error = "robot" };
            }
        }

        private async Task<object?> ExecutePanelCommand(string? action, string[] args, ClientCall caller)
        {
            bool queueEdit = action == "yun.paneledit";
            if (args.Length > (queueEdit ? 3 : 2)
                || args.Any(item => item.Length > 380 || item.Any(char.IsControl)))
                throw new ArgumentException();
            if (action == "ts6panel.state" && args.Length == 0)
                return State();
            if (action == "ts6panel.seek" && args.Length == 2 && ParseNumber(args[1], 86400, out int second))
                return await Seek(args[0], second);
            if (action == "ts6panel.pause" && args.Length == 2 && bool.TryParse(args[1], out bool paused))
                return Pause(args[0], paused);
            if (action == "volume")
            {
                if (args.Length == 0)
                    return Math.Clamp((int)Math.Round(player.Volume), 0, 100);
                if (args.Length != 1 || !ParseNumber(args[0], 100, out int volume) ||
                    (volume > player.Volume && volume > config.Audio.MaxUserVolume.Value))
                    throw new ArgumentException();
                player.Volume = volume;
                return volume;
            }
            var parts = action?.Split('.');
            if (parts?.Length != 2 || (parts[0] != "yun" && parts[0] != "bili"))
                throw new ArgumentException();
            string source = parts[0], command = parts[1];
            var currentSource = MediaLink.FromTrack(Observe())?.Source;
            string? argument = args.Length == 1 ? args[0] : null;
            if (queueEdit)
            {
                if (source != currentSource || args.Length != 3 || (args[0] != "next" && args[0] != "remove")
                    || !Regex.IsMatch(args[1], @"\A[0-9a-f]{32}\z") || !Regex.IsMatch(args[2], @"\A[0-9a-f]{32}\z"))
                    throw new ArgumentException();
            }
            else if (action == "yun.panelqueue")
            {
                if (source != currentSource || argument == null || !ParseNumber(argument, int.MaxValue, out _))
                    throw new ArgumentException();
            }
            else if (command == "next" || action == "yun.list" || action == "bili.queue")
            {
                if (args.Length != 0 || source != currentSource)
                    throw new ArgumentException();
            }
            else if (command == "mode")
            {
                if (source != currentSource || argument == null ||
                    (source == "yun" ? !ParseNumber(argument, 3, out _) : argument != "seq" && argument != "random"))
                    throw new ArgumentException();
            }
            else
            {
                var link = MediaLink.Parse(source, argument);
                if (link == null || (command != "play" && !(action == "yun.add" && link.SongId != null && source == currentSource)
                    && !((action == "bili.list" || action == "bili.shuffle") && link.Collection)))
                    throw new ArgumentException();
                argument = link.Url;
            }
            var dispatcher = injector.GetModuleOrThrow<CommandManager>().RootGroup;
            if (!((dispatcher.GetCommand(source) as CommandGroup)?.GetCommand(command) is BotCommand entry))
                throw new ArgumentException();
            // Only the validated actions above can run after the live TeamSpeak policy check.
            var context = new ExecutionInformation(injector);
            context.AddModule(caller);
            context.AddModule<InvokerData>(caller);
            context.AddModule(new CallerInfo(true) {
                CommandComplexityMax = config.Commands.CommandComplexity.Value,
                // The queue command independently rechecks the panel's live control rights.
                SkipRightsChecks = queueEdit,
            });
            var commandArgs = queueEdit ? args.Select(value => (ICommand)new ResultCommand(value)).ToArray()
                : argument == null ? Array.Empty<ICommand>() : new ICommand[] { new ResultCommand(argument) };
            return await entry.Execute(context, commandArgs);
        }

        private static bool ParseNumber(string value, int maximum, out int result) =>
            int.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out result) && result <= maximum;
    }
}
