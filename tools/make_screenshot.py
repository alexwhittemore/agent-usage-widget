"""Regenerates docs/screenshot.png from made-up demo data.

The window is drawn fully opaque and only its own pixels are captured, so neither
your real usage nor anything on your desktop ends up in the image.
Needs Pillow:  python -m pip install pillow
Run from anywhere:  python tools/make_screenshot.py
"""

import math
import random
import sys
import tempfile
import time
from pathlib import Path

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import claude_usage_widget as w  # noqa: E402

OUT = ROOT / "docs" / "screenshot.png"

tmp = Path(tempfile.mkdtemp())
w.CONFIG_DIR, w.CONFIG_PATH = tmp, tmp / "config.json"  # don't touch the real settings
w._autostart_enabled = lambda: False


def demo_poll(self):
    if self.events:
        return
    rnd, now = random.Random(7), time.time()
    for i in range(40):  # earlier today, so "today" exceeds the last hour
        self.events[f"am{i}"] = (now - 3 * 3600 - i * 300, 0.35, "claude")
    for m in range(60):  # last hour: bursts of Claude Code, some Codex, a little OpenCode
        t = now - (59 - m) * 60
        burst = 0.5 + 0.5 * math.sin(m / 6.0)
        if m > 8 and rnd.random() < 0.8:
            self.events[f"c{m}"] = (t + 5, 0.05 + 0.35 * burst * rnd.random(), "claude")
        if 20 < m < 50 and rnd.random() < 0.5:
            self.events[f"x{m}"] = (t + 15, 0.03 + 0.10 * rnd.random(), "codex")
        if m > 40 and rnd.random() < 0.35:
            self.events[f"o{m}"] = (t + 25, 0.02 + 0.05 * rnd.random(), "opencode")
    self.agents = {"a": ("api", now - 12), "b": ("tool", now - 41)}


w.UsageTracker.poll = demo_poll
_apply_top = w.Widget._apply_top


def capture_after_start(self):
    _apply_top(self)
    self.root.attributes("-alpha", 1.0)
    self.root.geometry("+60+60")

    def shot():
        r = self.root
        r.lift()
        r.update()
        x, y = r.winfo_rootx(), r.winfo_rooty()
        OUT.parent.mkdir(exist_ok=True)
        ImageGrab.grab(bbox=(x, y, x + r.winfo_width(), y + r.winfo_height()), all_screens=True).save(OUT)
        print(f"wrote {OUT}")
        r.destroy()

    self.root.after(2500, shot)


w.Widget._apply_top = capture_after_start
w.Widget()
