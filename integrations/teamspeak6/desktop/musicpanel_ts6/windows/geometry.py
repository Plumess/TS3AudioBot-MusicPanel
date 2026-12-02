"""Convert Win32 monitor pixels to the shared GTK placement units."""

from math import floor

from ..windowing.layout import placement


def windows_placement(anchor, work, dpi, measure):
    left, top, right, bottom = work
    scale = dpi / 96
    x, y, edge, end = anchor
    near = tuple(round(delta / scale) for delta in (x - left, y - top, edge - left, end - top))
    area = (0, 0, floor((right - left) / scale), floor((bottom - top) / scale))
    result = placement(near, area, measure)
    if result is None:
        return None
    x, y, width, height = (round(value * scale) for value in result)
    return min(left + x, right - width), min(top + y, bottom - height), width, height


def content_density(dpi, gtk_scale):
    """Apply only the fraction of Windows scaling not already applied by GDK."""
    gtk_scale = max(1, gtk_scale)
    return min(3, max(0.5, dpi / (96 * gtk_scale))) if dpi else 1
