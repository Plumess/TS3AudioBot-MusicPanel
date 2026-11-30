using System;
using System.Text.RegularExpressions;
using System.Web;
using TS3AudioBot.Audio;

namespace MusicSeek
{
    internal sealed class MediaLink
    {
        public const string Yun = "yun";
        public const string Bili = "bili";
        public const string BiliSourceKey = "BiliAudio.SourceUrl";
        public string Source { get; }
        public string Url { get; }
        public string? SongId { get; }
        public bool Collection { get; }

        private MediaLink(string source, string url, string? songId, bool collection)
        {
            Source = source;
            Url = url;
            SongId = songId;
            Collection = collection;
        }

        public bool Matches(MediaLink? other) => other != null && Source == other.Source && Url == other.Url;

        public static MediaLink? FromTrack(PlayInfoEventArgs? track)
        {
            if (track == null)
                return null;
            var resource = track.ResourceData;
            var bili = Parse(Bili, resource.Get(BiliSourceKey));
            return bili != null && !bili.Collection ? bili :
                Parse(Yun, resource.ResourceId) ?? Parse(Bili, resource.ResourceId);
        }

        public static MediaLink? Parse(string source, string? text)
        {
            if (text == null || text.Length > 380 || !Uri.TryCreate(text.Trim(), UriKind.Absolute, out var uri) ||
                !string.IsNullOrEmpty(uri.UserInfo) || !uri.IsDefaultPort || uri.Scheme != Uri.UriSchemeHttps)
                return null;

            if (source == Yun && uri.Host == "music.163.com")
            {
                if (uri.Fragment.StartsWith("#/", StringComparison.Ordinal) &&
                    !Uri.TryCreate("https://music.163.com" + uri.Fragment.Substring(1), UriKind.Absolute, out uri))
                    return null;
                var path = uri.AbsolutePath.TrimEnd('/');
                if (path != "/song" && path != "/playlist" && path != "/album")
                    return null;
                var id = HttpUtility.ParseQueryString(uri.Query).Get("id");
                if (id == null || !Regex.IsMatch(id, @"^[1-9][0-9]{0,19}$"))
                    return null;
                return new MediaLink(Yun, "https://music.163.com" + path + "?id=" + id,
                    path == "/song" ? id : null, path != "/song");
            }

            if (source != Bili)
                return null;
            var host = uri.IdnHost;
            var absolute = uri.AbsolutePath;
            bool main = host == "bilibili.com" || host == "www.bilibili.com";
            bool video = (main || host == "m.bilibili.com") && absolute.StartsWith("/video/", StringComparison.OrdinalIgnoreCase);
            bool shortLink = host == "b23.tv" && absolute.Length > 1;
            bool list = (main && (absolute.StartsWith("/list/", StringComparison.OrdinalIgnoreCase) ||
                absolute.StartsWith("/medialist/detail/ml", StringComparison.OrdinalIgnoreCase) ||
                absolute.StartsWith("/medialist/play/", StringComparison.OrdinalIgnoreCase))) ||
                (host == "space.bilibili.com" && Regex.IsMatch(absolute, @"^/\d+/(favlist|lists/\d+|channel/(collectiondetail|seriesdetail))/?$"));
            if (!video && !shortLink && !list)
                return null;

            var clean = new UriBuilder(uri) { Fragment = "" };
            var query = HttpUtility.ParseQueryString(clean.Query);
            foreach (var key in new[] { "vd_source", "share_source", "spm_id_from", "share_medium", "share_plat", "share_session_id", "share_tag", "timestamp" })
                query.Remove(key);
            clean.Query = query.ToString();
            return new MediaLink(Bili, clean.Uri.AbsoluteUri, null, list);
        }
    }
}
