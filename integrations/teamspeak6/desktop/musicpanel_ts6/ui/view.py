"""Shared TS6 player controls and live gateway state."""

from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import base64
from bisect import bisect_right
import re

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango
from musicpanel_protocol import BotError
from musicpanel_protocol.media import link_hint
from ..gateway_client import QueueChanged
from ..windowing.layout import FLOAT_MAX, FLOAT_MIN, FLOAT_WIDTH, PLAYER_TITLE


SOURCES = {"yun": "网易云音乐", "bili": "哔哩哔哩"}
MODES = {
    "yun": ("顺序播放", "顺序循环", "随机播放", "随机循环"),
    "bili": ("顺序播放", "随机播放"),
}
QUEUE_VISIBLE_ROWS = 6
QUEUE_ROW_HEIGHT = 24
STYLE = b"""
window.music-panel { background: #ebebeb; color: #222c38; border: 1px solid #b8bec8; }
.music-panel.player { font-size: 14px; }
.music-panel .header { font-size: 16px; font-weight: 700; }
.music-panel .meta { color: #435b74; font-size: 13px; }
.music-panel.player .meta { font-weight: 500; }
.music-panel .track { font-size: 21px; font-weight: 700; }
.music-panel .panel-chrome {
    min-height: 41px; padding: 3px 12px; border: 0; border-radius: 0;
    background: #ebebeb; color: #222c38; box-shadow: inset 0 -1px #cbd2de;
}
.music-panel.player .panel-chrome, .music-panel.player button, .music-panel.player entry {
    background-image: none; transition: none;
}
.music-panel .avatar { background: #cad8e8; border-radius: 7px; color: #2e5074; }
.music-panel .cover { background: #d4deec; border-radius: 7px; }
.music-panel .cover.bili { background: #d8e9f0; }
.music-panel .selection { background: #d5d9e3; border-radius: 7px; padding: 2px; }
.music-panel .alt-surface { background: #f4f4f4; border-radius: 7px; }
.music-panel .subhead { font-size: 15px; font-weight: 700; }
.music-panel separator { background: #cfd4dc; min-height: 1px; }
.music-panel button { min-height: 24px; padding: 2px 7px; color: #273f58;
    background: #f3f4f6; border: 1px solid #cbd2dd; border-radius: 6px; box-shadow: none; }
.music-panel button:hover { background: #dce5f1; }
.music-panel button.primary, .music-panel button:checked {
    background: #a9bee1; border-color: #99b0d5; color: #163d65; }
.music-panel button:disabled { color: #748297; background: #eaedf1; border-color: #d8dde5; }
.music-panel button.flat { background: transparent; border-color: transparent; }
.music-panel button.flat:hover { background: #d9e1ed; }
.music-panel.player button { min-height: 28px; padding: 3px 8px; font-weight: 500; }
.music-panel.player button.primary, .music-panel.player .selection button { font-weight: 600; }
.music-panel.player combobox button {
    border-width: 2px; padding: 2px 11px; border-radius: 22px;
}
.music-panel .selection button { padding: 1px 5px; min-height: 22px; }
.music-panel entry { min-height: 24px; padding: 2px 6px; background: #f8f9fa;
    color: #263646; border: 1px solid #cbd2dd; border-radius: 6px; }
.music-panel.player entry { min-height: 30px; padding: 2px 8px;
    border-width: 2px; border-color: #b8c3d3; }
.music-panel.player entry:focus { border-color: #5479ae; }
.music-panel scale { padding: 4px 3px; }
.music-panel scale trough { min-height: 5px; border-radius: 4px; background: #c5ceda; border: none; }
.music-panel scale highlight { background: #5479ae; }
.music-panel scale slider { min-width: 13px; min-height: 13px; margin: -5px;
    background: #eaf1fa; border: 1px solid #5479ae; box-shadow: none; }

window.music-panel.panel-dark { background: #222a3c; color: #edf5ff; border-color: #46546e; }
.music-panel.panel-dark .panel-chrome {
    background: #131b2d; color: #edf5ff; box-shadow: inset 0 -1px #364258;
}
.music-panel.panel-dark .meta { color: #bacce2; }
.music-panel.panel-dark .avatar, .music-panel.panel-dark .cover {
    background: #2c354a; color: #c7e8ff; }
.music-panel.panel-dark .cover.bili { background: #253e50; color: #c7e8ff; }
.music-panel.panel-dark .selection { background: #121a2c; }
.music-panel.panel-dark .alt-surface { background: #171f31; }
.music-panel.panel-dark separator { background: #333e54; }
.music-panel.panel-dark button { background: #2b3346; color: #dbe9f8; border-color: #414f67; }
.music-panel.panel-dark button:hover { background: #35435d; border-color: #627694; }
.music-panel.panel-dark button.primary, .music-panel.panel-dark button.primary:checked {
    background: #0861d8; border-color: #277ce8; color: #fff; }
.music-panel.panel-dark button.primary:hover { background: #146be1; }
.music-panel.panel-dark button:checked {
    background: #2c435f; border-color: #526f91; color: #c7e8ff; }
.music-panel.panel-dark button:disabled { color: #9eafc8; background: #252e41; border-color: #3a465c; }
.music-panel.panel-dark button.flat { background: transparent; border-color: transparent; }
.music-panel.panel-dark button.flat:hover { background: #2c354a; }
.music-panel.panel-dark entry { background: #121a2c; color: #edf5ff; border-color: #4e607b; }
.music-panel.panel-dark entry placeholder { color: #a8bbd3; }
.music-panel.panel-dark entry selection { background: #335781; color: #fff; }
.music-panel.panel-dark entry:focus, .music-panel.panel-dark button:focus { border-color: #85aeeb; }
.music-panel.panel-dark scale trough { background: #46546e; }
.music-panel.panel-dark scale highlight { background: #75a9ec; }
.music-panel.panel-dark scale slider { background: #c7e8ff; border-color: #6e9fda; }
.music-panel.panel-dark scale:disabled slider { background: #9eafc8; border-color: #596884; }

.music-panel.player button { border-radius: 8px; }
.music-panel.player .panel-chrome button, .music-panel.player button.transport {
    min-width: 20px; min-height: 20px; padding: 8px;
    border-radius: 22px;
}
.music-panel.player button.transport.secondary-transport { border-width: 2px; padding: 7px; }
.music-panel.player button.primary { border-radius: 24px; }
.music-panel.player button.request-action {
    min-height: 30px; padding-left: 12px; padding-right: 12px; border-radius: 22px;
}
.music-panel.player button.queue-edit {
    min-height: 16px; min-width: 16px; padding: 1px 3px;
}
.music-panel.player button.primary:not(:disabled) {
    background-image: linear-gradient(to right, #88a2fa, #658bda);
    color: #10284c; border-color: transparent;
}
.music-panel.player button.primary:hover:not(:disabled) {
    background-image: linear-gradient(to right, #9eb0fb, #7594e4);
}
.music-panel.player.panel-dark button.primary:not(:disabled) {
    background: #0061e5; color: #fff; border-color: transparent;
}
.music-panel.player .selection {
    background: #e0e3eb; border-radius: 22px; padding: 0 3px;
    box-shadow: none;
}
.music-panel.player .selection button {
    min-height: 24px; padding: 2px 7px; border-radius: 18px;
    background: transparent; border-color: transparent;
}
.music-panel.player .selection button:checked {
    background: #f6f7f9; color: #223e60; border-color: #a9b6ce;
}
.music-panel.player .selection button:hover:not(:checked) { background: #d3d9e5; }
.music-panel.player.panel-dark .selection { background: #151d2f; box-shadow: none; }
.music-panel.player.panel-dark .selection button:checked {
    background: #344765; color: #e1edff; border-color: #5b7397;
}
.music-panel.player.panel-dark .selection button:hover:not(:checked) { background: #29364e; }
.music-panel.player entry { border-radius: 22px; padding-left: 12px; padding-right: 12px; }
.music-panel.player .connection-title { font-size: 16px; font-weight: 700; }
.music-panel.player popover { background-color: #f2f3f6; border-color: #bec7d7; }
.music-panel.player.panel-dark popover { background-color: #222a3c; border-color: #46546e; }
"""

