"""
Claude Usage Meter - a small always-on-top desktop graph of coding-agent spend.

Reads the local logs coding agents write and prices each API response from its
token usage, graphing spend in real time:

  Claude Code  ~/.claude/projects/**/*.jsonl (and ~/.config/claude, or CLAUDE_CONFIG_DIR);
               every session, including IDE/T3 Code threads and subagents
  Codex        ~/.codex/sessions/**/*.jsonl (or CODEX_HOME)
  OpenCode     ~/.local/share/opencode/opencode.db (or XDG_DATA_HOME), read-only

No dependencies beyond the Python standard library (tkinter, sqlite3).
Run with pythonw.exe to hide the console window, or use the packaged .exe.

Controls:  drag to move | right-click for menu | double-click to cycle range
"""

import json
import os
import re
import sqlite3
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from pathlib import Path

APP_NAME = "ClaudeUsageMeter"
HOME = Path.home()
CONFIG_DIR = Path(os.environ.get("APPDATA") or HOME / ".config") / APP_NAME
CONFIG_PATH = CONFIG_DIR / "config.json"
POLL_MS = 2000
LOOKBACK_DAYS = 2  # ignore log files untouched for longer than this


def _claude_dirs():
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    roots = [Path(p) for p in env.split(",") if p.strip()] if env else [
        HOME / ".claude", Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "claude"]
    return [r / "projects" for r in roots]


CLAUDE_DIRS = _claude_dirs()
CODEX_DIR = Path(os.environ.get("CODEX_HOME") or HOME / ".codex") / "sessions"
OPENCODE_DB = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share") / "opencode" / "opencode.db"

# name shown in the menu, bar colour
SOURCES = {
    "claude": ("Claude Code", "#d97757"),
    "codex": ("Codex", "#5fa8d3"),
    "opencode": ("OpenCode", "#a98bd6"),
}

# USD per million tokens: (input, output, cache_read). Longest matching prefix wins.
# Update when prices change.
#   Anthropic: cache writes are 1.25x input (5-minute TTL) or 2x input (1-hour TTL).
#   OpenAI: cache writes are 1.25x input (30-minute TTL); over 272K input tokens the
#   LONG_CONTEXT models charge 2x for input and 1.5x for output.
PRICES = {
    "claude-fable-5-2": (8.00, 40.00, 0.20),
    "claude-mythos-5-2": (8.00, 40.00, 0.20),
    "claude-fable-5-1": (10.00, 50.00, 1.00),
    "claude-mythos-5-1": (10.00, 50.00, 1.00),
    "claude-fable-5": (10.00, 50.00, 1.00),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 0.50),
    "claude-opus-4": (5.00, 25.00, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 0.20),
    "claude-sonnet-4": (3.00, 15.00, 0.30),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-haiku-4": (1.00, 5.00, 0.10),
    "gpt-5.6-sol": (5.00, 30.00, 0.50),
    "gpt-5.6-terra": (2.00, 12.00, 0.20),
    "gpt-5.6-luna": (0.20, 1.20, 0.02),
    "gpt-5.5": (5.00, 30.00, 0.50),
    "gpt-5.4": (2.50, 15.00, 0.25),
    "gpt-5.4-mini": (0.75, 4.50, 0.075),
    "gpt-5.4-nano": (0.20, 1.25, 0.02),
    "gpt-5.3-codex": (1.75, 14.00, 0.175),
    "gpt-5.2": (1.75, 14.00, 0.175),
    "gpt-5.1": (1.25, 10.00, 0.125),
    "gpt-5": (1.25, 10.00, 0.125),
    "gpt-5-mini": (0.25, 2.00, 0.025),
    "gpt-5-nano": (0.05, 0.40, 0.005),
}
LONG_CONTEXT = {"gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5", "gpt-5.4"}
LONG_CONTEXT_TOKENS = 272_000
FAST_MULTIPLIER = 2.0

RANGES = [("1h", 3600), ("6h", 6 * 3600), ("24h", 24 * 3600)]
BUCKETS = 60

BG, FG, DIM, ACCENT, GRID = "#16181d", "#e8eaed", "#8a8f98", "#d97757", "#2a2d34"

