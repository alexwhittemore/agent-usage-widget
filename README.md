# Agent Usage Widget

A small always-on-top desktop widget that shows what your coding agents are
costing, live: today's total, the last hour, a 1-minute rate, which agents are
working right now, and a graph of spend over the last 1h / 6h / 24h, coloured
by agent.

![The widget: today's total, last-hour spend, a 1-minute rate, live agent status, and a stacked spend graph for Claude Code, Codex and OpenCode](docs/screenshot.png)

*(Demo data.)*

It reads the local logs of:

| Agent | Logs it reads |
|---|---|
| **Claude Code**: terminal, IDE extensions, and apps that run it (such as T3 Code), including subagents | `~/.claude/projects` and `~/.config/claude/projects`, or `CLAUDE_CONFIG_DIR` |
| **Codex**: CLI and IDE | `~/.codex/sessions`, or `CODEX_HOME` |
| **OpenCode** | `~/.local/share/opencode/opencode.db`, or `XDG_DATA_HOME` (read-only) |

## Running it

**Windows:** download `ClaudeUsageMeter.exe` from the
[latest release](https://github.com/alexwhittemore/agent-usage-widget/releases/latest)
and double-click it. Nothing to install; Python isn't needed. Each release
lists the file's SHA-256 so you can check your download.

The first time, Windows may say *"Windows protected your PC"*, because the app
isn't code-signed. Click **More info**, then **Run anyway**.

To start it automatically, right-click the widget and tick **Start at login**.

**From source (Python 3.9+):** `pythonw claude_usage_widget.py`, or
`start_widget.bat` on Windows. It uses only Python's standard library, so it
should also run on macOS and Linux, though it has only been tested on Windows.

## Controls

| Action | Effect |
|---|---|
| Drag | Move it |
| Drag the bottom-right corner | Resize it (the text scales too) |
| Double-click | Switch the graph between 1h / 6h / 24h |
| Right-click | Today's spend per agent, graph range, keep on top, start at login, reset size, quit |

The status line under the total shows each agent's state:

- **on API**: a request has been sent and is waiting for a reply
- **in tools**: the agent is running a command or other tool
- **idle**: every agent has finished its turn

With **Keep on top** ticked (the default), the meter floats over every window
and has no taskbar button. Untick it to let other windows cover it; it then
gets a taskbar button so you can bring it back.

## How accurate is it?

These are estimates, worked out from the token counts each agent logs and the
providers' published API list prices (the `PRICES` table at the top of
`claude_usage_widget.py`). Expect them to be close to your bill, not to match
it to the cent.

- Costs appear when each response finishes, not while it streams.
- Claude Code compactions don't log their token use, so their cost is
  estimated from the context size.
- OpenCode prices its own responses; the meter uses those figures, and
  prices any response OpenCode logs at $0 (an unpriced model) from its tokens.
- On a subscription (Claude Pro/Max/Team, ChatGPT plans) you aren't billed per
  token, so the figures show the API-equivalent value of your usage.
- Through Amazon Bedrock, Google Vertex AI, Azure or a company proxy, your
  actual rates may differ from list prices.
- Only these agents' usage on this computer is counted. Other apps using the
  same API key don't appear.

## Privacy

It only reads the log files listed above, on your own computer. It makes no
network connections and sends nothing anywhere. OpenCode's database also holds
account tokens; the meter opens it read-only and only queries its message
tables.

## Removing it

Untick **Start at login**, quit from the right-click menu, and delete the
`.exe`. Its settings (window position, size, graph range) are stored in
`%APPDATA%\ClaudeUsageMeter`, which you can delete too.

## Building the .exe

Run `build.bat`. It installs PyInstaller if needed and writes
`dist\ClaudeUsageMeter.exe` from `ClaudeUsageMeter.spec`. Rebuild after
changing prices or code. Built files aren't committed; they're attached to
GitHub releases.

`tools/make_screenshot.py` regenerates `docs/screenshot.png` from demo data
(needs Pillow).

## License

[MIT](LICENSE)