MARKS = {
    "yun": ('#c03e4f', '<path d="M12 11c-4-3-6 3-2 5 5 3 9-2 6-7C13 4 4 6 3 13c-1 9 15 11 18 0 1-4-2-7-5-8V2l5 2"/>'),
    "bili": ('#147b9e', '<rect x="3" y="8" width="18" height="13" rx="3"/><path d="m7 3 4 4m6-4-4 4m-6 7 2-1m6 0 2 1"/>'),
}


@dataclass(frozen=True)
class Track:
    source: str
    title: str
    duration: int


IDLE = Track("", "暂无播放", 0)


def label(text="", style=None, align=0):
    widget = Gtk.Label(label=text, xalign=align)
    if style:
        widget.get_style_context().add_class(style)
    return widget


def icon(name, size=18):
    image = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.MENU)
    image.set_pixel_size(size)
    return image


def badge(source, size, dark=False):
    color, paths = MARKS[source]
    if dark:
        color = "#ff8899" if source == "yun" else "#77d3ed"
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24">'
        f'<g fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f'{paths}</g></svg>'
    )
    return svg_icon(svg)


def svg_icon(svg):
    loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
    loader.write(svg.encode())
    loader.close()
    return Gtk.Image.new_from_pixbuf(loader.get_pixbuf())


def settings_mark(size, dark):
    color = "#dbe9f8" if dark else "#405a73"
    return svg_icon(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24">'
        f'<path fill="{color}" fill-rule="evenodd" d="M10 2h4l.7 2.8 1.5.8 2.8-.7 2 3.5-2 2.1v1.8l2 2.2'
        ' -2 3.5-2.8-.7-1.5.9L14 21h-4l-.7-2.8-1.5-.9-2.8.7-2-3.5 2-2.2v-1.8L3 8.4l2-3.5 2.8.7'
        ' 1.5-.8L10 2ZM12 8a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Z"/></svg>')


def tool(name, title, toggle=False):
    widget = Gtk.ToggleButton() if toggle else Gtk.Button()
    widget.set_image(icon(name))
    widget.set_tooltip_text(title)
    widget.get_accessible().set_name(title)
    widget.set_size_request(32, 30)
    return widget


def action(name, title):
    widget = Gtk.Button(label=title)
    widget.set_image(icon(name))
    widget.set_always_show_image(True)
    widget.set_tooltip_text(title)
    return widget


def slider(limit, title):
    widget = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, limit, 1)
    widget.set_draw_value(False)
    widget.get_accessible().set_name(title)
    return widget