# "gov/anthropic.claude-...", "us.anthropic.claude-...", "openai.gpt-..." -> bare model id
_PROVIDER_PREFIX = re.compile(r"^(?:[a-z]{2,4}\.)?(?:anthropic|openai)\.")


def price_key(model):
    model = _PROVIDER_PREFIX.sub("", (model or "").split("/")[-1].lower())
    best = max((p for p in PRICES if model.startswith(p)), key=len, default=None)
    if best:
        return best
    return "gpt-5.5" if model.startswith("gpt") else "claude-opus-5-5"


def price_for(model):
    return PRICES[price_key(model)]


def claude_cost(model, usage):
    """Anthropic usage: input_tokens excludes cached and cache-write tokens."""
    inp, out, cache_read = price_for(model)
    cc = usage.get("cache_creation") or {}
    write_5m = cc.get("ephemeral_5m_input_tokens")
    write_1h = cc.get("ephemeral_1h_input_tokens") or 0
    if write_5m is None:  # older records only carry the total
        write_5m = (usage.get("cache_creation_input_tokens") or 0) - write_1h
    dollars = (
        (usage.get("input_tokens") or 0) * inp
        + (usage.get("output_tokens") or 0) * out
        + (usage.get("cache_read_input_tokens") or 0) * cache_read
        + write_5m * inp * 1.25
        + write_1h * inp * 2.0
    ) / 1e6
    if usage.get("speed") == "fast":
        dollars *= FAST_MULTIPLIER
    return dollars


def openai_cost(model, usage):
    """OpenAI usage: input_tokens includes cached and cache-write tokens, and
    output_tokens includes reasoning tokens."""
    key = price_key(model)
    inp, out, cache_read = PRICES[key]
    total_in = usage.get("input_tokens") or 0
    cached = usage.get("cached_input_tokens") or 0
    written = usage.get("cache_write_input_tokens") or 0
    if key in LONG_CONTEXT and total_in > LONG_CONTEXT_TOKENS:
        inp, cache_read, out = inp * 2, cache_read * 2, out * 1.5
    plain = max(0, total_in - cached - written)
    return (plain * inp + cached * cache_read + written * inp * 1.25
            + (usage.get("output_tokens") or 0) * out) / 1e6


