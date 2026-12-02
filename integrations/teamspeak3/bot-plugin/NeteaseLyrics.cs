using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Net.Http;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

namespace MusicSeek
{
    internal sealed class NeteaseLyrics : IDisposable
    {
        private static readonly Regex TimeTag = new Regex(@"\[([0-9]{1,3}):([0-5][0-9])(?:\.([0-9]{1,3}))?\]",
            RegexOptions.CultureInvariant);
        private static readonly Regex OffsetTag = new Regex(@"\[offset:([+-]?\d{1,7})\]", RegexOptions.IgnoreCase);
        private readonly Uri? endpoint;
        private readonly HttpClient http = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false })
        {
            Timeout = TimeSpan.FromSeconds(5),
            MaxResponseContentBufferSize = 128 * 1024
        };
        private string? cachedId;
        private Task<Line[]>? cached;
        public bool Enabled => endpoint != null;

        public NeteaseLyrics(string? apiBase)
        {
            if (Uri.TryCreate(apiBase?.TrimEnd('/') + "/", UriKind.Absolute, out var uri) &&
                (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps) &&
                string.IsNullOrEmpty(uri.UserInfo) && string.IsNullOrEmpty(uri.Query) && string.IsNullOrEmpty(uri.Fragment))
                endpoint = new Uri(uri, "lyric");
        }

        public Task<Line[]> Get(string id)
        {
            if (cachedId != id || cached == null || cached.IsFaulted || cached.IsCanceled)
            {
                cachedId = id;
                cached = Fetch(id);
            }
            return cached;
        }

        private async Task<Line[]> Fetch(string id)
        {
            if (endpoint == null)
                return Array.Empty<Line>();
            var bytes = await http.GetByteArrayAsync(new UriBuilder(endpoint) { Query = "id=" + id }.Uri);
            using var json = JsonDocument.Parse(bytes);
            return json.RootElement.TryGetProperty("lrc", out var lrc) && lrc.ValueKind == JsonValueKind.Object &&
                lrc.TryGetProperty("lyric", out var text) && text.ValueKind == JsonValueKind.String
                ? Parse(text.GetString() ?? "") : Array.Empty<Line>();
        }

        internal static Line[] Parse(string text)
        {
            var offset = OffsetTag.Match(text);
            int adjust = offset.Success && int.TryParse(offset.Groups[1].Value, out var n) ? n : 0;
            var lines = new List<Line>();
            foreach (var row in text.Split('\n'))
            {
                var times = TimeTag.Matches(row);
                if (times.Count == 0)
                    continue;
                var title = TimeTag.Replace(row, "").Trim();
                if (title.Length == 0)
                    continue;
                title = new string(title.Where(ch => !char.IsControl(ch)).Take(76).ToArray());
                foreach (var time in times.Cast<Match>())
                {
                    int minutes = int.Parse(time.Groups[1].Value, CultureInfo.InvariantCulture);
                    int seconds = int.Parse(time.Groups[2].Value, CultureInfo.InvariantCulture);
                    var fraction = time.Groups[3].Value;
                    int ms = fraction.Length == 0 ? 0 : int.Parse(fraction.PadRight(3, '0'), CultureInfo.InvariantCulture);
                    lines.Add(new Line(Math.Max(0, (minutes * 60 + seconds) * 1000 + ms + adjust), title));
                    if (lines.Count == 240)
                        break;
                }
                if (lines.Count == 240)
                    break;
            }
            return lines.OrderBy(line => line.At).ToArray();
        }

        public void Dispose() => http.Dispose();

        internal sealed class Line
        {
            public int At { get; }
            public string Text { get; }
            public Line(int at, string text) => (At, Text) = (at, text);
        }
    }
}