class PlayerView(Gtk.Box):
    def __init__(self, backend):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=7, margin=12)
        self.backend = backend
        self.dark = False
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="musicpanel")
        self.media_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="track-details")
        self.media_pending = False
        self.media_loaded = set()
        self.media_retry_at = 0
        self.cover_image = None
        self.live_lyrics = ()
        self.lyric_times = ()
        self.pending = False
        self.closed = False
        self.action_pending = False
        self.transient_result = False
        self.deferred = None
        self.live_state = {}
        self.live_generation = None
        self.display_generation = None
        self.live_queue = None
        self.queue_revision = None
        self.queue_pending = False
        self.queue_titles = []
        self.queue_ids = []
        self.queue_rows = []
        self.queue_visible_rows = QUEUE_VISIBLE_ROWS
        self.drag_key = None
        self.track = IDLE
        self.selected_source = "yun"
        self.drafts = dict.fromkeys(SOURCES, "")
        self.paused = False
        self.seeking = False
        self.updating_source = self.updating_mode = False
        self.layout = None
        self.density = 1.0


        playing = self.playing = Gtk.Box(spacing=12)
        self.cover = Gtk.Box()
        self.cover.get_style_context().add_class("cover")
        self.cover.set_size_request(52, 52)
        playing.pack_start(self.cover, False, False, 0)
        text = self.track_info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                                        valign=Gtk.Align.CENTER)
        self.status = label(style="meta")
        self.title = label(style="track")
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        self.title.set_max_width_chars(25)
        text.pack_start(self.status, False, False, 0)
        text.pack_start(self.title, False, False, 0)
        playing.pack_start(text, True, True, 0)
        self.pack_start(playing, False, False, 0)
        self.progress = slider(max(1, self.track.duration), "播放进度")
        self.timeline = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.timeline.pack_start(self.progress, False, False, 0)
        times = Gtk.Box()
        self.elapsed = label(style="meta")
        self.duration = label(style="meta", align=1)
        times.pack_start(self.elapsed, True, True, 0)
        times.pack_end(self.duration, True, True, 0)
        self.timeline.pack_start(times, False, False, 0)
        self.pack_start(self.timeline, False, False, 0)

        controls = self.controls = Gtk.Box(spacing=8)
        transport = self.transport = Gtk.Box(spacing=5)
        self.previous = tool("media-skip-backward-symbolic", "上一首")
        self.pause = tool("media-playback-pause-symbolic", "暂停")
        self.pause.get_style_context().add_class("primary")
        self.next = tool("media-skip-forward-symbolic", "下一首")
        self.lyrics_button = tool("media-view-subtitles-symbolic", "歌词", True)
        for button in (self.previous, self.pause, self.next, self.lyrics_button):
            button.get_style_context().add_class("transport")
            if button is not self.pause:
                button.get_style_context().add_class("secondary-transport")
            transport.pack_start(button, False, False, 0)
        controls.pack_start(transport, False, False, 0)
        volume = self.volume_group = Gtk.Box(spacing=6)
        self.volume_icon = icon("audio-volume-medium-symbolic")
        volume.pack_start(self.volume_icon, False, False, 0)
        self.volume_caption = label("频道音量", "meta")
        volume.pack_start(self.volume_caption, False, False, 0)
        self.volume = slider(100, "频道音量")
        self.volume.set_size_request(48, -1)
        self.volume.set_value(50)
        self.volume.set_sensitive(False)
        volume.pack_start(self.volume, True, True, 0)
        self.volume_value = label("50%", "meta", 1)
        self.volume_value.set_width_chars(4)
        volume.pack_end(self.volume_value, False, False, 0)
        controls.pack_end(volume, False, False, 0)
        self.pack_start(controls, False, False, 0)
        self.lyrics = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.lyrics.set_border_width(7)
        self.lyrics.get_style_context().add_class("alt-surface")
        self.lyric_now = label(style="subhead", align=.5)
        self.lyric_next = label(style="meta", align=.5)
        for line in (self.lyric_now, self.lyric_next):
            line.set_ellipsize(Pango.EllipsizeMode.END)
        self.lyrics.pack_start(self.lyric_now, False, False, 0)
        self.lyrics.pack_start(self.lyric_next, False, False, 0)
        self.pack_start(self.lyrics, False, False, 0)

        self.add_rule()
        request_header = Gtk.Box(spacing=6)
        self.request_toggle = self.disclosure("点歌")
        request_header.pack_start(self.request_toggle, False, False, 0)
        self.sources = Gtk.Box(spacing=2)
        self.sources.get_style_context().add_class("selection")
        self.tabs, self.tab_labels, self.tab_icons = {}, {}, {}
        for code, title in (("yun", "云音乐"), ("bili", "哔哩哔哩")):
            button = Gtk.ToggleButton(tooltip_text=title)
            button.get_accessible().set_name(title)
            tab = Gtk.Box(spacing=3)
            self.tab_icons[code] = badge(code, 17)
            tab.pack_start(self.tab_icons[code], False, False, 0)
            self.tab_labels[code] = label(title)
            tab.pack_start(self.tab_labels[code], False, False, 0)
            button.add(tab)
            button.connect("clicked", self.choose_source, code)
            self.tabs[code] = button
            self.sources.pack_start(button, False, False, 0)
        request_header.pack_end(self.sources, False, False, 0)
        self.pack_start(request_header, False, False, 0)
        self.request = Gtk.Box(spacing=6)
        self.entry = Gtk.Entry(width_chars=3, max_width_chars=10, max_length=380)
        self.entry.get_accessible().set_name("点歌链接")
        self.request.pack_start(self.entry, True, True, 0)
        self.play = action("media-playback-start-symbolic", "播放")
        self.play.get_style_context().add_class("primary")
        self.add_next = action("list-add-symbolic", "下一首播放")
        self.shuffle = action("media-playlist-shuffle-symbolic", "随机")
        self.shuffle.set_tooltip_text("随机播单")
        for button in (self.play, self.add_next, self.shuffle):
            button.get_style_context().add_class("request-action")
            self.request.pack_start(button, False, False, 0)
        self.pack_start(self.request, False, False, 0)
        self.result = label(style="meta")
        self.result.set_ellipsize(Pango.EllipsizeMode.END)
        self.pack_start(self.result, False, False, 0)

        self.add_rule()
        self.queue_toggle = self.disclosure("接下来")
        self.pack_start(self.queue_toggle, False, False, 0)
        self.queue_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        mode_row = Gtk.Box(spacing=6)
        self.count = label(style="meta")
        self.count.set_ellipsize(Pango.EllipsizeMode.END)
        mode_row.pack_start(self.count, True, True, 0)
        mode_row.pack_end(combo := Gtk.ComboBoxText(), False, False, 0)
        combo.get_accessible().set_name("播放模式")
        self.mode = combo
        self.mode_caption = label("播放模式", "meta")
        mode_row.pack_end(self.mode_caption, False, False, 0)
        self.queue_body.pack_start(mode_row, False, False, 0)
        self.queue_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.queue_more = Gtk.Button(label="加载更多")
        self.queue_more.get_style_context().add_class("flat")
        self.queue_more.set_no_show_all(True)
        self.queue_more.connect("clicked", lambda _: self.request_queue_page())
        self.queue_list.pack_end(self.queue_more, False, False, 0)
        self.queue_scroll = Gtk.ScrolledWindow()
        self.queue_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.queue_scroll.get_accessible().set_name("待播曲目")
        self.queue_scroll.add(self.queue_list)
        self.queue_scroll.get_vadjustment().connect("value-changed", self.scroll_queue)
        self.queue_body.pack_start(self.queue_scroll, False, False, 0)
        self.pack_start(self.queue_body, False, False, 0)

        self.progress.connect("value-changed", self.update_time)
        self.progress.connect("button-press-event", self.drag_start)
        self.progress.connect("button-release-event", self.drag_end)
        self.volume.connect("value-changed", lambda scale: self.volume_value.set_text(f"{int(scale.get_value())}%"))
        self.volume.connect("button-release-event", self.release_volume)
        self.previous.connect("clicked", self.go_previous)
        self.next.connect("clicked", lambda _: self.go_next())
        self.pause.connect("clicked", self.toggle_play)
        self.lyrics_button.connect("toggled", self.toggle_lyrics)
        self.request_toggle.connect("toggled", self.toggle_request)
        self.queue_toggle.connect("toggled", self.toggle_queue)
        self.entry.connect("changed", self.update_entry)
        self.entry.connect("activate", lambda _: self.submit("play"))
        self.play.connect("clicked", lambda _: self.submit("play"))
        self.add_next.connect("clicked", lambda _: self.submit("add"))
        self.shuffle.connect("clicked", lambda _: self.submit("shuffle"))
        self.mode.connect("changed", self.change_mode)
        self.show_all()
        self.request_toggle.set_active(True)
        self.result.hide()
        self.render_source()
        self.render_track()
        self.timer = GLib.timeout_add_seconds(1, self.tick)
        self.connect("destroy", self.dispose)

    def dispose(self, _widget):
        self.closed = True
        GLib.source_remove(self.timer)
        for worker in (self.worker, self.media_worker):
            if worker:
                worker.shutdown(wait=False, cancel_futures=True)

    def request_live(self, work=None, feedback=None):
        if not self.backend.allowed():
            return
        generation = getattr(self.backend, "generation", 0)
        if work and (self.live_generation != generation or not self.live_state.get("control", False)):
            return
        if self.pending:
            if work and not self.action_pending:
                self.deferred = work, feedback, generation
            return
        scope = getattr(self.backend, "scope", nullcontext)()
        self.pending = True
        self.action_pending = bool(work)
        query = self.queue_toggle.get_active()
        if work:
            self.show_result("正在等待机器人…")

        def run():
            with scope:
                if work:
                    work()
                return self.backend.state(query)

        def done(future):
            if self.closed:
                return GLib.SOURCE_REMOVE
            self.pending = False
            self.action_pending = False
            current = getattr(self.backend, "generation", 0)
            if self.deferred:
                (queued, note, queued_generation), self.deferred = self.deferred, None
                if queued_generation == current:
                    self.request_live(queued, note)
                    return GLib.SOURCE_REMOVE
            if generation != current:
                self.result.hide()
                return GLib.SOURCE_REMOVE
            try:
                sample = future.result()
            except QueueChanged as err:
                self.show_result(str(err))
                self.request_live()
            except BotError as err:
                self.show_result(str(err), transient=not work)
            except (OSError, ValueError, TypeError, KeyError):
                self.show_result("机器人没有返回有效响应", transient=not work)
            else:
                self.live_generation = generation
                self.apply_live(sample)
                if self.transient_result:
                    self.transient_result = False
                    self.result.hide()
                if work:
                    if feedback:
                        self.show_result(feedback)
                    else:
                        self.result.hide()
            return GLib.SOURCE_REMOVE

        self.worker.submit(run).add_done_callback(lambda future: GLib.idle_add(done, future))

    def show_result(self, text, transient=False):
        self.transient_result = transient
        self.result.set_text(text)
        self.result.set_tooltip_text(text)
        self.result.show()

    def apply_live(self, sample):
        old = self.track
        source = sample.get("source", "")
        changed = self.live_state.get("key") != sample.get("key")
        controls_changed = self.live_state.get("control") != sample.get("control")
        self.live_state = sample
        if changed:
            self.cover_image = None
            self.live_lyrics = self.lyric_times = ()
            self.media_loaded.clear()
            self.media_retry_at = 0
        self.track = Track(source, sample["title"], sample["duration"]) if sample.get("key") else IDLE
        self.paused = sample.get("paused", False)
        if changed:
            self.drag_key = None
            self.seeking = False
        if not self.seeking:
            self.progress.set_range(0, max(1, self.track.duration))
            self.progress.set_value(sample.get("position", 0))
        if sample.get("volume") is not None and not self.volume.has_grab():
            self.volume.set_value(sample["volume"])
        if changed or old != self.track:
            self.render_track()
        else:
            self.render_paused()
            self.update_time()
        if "queue" in sample or old.source != source:
            new_queue = sample.get("queue")
            revision = sample.get("queue_revision") if new_queue else None
            head = list(new_queue[1]) if new_queue else []
            ids = sample.get("queue_ids") if revision else None
            ids = ids if isinstance(ids, list) and len(ids) == len(head) else [None] * len(head)
            if (old.source != source or revision != self.queue_revision or new_queue != self.live_queue
                    or ids != self.queue_ids[:len(head)]):
                if revision is not None and revision == self.queue_revision and old.source == source:
                    self.queue_titles[:len(head)] = head
                    self.queue_ids[:len(head)] = ids
                else:
                    self.queue_titles = head
                    self.queue_ids = list(ids)
                    self.queue_scroll.get_vadjustment().set_value(0)
                    if not self.queue_pending:
                        self.queue_more.set_label("加载更多")
                self.live_queue = new_queue
                self.queue_revision = revision
                self.render_queue()
        writable = bool(sample.get("control"))
        self.progress.set_sensitive(writable and bool(sample.get("key") and self.track.duration > 0))
        self.pause.set_sensitive(writable and bool(sample.get("key")))
        self.previous.set_sensitive(writable and bool(sample.get("previous")))
        self.next.set_sensitive(writable and source in SOURCES and (self.live_queue is None or self.live_queue[2] != 0))
        self.volume.set_sensitive(writable)
        self.mode.set_sensitive(writable and bool(self.live_queue and self.live_queue[0] >= 0))
        if controls_changed:
            self.update_queue_editors()
        self.render_source()
        self.request_media()
        self.fill_queue_viewport()

    def toggle_lyrics(self, _button):
        self.update_lyrics()
        self.request_media()

    def request_media(self):
        if self.media_pending or GLib.get_monotonic_time() < self.media_retry_at:
            return
        generation = getattr(self.backend, "generation", 0)
        if self.live_generation != generation:
            return
        key = self.live_state.get("key")
        cover = self.live_state.get("cover_available", False) and "cover" not in self.media_loaded
        lyrics = (self.lyrics_button.get_active() and self.live_state.get("lyrics_available", False)
                  and "lyrics" not in self.media_loaded)
        if not key or not (cover or lyrics):
            return
        self.media_pending = True

        def done(future):
            if self.closed:
                return GLib.SOURCE_REMOVE
            self.media_pending = False
            if generation != getattr(self.backend, "generation", 0) or self.live_state.get("key") != key:
                self.request_media()
                return GLib.SOURCE_REMOVE
            try:
                data = future.result()
            except BotError:
                self.media_retry_at = GLib.get_monotonic_time() + 2_000_000
                return GLib.SOURCE_REMOVE
            if data.get("key") == key:
                if cover:
                    self.media_loaded.add("cover")
                    self.cover_image = self.decode_cover(data.get("cover"))
                    self.render_cover()
                if lyrics:
                    self.media_loaded.add("lyrics")
                    self.live_lyrics = tuple((ms, line) for ms, line in data.get("lyrics", ()))
                    self.lyric_times = tuple(item[0] for item in self.live_lyrics)
                    self.update_lyrics()
            return GLib.SOURCE_REMOVE

        scope = getattr(self.backend, "scope", nullcontext)()

        def fetch():
            with scope:
                return self.backend.details(key, cover, lyrics)

        job = self.media_worker.submit(fetch)
        job.add_done_callback(lambda future: GLib.idle_add(done, future))

    @staticmethod
    def decode_cover(cover):
        if not isinstance(cover, dict) or cover.get("type") not in ("png", "jpeg"):
            return None
        try:
            data = base64.b64decode(cover["data"], validate=True)
            if len(data) > 192 * 1024:
                return None
            loader = GdkPixbuf.PixbufLoader.new_with_type(cover["type"])
            loader.connect("size-prepared", lambda obj, *_: obj.set_size(42, 42))
            loader.write(data)
            loader.close()
            return loader.get_pixbuf()
        except (GLib.Error, KeyError, ValueError, TypeError):
            return None

    def add_rule(self):
        self.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 0)

    @staticmethod
    def disclosure(title):
        button = Gtk.ToggleButton()
        button.get_style_context().add_class("flat")
        button.get_accessible().set_name(title)
        row = Gtk.Box(spacing=6)
        button.heading = label(title, "subhead")
        button.chevron = icon("pan-end-symbolic")
        row.pack_start(button.heading, True, True, 0)
        row.pack_end(button.chevron, False, False, 0)
        button.add(row)
        button.connect("toggled", lambda w: w.chevron.set_from_icon_name(
            "pan-down-symbolic" if w.get_active() else "pan-end-symbolic", Gtk.IconSize.MENU))
        return button

    def adapt(self, width):
        width /= self.density
        compact, wide = width < 418, width >= 540
        narrow = width < 375
        if self.layout == (compact, wide, narrow):
            return
        self.layout = compact, wide, narrow
        inset = self.px(22 if wide else 15)
        self.set_margin_start(inset)
        self.set_margin_end(inset)
        self.volume.set_size_request(self.px(108 if wide else 66), -1)
        self.volume_caption.set_visible(not compact)
        self.volume_icon.set_tooltip_text("频道音量")
        for text in self.tab_labels.values():
            text.set_visible(not compact)
        self.mode_caption.set_visible(not compact)
        for button, text in ((self.play, "播放"), (self.add_next, "下一首播放"), (self.shuffle, "随机")):
            button.set_label("" if narrow else text)
            button.get_accessible().set_name(text)

    def px(self, size):
        return round(size * self.density)

    def fit_queue(self, height):
        if self.closed:
            return
        extra = max(0, height - self.px(FLOAT_MIN[1]))
        self.queue_visible_rows = QUEUE_VISIBLE_ROWS + extra // self.px(QUEUE_ROW_HEIGHT)
        self.size_queue_viewport()
        self.fill_queue_viewport()

    def size_queue_viewport(self):
        rows = min(self.queue_visible_rows, len(self.queue_titles) + int(self.has_more_queue()))
        self.queue_scroll.set_size_request(-1, rows * self.px(QUEUE_ROW_HEIGHT))

    def fill_queue_viewport(self):
        if len(self.queue_titles) < self.queue_visible_rows and self.queue_more.get_label() == "加载更多":
            self.request_queue_page()

    def set_density(self, density, width):
        self.density = density
        self.layout = None
        for box, spacing in ((self, 8), (self.playing, 12), (self.track_info, 3), (self.timeline, 4),
                             (self.controls, 8), (self.transport, 5), (self.volume_group, 6),
                             (self.request, 6), (self.queue_body, 6)):
            box.set_spacing(self.px(spacing))
        self.set_margin_top(self.px(15))
        self.set_margin_bottom(self.px(16))
        self.cover.set_size_request(self.px(52), self.px(52))
        self.fit_queue(self.get_toplevel().get_allocated_height())
        for row in self.queue_rows:
            row.set_size_request(-1, self.px(QUEUE_ROW_HEIGHT))
            row.editor.get_image().set_pixel_size(self.px(15))
        self.lyrics.set_border_width(self.px(9))
        for button in (*self.transport.get_children(), self.play, self.add_next, self.shuffle):
            button.get_image().set_pixel_size(self.px(18))
        for image in (self.volume_icon, self.request_toggle.chevron, self.queue_toggle.chevron):
            image.set_pixel_size(self.px(18))
        self.adapt(width)
        self.refresh_marks()

    def set_dark(self, dark):
        if self.dark == dark:
            return
        self.dark = dark
        self.refresh_marks()

    def refresh_marks(self):
        for source, mark in self.tab_icons.items():
            mark.set_from_pixbuf(badge(source, self.px(17), self.dark).get_pixbuf())
        if hasattr(self, "settings_icon"):
            self.settings_icon.set_from_pixbuf(settings_mark(self.px(20), self.dark).get_pixbuf())
        self.render_cover()

    def toggle_request(self, button):
        self.sources.set_visible(button.get_active())
        self.request.set_visible(button.get_active())
        if not button.get_active():
            self.result.hide()

    def choose_source(self, _button, source):
        if self.updating_source:
            return
        self.drafts[self.selected_source] = self.entry.get_text()
        self.selected_source = source
        self.updating_source = True
        self.entry.set_text(self.drafts[source])
        self.updating_source = False
        self.render_source()

    def update_entry(self, entry):
        if self.updating_source:
            return
        hint = link_hint(entry.get_text())
        if hint:
            self.selected_source = hint[0]
        self.drafts[self.selected_source] = entry.get_text()
        self.result.hide()
        self.render_source()

    def render_source(self):
        self.updating_source = True
        for source, tab in self.tabs.items():
            tab.set_active(source == self.selected_source)
        self.updating_source = False
        title = "网易云音乐链接" if self.selected_source == "yun" else "哔哩哔哩链接"
        self.entry.set_placeholder_text(title)
        hint = link_hint(self.entry.get_text())
        writable = self.live_state.get("control", False)
        self.play.set_sensitive(writable and bool(hint and hint[0] == self.selected_source))
        self.add_next.set_visible(bool(hint and hint[:2] == ("yun", "song")))
        self.add_next.set_sensitive(writable and self.track.source == "yun")
        self.shuffle.set_visible(bool(hint and hint[:2] == ("bili", "collection")))
        self.shuffle.set_sensitive(writable)

    def submit(self, command):
        hint = link_hint(self.entry.get_text())
        if not hint or hint[0] != self.selected_source:
            return
        source, kind, item_id = hint
        if command == "add" and not self.add_next.get_sensitive():
            return
        url = f"https://music.163.com/{kind}?id={item_id}" if source == "yun" else self.entry.get_text().strip()
        self.request_live(lambda: self.backend.link(source, kind, url, command),
                          "已排到下一首" if command == "add" else None)

    def render_cover(self):
        for child in self.cover.get_children():
            self.cover.remove(child)
        self.cover.get_style_context().remove_class("bili")
        if self.track.source == "bili":
            self.cover.get_style_context().add_class("bili")
        if self.cover_image is not None:
            size = self.px(52)
            mark = Gtk.Image.new_from_pixbuf(self.cover_image.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR))
        else:
            mark = (badge(self.track.source, self.px(25), self.dark) if self.track.source in SOURCES
                    else icon("audio-x-generic-symbolic", self.px(24)))
        self.cover.pack_start(mark, True, True, 0)
        mark.show()

    def render_track(self):
        self.render_cover()
        self.title.set_text(self.track.title)
        self.title.set_tooltip_text(self.track.title)
        self.lyrics_button.set_visible(bool(self.live_state.get("lyrics_available")))
        self.add_next.set_sensitive(self.track.source == "yun")
        self.progress.set_sensitive(self.track.duration > 0)
        self.pause.set_sensitive(self.track != IDLE)
        self.render_paused()
        self.render_queue()
        self.update_time()

    def render_paused(self):
        text = SOURCES.get(self.track.source, "音乐机器人")
        if self.track != IDLE:
            text += "  ·  已暂停" if self.paused else "  ·  正在播放"
        self.status.set_text(text)
        title = "继续播放" if self.paused else "暂停"
        self.pause.set_image(icon("media-playback-start-symbolic" if self.paused
                                  else "media-playback-pause-symbolic", self.px(18)))
        self.pause.set_tooltip_text(title)
        self.pause.get_accessible().set_name(title)

    def toggle_play(self, _button):
        key, desired = self.live_state.get("key"), not self.paused
        if key:
            self.request_live(lambda: self.backend.pause(key, desired))

    def go_previous(self, _button):
        self.request_live(self.backend.previous)

    def go_next(self):
        source = self.track.source
        if source in SOURCES:
            self.request_live(lambda: self.backend.command(source + ".next", timeout=65))

    def change_mode(self, combo):
        if not self.updating_mode and combo.get_active() >= 0:
            source, mode = self.track.source, combo.get_active()
            if source in SOURCES:
                self.request_live(lambda: self.backend.change_mode(source, mode))

    def toggle_queue(self, _button):
        self.render_queue()
        if self.queue_toggle.get_active():
            self.request_live()

    def render_queue(self):
        source = self.track.source
        live = self.live_queue
        self.updating_mode = True
        self.mode.remove_all()
        for mode in MODES.get(source, ()):
            self.mode.append_text(mode)
        self.mode.set_active(live[0] if live else -1)
        self.mode.set_sensitive(bool(live and live[0] >= 0 and self.live_state.get("control")))
        self.updating_mode = False
        self.queue_toggle.heading.set_text("接下来  ·  " + SOURCES[source] if source in SOURCES else "接下来")
        self.queue_body.set_visible(self.queue_toggle.get_active())
        total = live[2] if live else None
        if not live:
            summary = "尚未读取待播"
        elif total is None:
            summary = f"预览 {len(self.queue_titles)} 首" if self.queue_titles else "待播数量未知"
        else:
            summary = f"循环列表 {total} 首" if source == "yun" and live[0] in (1, 3) else f"{total} 首待播"
            if not self.queue_revision and 0 < len(self.queue_titles) < total:
                summary += f" · 预览前 {len(self.queue_titles)} 首"
        self.count.set_text(summary)
        self.count.set_tooltip_text(summary)
        self.render_queue_titles()

    def render_queue_titles(self):
        while len(self.queue_rows) > len(self.queue_titles):
            self.queue_rows.pop().destroy()
        for index, title in enumerate(self.queue_titles):
            if index == len(self.queue_rows):
                row = self.queue_row(index)
                self.queue_list.pack_start(row, False, False, 0)
                self.queue_rows.append(row)
                row.show()
            row = self.queue_rows[index]
            row.heading.set_text(f"{index + 1}.  {title}")
            row.set_tooltip_text(title)
        self.update_queue_editors()
        more = self.has_more_queue()
        self.queue_more.set_visible(more)
        self.queue_scroll.set_visible(bool(self.queue_titles) or more)
        self.size_queue_viewport()

    def queue_row(self, index):
        row = Gtk.EventBox(visible_window=False)
        row.set_size_request(-1, self.px(QUEUE_ROW_HEIGHT))
        items = Gtk.Box(spacing=self.px(4))
        row.heading = label()
        row.heading.set_ellipsize(Pango.EllipsizeMode.END)
        row.heading.set_max_width_chars(29)
        items.pack_start(row.heading, True, True, 0)
        button = row.editor = Gtk.Button(image=icon("view-more-symbolic", self.px(15)))
        button.get_style_context().add_class("flat")
        button.get_style_context().add_class("queue-edit")
        button.get_accessible().set_name("编辑待播")
        button.set_tooltip_text("编辑待播")
        button.set_no_show_all(True)
        button.set_opacity(0)
        items.pack_end(button, False, False, 0)
        row.add(items)
        row.hovered = False

        def update():
            button.set_opacity(1 if row.hovered or button.has_focus() else 0)

        def hover(_widget, event, active):
            if event.detail != Gdk.NotifyType.INFERIOR:
                row.hovered = active
                update()
            return False

        def context_menu(_widget, event):
            return event.button == 3 and self.open_queue_menu(index, button, event)

        row.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK | Gdk.EventMask.BUTTON_PRESS_MASK)
        row.connect("enter-notify-event", hover, True)
        row.connect("leave-notify-event", hover, False)
        row.connect("button-press-event", context_menu)
        button.connect("notify::has-focus", lambda *_: update())
        button.connect("clicked", lambda *_: self.open_queue_menu(index, button, Gtk.get_current_event()))
        items.show_all()
        return row

    def update_queue_editors(self):
        editable = self.track.source == "yun" and self.queue_revision and self.live_state.get("control")
        for index, row in enumerate(self.queue_rows):
            row.editor.set_visible(bool(editable and self.queue_ids[index]))

    def open_queue_menu(self, index, button, event):
        if not button.get_visible() or self.action_pending or index >= len(self.queue_ids):
            return False
        entry, revision, generation = self.queue_ids[index], self.queue_revision, self.live_generation
        menu = Gtk.Menu()
        menu.attach_to_widget(button, None)
        for action, caption in (("next", "移到下一首"), ("remove", "从列表移除")):
            item = Gtk.MenuItem(label=caption)
            item.set_sensitive(action != "next" or index != 0)
            item.connect("activate", lambda _, choice=action: self.edit_queue(choice, revision, entry, generation))
            menu.append(item)
        menu.connect("selection-done", lambda widget: widget.destroy())
        menu.show_all()
        if event and event.type == Gdk.EventType.BUTTON_PRESS and event.button == 3:
            menu.popup_at_pointer(event)
        else:
            menu.popup_at_widget(button, Gdk.Gravity.SOUTH_EAST, Gdk.Gravity.NORTH_EAST, event)
        return True

    def edit_queue(self, action, revision, entry, generation):
        if (generation != self.live_generation or revision != self.queue_revision or not entry
                or not self.live_state.get("control") or self.track.source != "yun"):
            self.show_result("播放列表已更新，请重新选择曲目")
            self.request_live()
            return
        feedback = "已移到下一首" if action == "next" else "已从待播移除"
        self.request_live(lambda: self.backend.queue_edit(action, revision, entry), feedback)

    def has_more_queue(self):
        return bool(self.queue_revision and self.live_queue and len(self.queue_titles) < self.live_queue[2])

    def scroll_queue(self, adjustment):
        value = adjustment.get_value()
        if value > 0 and value + adjustment.get_page_size() >= adjustment.get_upper() - self.px(QUEUE_ROW_HEIGHT):
            if self.queue_more.get_label() == "加载更多":
                self.request_queue_page()

    def request_queue_page(self):
        generation = getattr(self.backend, "generation", 0)
        if (self.closed or not self.queue_toggle.get_active() or self.queue_pending or self.action_pending
                or not self.has_more_queue() or generation != self.live_generation or not self.backend.allowed()):
            return
        revision, offset = self.queue_revision, len(self.queue_titles)
        scope = getattr(self.backend, "scope", nullcontext)()
        self.queue_pending = True
        self.queue_more.set_sensitive(False)
        self.queue_more.set_label("正在加载…")

        def run():
            with scope:
                return self.backend.queue_page(offset, revision)

        def done(future):
            if self.closed:
                return GLib.SOURCE_REMOVE
            self.queue_pending = False
            self.queue_more.set_sensitive(True)
            self.queue_more.set_label("加载更多")
            if revision == self.queue_revision and generation == getattr(self.backend, "generation", 0):
                try:
                    page = future.result()
                    titles = page["titles"]
                    ids = page.get("ids")
                    if (page["revision"] != revision or page["offset"] != offset or offset != len(self.queue_titles)
                            or page["total"] != self.live_queue[2] or not isinstance(titles, list)
                            or not 0 < len(titles) <= QUEUE_VISIBLE_ROWS or not all(isinstance(title, str) for title in titles)
                            or (ids is not None and (not isinstance(ids, list) or len(ids) != len(titles)))):
                        raise ValueError("Invalid queue page")
                except (BotError, OSError, ValueError, TypeError, KeyError):
                    self.queue_more.set_label("重试加载")
                else:
                    self.queue_titles.extend(titles)
                    self.queue_ids.extend(ids if ids is not None else [None] * len(titles))
                    self.render_queue_titles()
            return GLib.SOURCE_REMOVE

        self.worker.submit(run).add_done_callback(lambda future: GLib.idle_add(done, future))

    @staticmethod
    def clock(seconds):
        seconds = int(seconds)
        return f"{seconds // 60:02d}:{seconds % 60:02d}"

    def update_time(self, _scale=None):
        self.elapsed.set_text(self.clock(int(self.progress.get_value())))
        self.duration.set_text(self.clock(self.track.duration))
        self.update_lyrics()

    def update_lyrics(self):
        enabled = self.lyrics_button.get_visible() and self.lyrics_button.get_active()
        self.lyrics.set_visible(enabled)
        if enabled:
            index = bisect_right(self.lyric_times, int(self.progress.get_value() * 1000)) - 1
            self.lyric_now.set_text(self.live_lyrics[index][1] if index >= 0 else
                                    ("暂无歌词" if "lyrics" in self.media_loaded and not self.live_lyrics else ""))
            self.lyric_next.set_text(self.live_lyrics[index + 1][1] if index + 1 < len(self.live_lyrics) else "")

    def drag_start(self, *_):
        self.seeking = True
        self.drag_key = self.live_state.get("key")
        return False

    def drag_end(self, *_):
        if self.drag_key:
            key = self.drag_key

            def commit():
                self.seeking = False
                second = int(self.progress.get_value())
                self.request_live(lambda: self.backend.seek(key, second))
                return GLib.SOURCE_REMOVE

            GLib.idle_add(commit)
        else:
            self.seeking = False
        return False

    def release_volume(self, *_):
        value = int(self.volume.get_value())
        self.request_live(lambda: self.backend.adjust(value))
        return False

    def tick(self):
        if self.get_mapped():
            self.request_live()
        return GLib.SOURCE_CONTINUE