def _ts(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return time.time()


class UsageTracker:
    """Incrementally reads every agent's logs, keeping one cost entry per API response."""

    # A state not updated for this long was abandoned (crash, closed window).
    STALE_S = {"api": 600, "tool": 1800}

    def __init__(self):
        self.offsets = {}  # path -> bytes consumed
        self.events = {}  # response id -> (epoch seconds, dollars, source)
        self.agents = {}  # agent id -> (state, since): "api", "tool" or "idle"
        # Claude Code
        self.compact_start = {}  # session id -> time a manual /compact was queued
        self.session_model = {}  # session id -> last model used
        self.session_last = {}  # session id -> time of its last response
        # Codex
        self.codex_model = {}  # rollout path -> current model
        self.codex_session = {}  # rollout path -> session id
        self.codex_detailed = set()  # sessions that log per-response usage records
        self.codex_counts = {}  # session id -> keys taken from running totals
        # OpenCode
        self.opencode_stamp = None
        self.opencode_since = 0  # newest time_updated read, in ms

    # -- queries --------------------------------------------------------
    def activity(self):
        """Counts of agents waiting on the API and running tools, with the oldest start."""
        now = time.time()
        out = {"api": [0, now], "tool": [0, now]}
        for state, since in self.agents.values():
            if state in out and now - since < self.STALE_S[state]:
                out[state][0] += 1
                out[state][1] = min(out[state][1], since)
        return {k: (n, now - t) for k, (n, t) in out.items()}

    def last_activity(self):
        return max((e[0] for e in self.events.values()), default=0)

    def since(self, t0, source=None):
        return sum(c for ts, c, s in self.events.values() if ts >= t0 and source in (None, s))

    def buckets(self, span, n):
        """Spend per time bucket, per source: {source: [dollars] * n}."""
        now = time.time()
        width = span / n
        out = {s: [0.0] * n for s in SOURCES}
        for ts, c, s in self.events.values():
            age = now - ts
            if 0 <= age < span:
                out[s][n - 1 - int(age // width)] += c
        return out

    @staticmethod
    def sources_found():
        return any(d.is_dir() for d in CLAUDE_DIRS) or CODEX_DIR.is_dir() or OPENCODE_DB.exists()

    # -- reading --------------------------------------------------------
    def poll(self):
        for d in CLAUDE_DIRS:
            self._tail_dir(d, self._ingest_claude)
        self._tail_dir(CODEX_DIR, self._ingest_codex)
        try:
            self._poll_opencode()
        except Exception:
            pass  # locked, mid-migration or an unknown schema

    def _tail_dir(self, root, ingest):
        if not root.is_dir():
            return
        cutoff = time.time() - LOOKBACK_DAYS * 86400
        for path in root.rglob("*.jsonl"):
            try:
                st = path.stat()
            except OSError:
                continue
            if st.st_mtime < cutoff:
                continue
            start = self.offsets.get(path, 0)
            if st.st_size < start:  # file rewritten
                start = 0
            if st.st_size == start:
                continue
            try:
                with open(path, "rb") as fh:
                    fh.seek(start)
                    chunk = fh.read()
            except OSError:
                continue
            end = chunk.rfind(b"\n")
            if end < 0:
                continue  # no complete line yet
            self.offsets[path] = start + end + 1
            for line in chunk[: end + 1].splitlines():
                try:
                    ingest(line, str(path))
                except Exception:
                    pass  # one odd record must not stop the rest

    # -- Claude Code ----------------------------------------------------
    def _ingest_claude(self, line, agent):
        if not (b'"usage"' in line or b'"type":"api-request"' in line or b'"/compact"' in line
                or b'compact_boundary' in line or b'Request interrupted' in line):
            return
        rec = json.loads(line)
        ts = _ts(rec.get("timestamp"))
        kind, session = rec.get("type"), rec.get("sessionId")

        # Each transcript file is one agent (subagents get their own file). Its state:
        # request sent -> "api"; response stops for a tool call -> "tool" until the next
        # request; response ends the turn, or the user interrupts -> "idle".
        if kind == "api-request":
            self.agents[agent] = ("api", ts)
            return
        if kind == "queue-operation" and rec.get("content") == "/compact":
            self.compact_start[session] = ts
            self.agents[agent] = ("api", ts)
            return
        if kind == "system" and rec.get("subtype") == "compact_boundary":
            self._add_compaction(rec, session, ts, self.compact_start.pop(session, None))
            self.agents[agent] = ("idle", ts)
            return
        if kind == "user":
            if b'Request interrupted' in line:
                self.agents[agent] = ("idle", ts)
            return

        msg = rec.get("message")
        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
            return
        stop = msg.get("stop_reason")
        if stop == "tool_use":
            self.agents[agent] = ("tool", ts)
        elif stop:  # end_turn, max_tokens, refusal, ...
            self.agents[agent] = ("idle", ts)
        key = msg.get("id") or rec.get("requestId") or rec.get("uuid")
        # A response split into several content blocks repeats the same id; keep one.
        self.events[key] = (ts, claude_cost(msg.get("model"), msg["usage"]), "claude")
        if session:
            self.session_model[session] = msg.get("model")
            self.session_last[session] = ts

    def _add_compaction(self, rec, session, ts, start):
        """Compaction calls log no usage, only the context size, so estimate them:
        the whole context is read once, from cache if the session was active in the
        last 5 minutes, otherwise at the full input price."""
        meta = rec.get("compactMetadata") or {}
        tokens = meta.get("preTokens") or 0
        if not tokens:
            return
        inp, _, cache_read = price_for(self.session_model.get(session))
        began = start or ts - (meta.get("durationMs") or 0) / 1000
        warm = began - self.session_last.get(session, 0) < 300
        self.events[f"compact:{rec.get('uuid')}"] = (
            ts, tokens * (cache_read if warm else inp) / 1e6, "claude")

    # -- Codex ----------------------------------------------------------
    _CODEX_MARKERS = (b'"session_meta"', b'"turn_context"', b'token_usage_record', b'"token_count"',
                      b'"task_started"', b'"task_complete"', b'"turn_aborted"', b'_call')

    def _ingest_codex(self, line, path):
        if not any(m in line for m in self._CODEX_MARKERS):
            return
        rec = json.loads(line)
        ts = _ts(rec.get("timestamp"))
        kind, p = rec.get("type"), rec.get("payload") or {}
        ptype = p.get("type")
        agent = "codex:" + path

        if kind == "session_meta":
            self.codex_session[path] = p.get("id") or path
        elif kind == "turn_context":
            self.codex_model[path] = p.get("model")
        elif kind == "token_usage_record":
            # Newer Codex: one record per API response, with its own usage.
            session = p.get("session_id") or self.codex_session.get(path, path)
            if session not in self.codex_detailed:
                self.codex_detailed.add(session)
                for k in self.codex_counts.pop(session, ()):  # drop the coarser fallback
                    self.events.pop(k, None)
            key = p.get("response_id") or f"codex:{session}:{rec.get('ordinal')}"
            self.events[key] = (ts, openai_cost(self.codex_model.get(path), p.get("usage") or {}), "codex")
        elif kind == "event_msg" and ptype == "token_count":
            # Older Codex: running totals only. The thread total makes a stable key, so
            # repeated identical events collapse into one.
            session = self.codex_session.get(path, path)
            info = p.get("info") or {}
            last, total = info.get("last_token_usage"), info.get("total_token_usage") or {}
            if session in self.codex_detailed or not last:
                return
            key = f"codex:{session}:{total.get('total_tokens')}"
            self.events[key] = (ts, openai_cost(self.codex_model.get(path), last), "codex")
            self.codex_counts.setdefault(session, set()).add(key)
        elif kind == "event_msg" and ptype == "task_started":
            self.agents[agent] = ("api", ts)
        elif kind == "event_msg" and ptype in ("task_complete", "turn_aborted"):
            self.agents[agent] = ("idle", ts)
        elif kind == "response_item" and isinstance(ptype, str):
            if ptype.endswith("_call_output"):
                self.agents[agent] = ("api", ts)
            elif ptype.endswith("_call"):
                self.agents[agent] = ("tool", ts)

    # -- OpenCode -------------------------------------------------------
    def _poll_opencode(self):
        if not OPENCODE_DB.exists():
            return
        wal = OPENCODE_DB.with_name(OPENCODE_DB.name + "-wal")
        stamp = tuple(f.stat().st_mtime_ns if f.exists() else 0 for f in (OPENCODE_DB, wal))
        if stamp == self.opencode_stamp:
            return
        self.opencode_stamp = stamp
        since = max(self.opencode_since, int((time.time() - LOOKBACK_DAYS * 86400) * 1000))
        db = sqlite3.connect(f"{OPENCODE_DB.as_uri()}?mode=ro", uri=True, timeout=0.5)
        try:
            # Messages only: this database also holds account credentials, never read them.
            # Older versions use `message`, newer `session_message`; both share message ids.
            queries = (
                "SELECT id, session_id, time_updated, data FROM message WHERE time_updated > ?",
                "SELECT id, session_id, time_updated, data FROM session_message"
                " WHERE type = 'assistant' AND time_updated > ?",
            )
            for q in queries:
                try:
                    rows = db.execute(q, (since,)).fetchall()
                except sqlite3.Error:
                    continue  # table not in this version
                for mid, session, updated, data in rows:
                    self.opencode_since = max(self.opencode_since, updated or 0)
                    try:
                        self._ingest_opencode(mid, session, json.loads(data))
                    except Exception:
                        pass
        finally:
            db.close()

    def _ingest_opencode(self, mid, session, d):
        if d.get("role", "assistant") != "assistant" or not isinstance(d.get("tokens"), dict):
            return
        t = d.get("time") or {}
        done = t.get("completed")
        agent = f"opencode:{session}"
        if not done:
            self.agents[agent] = ("api", (t.get("created") or time.time() * 1000) / 1000)
            return
        ts = done / 1000
        self.agents[agent] = ("tool" if d.get("finish") == "tool-calls" else "idle", ts)
        cost = d.get("cost") or 0  # OpenCode prices responses itself
        if not cost:
            tok = d["tokens"]
            cache = tok.get("cache") or {}
            model = d.get("modelID") or (d.get("model") or {}).get("id")
            inp, out, cache_read = price_for(model)
            cost = ((tok.get("input") or 0) * inp + (tok.get("output") or 0) * out
                    + (cache.get("read") or 0) * cache_read + (cache.get("write") or 0) * inp * 1.25) / 1e6
        self.events[f"opencode:{mid}"] = (ts, cost, "opencode")


def _already_running():
    """Hold a named mutex for the life of the process; True if another copy holds it."""
    if os.name != "nt":
        return False
    import ctypes
    k32 = ctypes.windll.kernel32
    _already_running.handle = k32.CreateMutexW(None, False, "Local\\" + APP_NAME)
    return k32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def _on_some_monitor(x, y):
    if os.name != "nt":
        return True
    import ctypes
    from ctypes import wintypes
    pt = wintypes.POINT(x + 20, y + 20)
    return bool(ctypes.windll.user32.MonitorFromPoint(pt, 0))  # 0 = MONITOR_DEFAULTTONULL


def _launch_command():
    """Command line that starts this meter without a console window."""
    if getattr(sys, "frozen", False):  # packaged .exe
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else exe}" "{Path(__file__).resolve()}"'


def _resource(name):
    """A file shipped next to the script, or inside the packaged .exe."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / name


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _autostart_enabled():
    if os.name != "nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except OSError:
        return False


def _set_autostart(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, _launch_command())
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except OSError:
                pass


class Widget:
    W, H = 320, 170

    def __init__(self):
        self.cfg = self._load_cfg()
        self.tracker = UsageTracker()
        try:  # crisp text on scaled displays instead of a blurry bitmap stretch
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
        try:  # its own taskbar button and icon, rather than grouping under Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)
        except Exception:
            pass
        self.root = tk.Tk()
        self.k = self.root.winfo_fpixels("1i") / 96.0  # display scale factor
        self.W0, self.H0 = round(self.W * self.k), round(self.H * self.k)  # default size
        self.W, self.H = self.cfg.get("w", self.W0), self.cfg.get("h", self.H0)
        self.f_big = tkfont.Font(family="Segoe UI Semibold", size=20)
        self.f_med = tkfont.Font(family="Segoe UI", size=10)
        self.f_small = tkfont.Font(family="Segoe UI", size=8)
        self._fit_fonts()
        self._resizing = False
        self.root.title("Claude Usage Meter")
        self.root.overrideredirect(True)
        self.root.configure(bg=BG)
        self.root.attributes("-alpha", 0.92)
        icon = _resource("icon.ico")
        if icon.exists():
            try:
                self.root.iconbitmap(default=str(icon))  # taskbar button icon
            except tk.TclError:
                pass
        x, y = self.cfg.get("x", 40), self.cfg.get("y", 40)
        if not _on_some_monitor(x, y):  # saved on a monitor that is gone
            x, y = 40, 40
        self.root.geometry(f"{self.W}x{self.H}+{x}+{y}")

        self.canvas = tk.Canvas(self.root, width=self.W, height=self.H, bg=BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<ButtonPress-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._save_cfg())
        self.canvas.bind("<Double-Button-1>", lambda e: self._cycle_range())
        self.canvas.bind("<Button-3>", self._menu)

        self.on_top = tk.BooleanVar(self.root, self.cfg.get("topmost", True))
        self.autostart = tk.BooleanVar(self.root, _autostart_enabled())
        self.root.after(0, self._apply_top)
        self.root.after(10, self._tick)
        self.root.mainloop()

    # -- config ---------------------------------------------------------
    def _load_cfg(self):
        try:
            return json.loads(CONFIG_PATH.read_text())
        except (OSError, ValueError):
            return {}

    def _save_cfg(self):
        self.cfg["x"], self.cfg["y"] = self.root.winfo_x(), self.root.winfo_y()
        self.cfg["w"], self.cfg["h"] = self.W, self.H
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            CONFIG_PATH.write_text(json.dumps(self.cfg))
        except OSError:
            pass

    # -- interaction ----------------------------------------------------
    def _in_grip(self, e):
        g = round(16 * self.k)
        return e.x >= self.W - g and e.y >= self.H - g

    def _hover(self, e):
        self.canvas.configure(cursor="size_nw_se" if self._in_grip(e) else "")

    def _drag_start(self, e):
        self._resizing = self._in_grip(e)
        self._dx, self._dy = e.x, e.y
        self._start = (e.x_root, e.y_root, self.W, self.H)

    def _drag_move(self, e):
        if not self._resizing:
            self.root.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")
            return
        x0, y0, w0, h0 = self._start
        self.W = max(round(self.W0 * 0.6), w0 + e.x_root - x0)
        self.H = max(round(self.H0 * 0.6), h0 + e.y_root - y0)
        self.root.geometry(f"{self.W}x{self.H}")
        self.canvas.configure(width=self.W, height=self.H)
        self._fit_fonts()
        self._draw()

    def _fit_fonts(self):
        """Text grows and shrinks with the window, keeping the layout proportions."""
        z = max(0.75, min(4.0, min(self.W / self.W0, self.H / self.H0)))
        self.f_big.configure(size=max(12, round(20 * z)))
        self.f_med.configure(size=max(8, round(10 * z)))
        self.f_small.configure(size=max(7, round(8 * z)))

    def _reset_size(self):
        self.W, self.H = self.W0, self.H0
        self.root.geometry(f"{self.W}x{self.H}")
        self.canvas.configure(width=self.W, height=self.H)
        self._fit_fonts()
        self._save_cfg()
        self._draw()

    def _cycle_range(self):
        self.cfg["range"] = (self.cfg.get("range", 0) + 1) % len(RANGES)
        self._save_cfg()
        self._draw()

    def _menu(self, e):
        m = tk.Menu(self.root, tearoff=0)
        midnight = _midnight()
        for source, (name, _) in SOURCES.items():
            m.add_command(label=f"Today, {name}: ${self.tracker.since(midnight, source):,.2f}",
                          state="disabled")
        m.add_separator()
        for i, (label, _) in enumerate(RANGES):
            m.add_command(label=f"Graph last {label}", command=lambda i=i: self._set_range(i))
        m.add_separator()
        m.add_checkbutton(label="Keep on top", variable=self.on_top, command=self._toggle_top)
        if os.name == "nt":
            self.autostart.set(_autostart_enabled())
            m.add_checkbutton(label="Start at login", variable=self.autostart,
                              command=lambda: _set_autostart(self.autostart.get()))
        m.add_command(label="Reset size", command=self._reset_size)
        m.add_command(label="Quit", command=self.root.destroy)
        m.tk_popup(e.x_root, e.y_root)

    def _set_range(self, i):
        self.cfg["range"] = i
        self._save_cfg()
        self._draw()

    def _toggle_top(self):
        self.cfg["topmost"] = self.on_top.get()
        self._save_cfg()
        self._apply_top()

    def _apply_top(self):
        """Sets keep-on-top and gives the borderless window a normal taskbar button."""
        self.root.attributes("-topmost", self.on_top.get())
        if os.name != "nt":
            return
        import ctypes
        u32 = ctypes.windll.user32
        self.root.update_idletasks()  # map the window first, or Tk resets the style below
        hwnd = u32.GetParent(self.root.winfo_id())
        GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x80, 0x40000
        style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        new = style & ~WS_EX_TOOLWINDOW | WS_EX_APPWINDOW
        if new != style:
            u32.SetWindowLongW(hwnd, GWL_EXSTYLE, new)
            # The taskbar only notices on re-show. Not Tk's withdraw/deiconify: Tk
            # puts the tool-window style back on a borderless window when it maps it.
            SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
            u32.ShowWindow(hwnd, SW_HIDE)
            u32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)

    # -- update loop ----------------------------------------------------
    def _tick(self):
        try:
            self.tracker.poll()
        except Exception:
            pass  # never let a bad file kill the widget
        self._draw()
        self.root.after(POLL_MS, self._tick)

    def _draw(self):
        c, k = self.canvas, self.k
        c.delete("all")
        now = time.time()
        today = self.tracker.since(_midnight())
        hour = self.tracker.since(now - 3600)
        rate = self.tracker.since(now - 60) * 60  # $/hr over the last minute

        label, span = RANGES[self.cfg.get("range", 0)]
        per_source = self.tracker.buckets(span, BUCKETS)
        totals = [sum(col) for col in zip(*per_source.values())]

        pad = round(10 * k)
        big_h = self.f_big.metrics("linespace")
        med_h = self.f_med.metrics("linespace")
        small_h = self.f_small.metrics("linespace")

        # header: big total with "today" beside it, hourly figures on the right
        total = f"${today:,.2f}"
        c.create_text(pad, pad, anchor="nw", text=total, fill=FG, font=self.f_big)
        base = pad + self.f_big.metrics("ascent")
        c.create_text(pad + self.f_big.measure(total) + round(6 * k), base, anchor="sw",
                      text="today", fill=DIM, font=self.f_small)
        c.create_text(self.W - pad, pad + round(2 * k), anchor="ne", text=f"${hour:,.2f} last hr",
                      fill=FG, font=self.f_med)
        c.create_text(self.W - pad, pad + round(2 * k) + med_h, anchor="ne", text=f"${rate:,.2f}/hr (1m avg)",
                      fill=ACCENT if rate > 0 else DIM, font=self.f_med)

        # live status: agents waiting on the API or running tools
        act = self.tracker.activity()
        (n_api, t_api), (n_tool, t_tool) = act["api"], act["tool"]
        parts = []
        if n_api:
            parts.append(f"{n_api} on API {_fmt(t_api)}")
        if n_tool:
            parts.append(f"{n_tool} in tools {_fmt(t_tool)}")
        if parts:
            status, color = "● " + " · ".join(parts), ACCENT
        else:
            last = self.tracker.last_activity()
            status = f"○ idle · last {_fmt(now - last)} ago" if last else "○ idle"
            color = DIM
        c.create_text(pad, pad + big_h, anchor="nw", text=status, fill=color, font=self.f_small)

        # chart area sits between the header and a one-line footer; bars stack by agent
        left, right = pad, self.W - pad
        top = pad + max(big_h + small_h, 2 * med_h) + round(6 * k)
        bottom = self.H - pad - small_h
        c.create_line(left, bottom, right, bottom, fill=GRID)
        peak = max(totals) if any(totals) else 0
        bw = (right - left) / BUCKETS
        used = [s for s in SOURCES if any(per_source[s])]
        bar_top = top + small_h + round(2 * k) if len(used) > 1 else top  # room for the legend
        if peak > 0:
            scale = (bottom - bar_top) / peak
            for i in range(BUCKETS):
                if totals[i] <= 0:
                    continue
                x0, y = left + i * bw, bottom
                if totals[i] * scale < 2 * k:  # keep tiny spend visible
                    scale_i = 2 * k / totals[i]
                else:
                    scale_i = scale
                for source, (_, colour) in SOURCES.items():
                    v = per_source[source][i]
                    if v > 0:
                        h = v * scale_i
                        c.create_rectangle(x0 + 0.5, y - h, x0 + bw - 0.5, y, fill=colour, width=0)
                        y -= h
            mid = f"peak ${peak:,.2f} per {_fmt(span / BUCKETS)}"
            # legend, only when more than one agent shows in the range
            if len(used) > 1:
                lx = right
                for s in reversed(used):
                    name, colour = SOURCES[s]
                    lx -= self.f_small.measure(name)
                    c.create_text(lx, top, anchor="nw", text=name, fill=DIM, font=self.f_small)
                    sq = round(6 * k)
                    lx -= sq + round(3 * k)
                    sy = top + (small_h - sq) / 2
                    c.create_rectangle(lx, sy, lx + sq, sy + sq, fill=colour, width=0)
                    lx -= round(8 * k)
        else:
            mid = "no usage in range" if self.tracker.sources_found() else "no agent logs found"

        fy = self.H - pad + round(2 * k)
        c.create_text(left, fy, anchor="sw", text=f"-{label}", fill=DIM, font=self.f_small)
        c.create_text((left + right) / 2, fy, anchor="s", text=mid, fill=DIM, font=self.f_small)
        c.create_text(right, fy, anchor="se", text="now", fill=DIM, font=self.f_small)

        # resize grip: three short diagonal lines in the bottom-right corner
        for i in (3, 7, 11):
            d = round(i * k)
            c.create_line(self.W - 2 - d, self.H - 2, self.W - 2, self.H - 2 - d, fill=DIM, width=max(1, round(k)))


def _midnight():
    return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def _fmt(seconds):
    if seconds >= 3600:
        return f"{int(seconds // 3600)}h{int(seconds % 3600 // 60):02d}m"
    return f"{int(seconds // 60)}m" if seconds >= 60 else f"{int(seconds)}s"


if __name__ == "__main__":
    if not _already_running():
        Widget()
