using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using MusicSeek;
using TS3AudioBot;
using TS3AudioBot.Audio;
using TS3AudioBot.CommandSystem;
using TS3AudioBot.Config;
using TS3AudioBot.Dependency;
using TS3AudioBot.Plugins;
using TS3AudioBot.Rights;
using TS3AudioBot.Sessions;
using TSLib;
using TSLib.Full;
using TSLib.Messages;

namespace MusicPanel.Ts6
{
    public sealed partial class MusicPanelGateway : IBotPlugin
    {
        private readonly Player player;
        private readonly PlayManager playback;
        private readonly TsFullClient client;
        private readonly Ts3Client botClient;
        private readonly RightsManager rights;
        private readonly BotInjector injector;
        private readonly ConfBot config;
        private readonly Dictionary<ClientId, long> joins = new Dictionary<ClientId, long>();
        private static readonly string[] PairRights = { "cmd.ts6panel.join", "cmd.ts6panel.control" };
        private static readonly Regex PairRequest = new Regex(@"\Amp6 join ([0-9a-f]{32})\z");
        private static readonly Regex UidFormat = new Regex(@"\A[A-Za-z0-9+/]{27}=\z");
        private static readonly NLog.Logger Log = NLog.LogManager.GetCurrentClassLogger();
        private byte[]? pairSecret;
        private string pairServer = "";
        private PlayInfoEventArgs? current;
        private string track = "";

        public MusicPanelGateway(Player player, PlayManager playback, TsFullClient client, Ts3Client botClient,
            RightsManager rights, BotInjector injector, ConfBot config)
        {
            this.player = player;
            this.playback = playback;
            this.client = client;
            this.botClient = botClient;
            this.rights = rights;
            this.injector = injector;
            this.config = config;
        }

        public void Initialize()
        {
            string? name = config.Name;
            if (string.IsNullOrEmpty(name) || name == "." || name == ".." || Path.GetFileName(name) != name)
                return;
            string keyFile = Path.Combine("bots", name, "musicpanel-ts6-pair.key");
            try
            {
                if (!File.Exists(keyFile))
                    return;
                string[] fields = File.ReadAllText(keyFile).Trim().Split(' ');
                if (fields.Length != 2 || !UidFormat.IsMatch(fields[0]) || !Regex.IsMatch(fields[1], @"\A[0-9a-f]{64}\z"))
                    throw new FormatException();
                pairServer = fields[0];
                pairSecret = Encoding.ASCII.GetBytes(fields[1]);
                botClient.OnMessageReceived += Pair;
                var socketPath = Path.Combine("bots", name, ".musicpanel-socket", "panel.sock");
                if (Directory.Exists(Path.GetDirectoryName(socketPath)))
                    StartSocket(socketPath);
                Log.Debug("MusicPanel TS6 automatic pairing enabled");
            }
            catch (Exception error) when (error is IOException || error is UnauthorizedAccessException || error is FormatException)
            {
                Log.Warn("MusicPanel TS6 automatic pairing key could not be loaded");
            }
        }

        public void Dispose()
        {
            botClient.OnMessageReceived -= Pair;
            StopSocket();
            pairSecret = null;
            joins.Clear();
        }

        private bool SameChannel(ClientId id, Uid uid)
        {
            var clients = client.Book.Clients;
            return client.Connected && clients.TryGetValue(client.ClientId, out var own) &&
                clients.TryGetValue(id, out var peer) && peer.Uid == uid && peer.Channel == own.Channel;
        }