_providers = {}


def install_style(window, percent=100):
    screen = window.get_screen()
    if (screen, percent) in _providers:
        return
    css = STYLE
    if percent != 100:
        css = css.replace(b".music-panel", f".music-panel.density-{percent}".encode())
        css = re.sub(rb"(-?\d+)px", lambda match: f"{int(match[1]) * percent / 100:g}px".encode(), css)
    provider = Gtk.CssProvider()
    provider.load_from_data(css)
    Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    _providers[screen, percent] = provider


def apply_style(window):
    window.get_style_context().add_class("music-panel")
    install_style(window)


def set_dark_style(window, dark):
    style = window.get_style_context()
    (style.add_class if dark else style.remove_class)("panel-dark")


def appearance_picker(mode, changed):
    picker = Gtk.ComboBoxText(tooltip_text="外观")
    picker.get_accessible().set_name("外观")
    for key, text in (("auto", "跟随 TS6"), ("dark", "深色"), ("light", "浅色")):
        picker.append(key, text)
    picker.set_active_id(mode)
    picker.connect("changed", changed)
    return picker


def player_settings(view, appearance, on_change, on_quit, actions=()):
    picker = appearance_picker(appearance, lambda combo: on_change(combo.get_active_id()))
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9, margin=12)
    row = Gtk.Box(spacing=12)
    row.pack_start(label("外观", "meta"), True, True, 0)
    row.pack_end(picker, False, False, 0)
    content.pack_start(row, False, False, 0)
    for title, callback in (*actions, ("退出 MusicPanel", on_quit)):
        button = Gtk.Button(label=title)
        button.connect("clicked", lambda _, invoke=callback: (view.settings_popover.popdown(), invoke()))
        content.pack_start(button, False, False, 0)
    view.settings_popover.add(content)
    content.show_all()


