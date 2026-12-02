"""Shared placement in toolkit logical pixels, independent of window APIs."""

import json


FLOAT_WIDTH = 468
FLOAT_MIN = (344, 608)
FLOAT_MAX = (880, 660)
PLAYER_TITLE = "MusicBot - MusicPanel"


def centered_player(work, width=FLOAT_WIDTH, height=FLOAT_MIN[1]):
    left, top, right, bottom = work
    width, height = min(width, right - left), min(height, bottom - top)
    return left + (right - left - width) // 2, top + (bottom - top - height) // 2, width, height


class PanelVisibility:
    """Auto-collapse only after the user has been in TS6 or its player."""

    def __init__(self):
        self.engaged = self.auto_hidden = False

    def update(self, shown, ts6, player, toggle=False):
        related = ts6 or player
        if toggle and related:
            self.auto_hidden = False
            return "collapse" if shown else "open"
        if shown and related:
            self.engaged = True
            self.auto_hidden = False
        elif shown and self.engaged:
            self.auto_hidden = True
            return "collapse"
        elif ts6 and self.auto_hidden:
            self.auto_hidden = False
            return "open"
        return None


def placement(anchor, work, measure):
    x, y, edge, end = anchor
    left, top, right, bottom = work
    room_width, room_height = right - left, bottom - top
    if room_width <= 0 or room_height <= 0:
        return None
    on_right, on_left = right - edge - 10, x - left - 10
    minimum = FLOAT_MIN[0]
    right_dock = on_right >= minimum
    available = on_right if right_dock else on_left
    outside = available >= minimum
    width = min(FLOAT_WIDTH, available if outside else room_width - 20)
    width = min(room_width, max(minimum, width))
    height = min(room_height, max(FLOAT_MIN[1], min(measure(width), room_height - 86)))
    panel_x = edge + 10 if right_dock else x - 10 - width
    panel_y = y + 52
    if not outside:
        panel_x = min(edge, right) - width - 20
        panel_y = min(end, bottom) - height - 88
    return max(left, panel_x), max(top, min(panel_y, bottom - height)), width, height


def fit_floating(position, work, minimum=(0, 0)):
    """Restore the saved native frame onto an available display."""
    left, top, right, bottom = work
    x, y, width, height = position
    width = min(max(width, minimum[0]), right - left)
    height = min(max(height, minimum[1]), bottom - top)
    return max(left, min(x, right - width)), max(top, min(y, bottom - height)), width, height


class FloatingGeometry:
    """Remember the last visible geometry without writing on every drag event."""

    def __init__(self, path):
        self.path = path
        self.position = self.saved = self.read(path)
        self.changed_at = 0

    @staticmethod
    def read(path):
        if not path:
            return None
        try:
            values = json.loads(path.read_text(encoding="ascii"))
        except (OSError, ValueError):
            return None
        if (isinstance(values, list) and len(values) == 4
                and all(type(value) is int and abs(value) < 131072 for value in values)
                and 0 < values[2] <= 8192 and 0 < values[3] <= 8192):
            return tuple(values)

    def observe(self, position, now):
        if position[2] > 0 and position[3] > 0 and position != self.position:
            self.position = position
            self.changed_at = now

    def save(self, now=None):
        if not self.path or not self.position or self.position == self.saved:
            return
        if now is not None and now - self.changed_at < 350_000:
            return
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.position), encoding="ascii")
            temp.replace(self.path)
        except OSError:
            return
        self.saved = self.position
