"""Use the same private UI font on Windows installations."""

from gi.repository import GLib


BUNDLED_FAMILY = "Noto Sans SC"
BUNDLED_FILE = "NotoSansSC-VF.ttf"
SYSTEM_FAMILIES = ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI")


def panel_family(font_map, font_dir):
    try:
        if font_map.add_font_file(str(font_dir / BUNDLED_FILE)) and font_map.get_family(BUNDLED_FAMILY):
            return BUNDLED_FAMILY
    except (AttributeError, GLib.Error, OSError):
        pass
    return next((family for family in SYSTEM_FAMILIES if font_map.get_family(family)), "Sans")