def set_player_status(view, message=None):
    generation = getattr(view.backend, "generation", 0)
    if generation != view.display_generation:
        view.display_generation = generation
        if generation != view.live_generation:
            view.apply_live({"queue": None, "volume": 50})
            view.result.hide()
    servers = getattr(view.backend, "servers", ())
    preferred = getattr(view.backend, "preferred", None)
    if (servers, preferred) != view.server_choices:
        picker = view.server_picker
        view.updating_servers = True
        if servers != view.server_choices[0]:
            picker.remove_all()
            picker.append("auto", "跟随 TS6")
            for index, (_, name) in enumerate(servers):
                picker.append(str(index), name)
        active = next((str(index) for index, (key, _) in enumerate(servers) if key == preferred), "auto")
        picker.set_active_id(active)
        picker.set_tooltip_text("选择服务器" if active == "auto" else servers[int(active)][1])
        picker.set_visible(len(servers) > 1)
        view.server_choices = servers, preferred
        view.updating_servers = False
    if not message and not view.backend.allowed():
        message = getattr(view.backend, "status_error", None) or "等待和音乐机器人进入同一频道"
    if message:
        if view.connection_message.get_text() != message:
            view.connection_message.set_text(message)
    page = "connection" if message else "player"
    if view.pages.get_visible_child_name() != page:
        view.pages.set_visible_child_name(page)


