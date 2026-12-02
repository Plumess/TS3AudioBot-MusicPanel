"""Classify sparse, visible client-chrome pixels without retaining images."""


def chrome_points(rect, scale=1):
    left, top, right, bottom = rect
    width = right - left
    for offset in (19, 28):
        y = top + round(offset * scale)
        if y >= bottom:
            continue
        for part in (31, 37, 43, 52, 60, 68, 76, 83):
            yield left + width * part // 100, y


def classify_chrome(samples):
    levels = [(2126 * r + 7152 * g + 722 * b) // 10000 for r, g, b in samples]
    if len(levels) < 6:
        return None
    needed = (len(levels) * 3 + 3) // 4
    if sum(level < 104 for level in levels) >= needed:
        return True
    if sum(level > 159 for level in levels) >= needed:
        return False
    return None


class AppearanceTracker:
    def __init__(self):
        self.observed = None
        self.candidate = None

    def feed(self, samples):
        choice = classify_chrome(samples)
        if choice is not None and choice == self.candidate:
            self.observed = choice
        self.candidate = choice
        return self.observed

    def reset_candidate(self):
        self.candidate = None
