"""Check which font the bundled Windows Pango runtime uses for real glyphs."""

import os
from pathlib import Path
import sys


def main():
    payload = Path(sys.argv[1])
    sys.path.insert(0, str(payload / "app"))
    with os.add_dll_directory(str(payload / "runtime/bin")):
        import gi
        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo
        from musicpanel_ts6.windows.fonts import BUNDLED_FAMILY, panel_family

        font_map = PangoCairo.FontMap.get_default()
        family = panel_family(font_map, payload / "app/fonts")
        if family != BUNDLED_FAMILY:
            raise SystemExit(f"Private panel font not loaded; selected {family}")
        context = font_map.create_context()
        context.set_language(Pango.Language.from_string("zh-cn"))

        def layout_text(family_name, weight, text):
            desc = Pango.FontDescription()
            desc.set_family(family_name)
            desc.set_weight(weight)
            desc.set_size(11 * Pango.SCALE)
            layout = Pango.Layout.new(context)
            layout.set_font_description(desc)
            layout.set_text(text, -1)
            return layout

        def verify(weight, text):
            layout = layout_text(family, weight, text)
            if layout.get_unknown_glyphs_count() != 0:
                raise SystemExit("Panel font has missing glyphs")
            run_iter = layout.get_iter()
            while True:
                run = run_iter.get_run_readonly()
                if run is not None:
                    actual = run.item.analysis.font.describe().get_family()
                    if actual != family:
                        raise SystemExit(f"Expected {family} for {text}, got {actual}")
                if not run_iter.next_run():
                    break
            return layout.get_pixel_size()

        chinese = "\u7f51\u6613\u4e91\u97f3\u4e50\u6b63\u5728\u64ad\u653e"
        for weight in (Pango.Weight.NORMAL, Pango.Weight.BOLD):
            width, height = verify(weight, "MusicBot")
            verify(weight, chinese)
            if font_map.get_family("Segoe UI"):
                old_width, old_height = layout_text("Segoe UI", weight, "MusicBot").get_pixel_size()
                if abs(width - old_width) > old_width * 0.2 or abs(height - old_height) > 5:
                    raise SystemExit(f"Panel font metrics differ too much: {(width, height)} vs {(old_width, old_height)}")
                print(f"Font metrics ({weight.value_nick}): MusicBot {width}x{height}, Segoe UI {old_width}x{old_height}")
        print(f"Verified private {family} on Windows for Latin and Simplified Chinese (regular and bold)")


if __name__ == "__main__":
    main()