def player_header(window, close, picker):
    bar = Gtk.HeaderBar(show_close_button=False, has_subtitle=False, spacing=9)
    bar.get_style_context().add_class("panel-chrome")
    mark = icon("audio-x-generic-symbolic")
    mark.set_tooltip_text("MusicPanel")
    bar.pack_start(mark)
    bar.pack_start(label("MusicBot", "header"))
    dismiss = tool("window-minimize-symbolic", "收起")
    dismiss.get_style_context().add_class("flat")
    dismiss.connect("clicked", lambda _: close())
    bar.pack_end(dismiss)
    settings = Gtk.Button(tooltip_text="设置")
    settings.get_accessible().set_name("设置")
    settings.get_style_context().add_class("flat")
    gear = Gtk.Image()
    settings.set_image(gear)
    popover = Gtk.Popover.new(settings)
    settings.connect("clicked", lambda _: popover.popup())
    bar.pack_end(settings)
    bar.pack_end(picker)
    drag_area = Gtk.EventBox()
    drag_area.add(bar)

    def drag(_, event):
        if event.button != 1 or event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        window.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
        return True

    drag_area.connect("button-press-event", drag)
    drag_area.show_all()
    return drag_area, (mark, dismiss.get_image()), gear, popover


def resize_grip(window):
    grip = Gtk.EventBox(halign=Gtk.Align.END, valign=Gtk.Align.END)
    grip.set_tooltip_text("拖动调整大小")
    grip.set_size_request(18, 18)
    grip.add(svg_icon('<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18">'
                      '<path d="M4 14l10-10M8 14l6-6M12 14l2-2" fill="none" '
                      'stroke="#7e92a9" stroke-linecap="round"/></svg>'))

    def drag(_, event):
        if event.button != 1 or event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        window.begin_resize_drag(Gdk.WindowEdge.SOUTH_EAST, event.button, int(event.x_root),
                                 int(event.y_root), event.time)
        return True

    grip.connect("button-press-event", drag)
    grip.connect("realize", lambda w: w.get_window().set_cursor(
        Gdk.Cursor.new_from_name(w.get_display(), "se-resize")))
    grip.show_all()
    return grip