        private async Task Pair(object? sender, TextMessage message)
        {
            var secret = pairSecret;
            if (secret == null || message.Target != TextMessageTargetMode.Private ||
                (message.TargetClientId.HasValue && message.TargetClientId.Value != client.ClientId) ||
                message.InvokerId == ClientId.Null || message.InvokerId == client.ClientId ||
                !(message.InvokerUid is Uid uid) || !UidFormat.IsMatch(uid.Value) ||
                message.Message == null || message.Message.Length != 41)
                return;
            var match = PairRequest.Match(message.Message);
            var id = message.InvokerId;
            if (!match.Success || !SameChannel(id, uid))
                return;
            long now = Environment.TickCount64;
            if (joins.TryGetValue(id, out long previous) && now - previous < 3000)
                return;
            if (joins.Count >= 256)
            {
                foreach (var stale in joins.Where(x => now - x.Value >= 3000).Select(x => x.Key).ToArray())
                    joins.Remove(stale);
                if (joins.Count >= 256)
                    return;
            }
            joins[id] = now;
            try
            {
                var peer = client.Book.Clients[id];
                var channel = peer.Channel;
                var caller = new ClientCall(uid, string.Empty, peer.DatabaseId, channel, id,
                    peer.Name, TextMessageTargetMode.Private, peer.ServerGroups.ToArray(), peer.ChannelGroup);
                var request = new ExecutionInformation(injector);
                request.AddModule(caller);
                request.AddModule<InvokerData>(caller);
                request.AddModule(new CallerInfo(false) { CommandComplexityMax = config.Commands.CommandComplexity.Value });
                var allowed = await rights.GetRightsSubset(request, PairRights);
                string? botUid = client.Identity?.ClientUid.Value;
                if (!allowed.Contains(PairRights[0]) || secret != pairSecret || !SameChannel(id, uid) ||
                    client.Book.Clients[id].Channel != channel || botUid == null || !UidFormat.IsMatch(botUid))
                    return;
                string nonce = match.Groups[1].Value;
                string scope = allowed.Contains(PairRights[1]) ? "1" : "0";
                string proof = FormattableString.Invariant($"{nonce}.{uid.Value}.{botUid}.{pairServer}.{channel.Value}.{DateTimeOffset.UtcNow.ToUnixTimeSeconds()}.{scope}");
                using var mac = new HMACSHA256(secret);
                string signature = BitConverter.ToString(mac.ComputeHash(Encoding.ASCII.GetBytes("mp6-pair\n" + proof)))
                    .Replace("-", "").ToLowerInvariant();
                await botClient.SendMessage("mp6 proof " + proof + "." + signature, id);
            }
            catch (Exception)
            {
                Log.Warn("MusicPanel TS6 could not complete a private pairing handshake");
            }
        }

        private PlayInfoEventArgs? Observe()
        {
            var next = playback.CurrentPlayData;
            if (!ReferenceEquals(current, next))
            {
                current = next;
                track = next == null ? "" : Guid.NewGuid().ToString("N");
            }
            return current;
        }

        private string State()
        {
            var now = Observe();
            var botUid = client.Connected ? client.Identity?.ClientUid.Value : null;
            if (now == null) return JsonSerializer.Serialize(new { botUid });
            var media = MediaLink.FromTrack(now);
            return JsonSerializer.Serialize(new
            {
                track,
                botUid,
                title = now.ResourceData.ResourceTitle,
                source = media?.Source ?? "",
                link = media?.PublicUrl() ?? "",
                cover = media?.CoverFor(now),
                songId = media?.SongId,
                position = (int)Math.Max(0, player.Position?.TotalMilliseconds ?? 0),
                duration = (int)Math.Max(0, (player.Length ?? now.PlayResource.SongInfo?.Length)?.TotalMilliseconds ?? 0),
                paused = player.Paused,
                volume = Math.Clamp((int)Math.Round(player.Volume), 0, 100)
            });
        }

        private string Pause(string expected, bool paused)
        {
            if (Observe() == null || track != expected)
                return "changed";
            player.Paused = paused;
            return State();
        }

        private async Task<string> Seek(string expected, int second)
        {
            if (Observe() == null || track != expected)
                return "changed";
            if (second < 0 || player.Length == null || second >= player.Length.Value.TotalSeconds)
                return "range";
            await MainCommands.CommandSeek(player, TimeSpan.FromSeconds(second));
            Observe();
            return track == expected ? State() : "changed";
        }
    }
}
