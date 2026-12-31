# Chrome Web Store listing for version 1.5

Upload `ClaudeTracker-extension.zip` from the [latest release](https://github.com/its-abhishek-agarwal/claude-usage-widget/releases/latest).

## Description

See how much Claude you have left, right on your Windows desktop.

This extension connects your Claude.ai account to a small floating widget for Windows. The widget is a separate free download, and you need both.

The widget shows:
- Your session and weekly limits, with the time until each resets
- When you will hit a limit at your current pace, with alerts at 75% and 90%
- What is using up your week: Claude Code, chats, Cowork and more
- Extra credits: spending, cap and balance
- An insights drawer with your weekly pace, usage per day, and Claude Code tokens per day and model

Setup:
1. Add this extension to Chrome, Edge or Brave.
2. Click its icon, then Download Widget, and open the file. No administrator rights needed. Windows may warn about an unrecognized app because the file is not code-signed: choose More info, then Run anyway.
3. Open claude.ai once. The widget connects by itself.

Privacy: your usage numbers and your sign-in go only from your browser to the widget on the same PC, where the sign-in is stored encrypted. Nothing is sent to the developer.

Windows 10 and 11 only. The source code is on GitHub. Not affiliated with Anthropic.

## Images

| Field | File |
|---|---|
| Screenshots, in this order | `screenshot-1-overview.png`, `screenshot-2-insights.png`, `screenshot-3-action.png`, `screenshot-4-setup.png`, `screenshot-5-alerts.png` |
| Small promo tile | `promo-small-440x280.png` |
| Marquee promo tile | `promo-marquee-1400x560.png` |

## Privacy tab

Privacy policy: https://claude-usage-limit-tracker.vercel.app/privacy.html

| Permission | Reason |
|---|---|
| cookies | Reads the claude.ai session key and organization ID, so the user's own usage can be requested for the right account, also by the widget when the browser is closed |
| alarms | Every 30 seconds, asks the widget on the same PC whether it needs new numbers. Every 5 minutes, checks that it has the current sign-in |
| nativeMessaging | Starts the installed widget if it is not running |
| webNavigation | Updates the widget's sign-in when a claude.ai page finishes loading |
| Host access: claude.ai | Needed to read those two cookies and to request the user's own usage and list of plans |
| Host access: 127.0.0.1 | The widget on the same PC |
| Host access: claude-usage-limit-tracker.vercel.app | Creates the order when the user clicks the donation button |

Data use: tick "Authentication information". It is handled by the extension, but never sent to the developer.