def set_player_limits(window, view, work_size=None):
    minimum = tuple(map(view.px, FLOAT_MIN))
    if work_size:
        # On a short monitor the scroller is the fallback, not off-screen controls.
        minimum = tuple(min(value, available) for value, available in zip(minimum, work_size))
    maximum = tuple(map(view.px, FLOAT_MAX))
    limits = minimum, maximum
    if getattr(view, "window_limits", None) != limits:
        bounds = Gdk.Geometry()
        bounds.min_width, bounds.min_height = minimum
        bounds.max_width, bounds.max_height = maximum
        window.set_geometry_hints(None, bounds, Gdk.WindowHints.MIN_SIZE | Gdk.WindowHints.MAX_SIZE)
        view.window_limits = limits
    return minimum


def set_player_density(window, view, density, width, work_size=None):
    percent = round(density * 100)
    previous = round(view.density * 100)
    if getattr(view, "density_set", False) and percent == previous:
        return set_player_limits(window, view, work_size)
    view.density_set = True
    install_style(window, percent)
    context = window.get_style_context()
    context.remove_class(f"density-{previous}")
    if percent != 100:
        context.add_class(f"density-{percent}")
    view.set_density(percent / 100, width)
    for image in view.chrome_icons:
        image.set_pixel_size(view.px(18))
    view.grip.set_size_request(view.px(18), view.px(18))
    return set_player_limits(window, view, work_size)


