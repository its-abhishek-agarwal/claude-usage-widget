# Claude Usage Tracker

A floating Windows desktop widget that shows your Claude.ai usage limits in real time — no need to open the browser.

![The widget with the insights drawer open](store-assets/screenshot-2-insights.png)

## What it does

- Floating pill with your session usage and the time until it resets. Drag it anywhere, it remembers the spot
- The pill switches to your weekly limit when that is 90% full. Prefer one limit all the time? Choose it in the tray menu under **Show on the pill**
- Click it for details: session, week (split by Claude Code, chats and so on), any extra weekly limits, and extra credits with balance
- Warns you at 75% and 90%, and tells you when you will hit a limit at your current pace
- Insights drawer: weekly pace, how much of the weekly limit you used each day, and Claude Code tokens per day and model on this PC
- Switches between accounts if you have more than one plan
- Tray icon with your live percentage
- Starts with Windows (can be turned off from the tray menu)

## Installation

1. **Install the browser extension** from the [Chrome Web Store](https://chromewebstore.google.com/detail/claude-usage-tracker/afmgmecdicfghaeoadoklpddoocpeenj) (Chrome, Edge, Brave)
2. **Download and run `ClaudeTracker.exe`** from the [website](https://claude-usage-limit-tracker.vercel.app/#download)
   - No Python and no administrator rights needed. It installs to `%LOCALAPPDATA%\Programs\ClaudeTracker`
   - Windows may warn that the app is unrecognized because it is not code-signed. Choose **More info**, then **Run anyway**. If there is no such button: right-click the file, **Properties**, tick **Unblock**, **OK**, and open it again
3. Open claude.ai once. The widget connects by itself

**Firefox:** no extension needed. Sign in to claude.ai in Firefox, then choose **Connect account** in the tray menu.

## Requirements

Windows 10 or 11 (64-bit) and a Claude.ai account.

## Run from source

Needs Python 3.9 or newer. Double-click `run.bat`. It creates its own environment in `.venv` and does not touch your other Python packages.

To see the widget with made-up numbers, without an account: `run.bat --demo`

## Build the .exe

Needs Python 3.11. Run `build.bat`. It runs the tests, then writes the exe and the extension zip to `dist/`.

Releases are built by GitHub Actions from a version tag (`.github/workflows/release.yml`), which also installs, starts and uninstalls the exe on a clean Windows machine first.

## Troubleshooting

- "Blocked by claude.ai" or "Open claude.ai to update": claude.ai's bot protection refused the widget. Open claude.ai in the browser that has the extension (1.5 or newer), and the numbers return within 30 seconds
- The log is at `%USERPROFILE%\.claude_tracker\tracker.log`. It never contains your login
- Setup problems with `run.bat` are written to `install.log`

## Project structure

```
claude_tracker.py    entry point and app
tracker_core.py      reads the usage data: limits, money, pace, alerts
tracker_insights.py  usage history and Claude Code token counts
tracker_ui.py        pill, panel, insights drawer, tray icon, setup window
tracker_store.py     settings and encrypted login
tracker_server.py    local connection for the browser extension
tracker_install.py   install, startup, uninstall
extension/           browser extension
store-assets/        images for the store page
tests/               python -m unittest discover -s tests
```

## Privacy

The browser extension asks claude.ai for your usage and passes the numbers to the widget on the same PC. When no browser is open, the widget asks claude.ai itself. Nothing is sent anywhere else. Your login is stored encrypted for your Windows user, and websites cannot reach the widget's local connection. The insights drawer reads only token counts from Claude Code's log files, never messages, and only while it is open. Full text: [privacy policy](https://claude-usage-limit-tracker.vercel.app/privacy.html)

---

*Not affiliated with Anthropic.*