def build_window(backend, close, keypress):
    window = Gtk.Window(title=PLAYER_TITLE)
    window.set_default_size(FLOAT_WIDTH, FLOAT_MIN[1])
    window.set_decorated(False)
    window.set_focus_on_map(False)
    window.connect("key-press-event", keypress)

    def hide_on_close(*_):
        close()
        return True

    window.connect("delete-event", hide_on_close)
    apply_style(window)
    window.get_style_context().add_class("player")
    scroller = Gtk.ScrolledWindow()
    scroller.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.AUTOMATIC)
    view = PlayerView(backend)
    scroller.add(view)
    view.show()
    scroller.show()

    view.pages = Gtk.Stack()
    view.pages.set_hhomogeneous(False)
    view.pages.set_vhomogeneous(False)
    view.pages.add_named(scroller, "player")
    empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9, margin=22,
                    valign=Gtk.Align.CENTER, halign=Gtk.Align.FILL)
    empty.pack_start(label("MusicPanel", "connection-title", .5), False, False, 0)
    view.connection_message = label(align=.5, style="meta")
    view.connection_message.set_line_wrap(True)
    view.connection_message.set_max_width_chars(30)
    empty.pack_start(view.connection_message, False, False, 0)
    empty.show_all()
    view.pages.add_named(empty, "connection")
    view.pages.show()
    frame = Gtk.Overlay()
    frame.add(view.pages)
    view.grip = resize_grip(window)
    frame.add_overlay(view.grip)
    frame.show()
    shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    view.server_choices = (), None
    view.updating_servers = False
    picker = view.server_picker = Gtk.ComboBoxText(tooltip_text="选择服务器")
    picker.get_accessible().set_name("选择服务器")
    picker.set_no_show_all(True)
    for renderer in picker.get_cells():
        renderer.set_property("ellipsize", Pango.EllipsizeMode.MIDDLE)
        renderer.set_property("max-width-chars", 16)

    def select_server(combo):
        if view.updating_servers:
            return
        key = combo.get_active_id()
        if key is not None:
            options = view.server_choices[0]
            backend.select_server(None if key == "auto" else options[int(key)][0])

    picker.connect("changed", select_server)
    chrome, view.chrome_icons, view.settings_icon, view.settings_popover = player_header(window, close, picker)
    shell.pack_start(chrome, False, False, 0)
    shell.pack_start(frame, True, True, 0)
    shell.show()
    window.add(shell)
    set_player_density(window, view, 1, FLOAT_WIDTH)
    scroller.connect("size-allocate", lambda _w, area: view.adapt(area.width))
    window.connect("size-allocate", lambda _w, area: GLib.idle_add(view.fit_queue, area.height))
    return window, view
