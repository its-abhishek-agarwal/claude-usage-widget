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
| cookies | Reads two claude.ai cookies: the session key and the active organization ID. They are used to request the user's own usage for the right account, and are passed only to the companion desktop widget on the same PC (127.0.0.1), which uses them when no browser is open. They are never sent to the developer or to any third party. |
| alarms | Every 30 seconds, asks the desktop widget on the same PC whether it needs new usage numbers, and requests them from claude.ai only when it does. Every 5 minutes, checks that the widget has the current sign-in. |
| nativeMessaging | Starts the installed desktop widget if it is not already running. |
| webNavigation | Detects when a claude.ai page has finished loading, so the widget's sign-in and usage numbers are updated right away. Other websites are ignored. |
| Host permission | https://claude.ai: reads the two cookies above and requests the user's own usage and list of plans. http://127.0.0.1:9871: passes them to the companion desktop widget on the same PC. https://claude-usage-limit-tracker.vercel.app: the developer's website, used only to create a payment order when the user clicks the donation button. |

Data use: tick "Authentication information", "Financial and payment information" (extra credit spending and balance) and "Website content" (usage numbers read from claude.ai). Data passed only to a program on the same PC must be declared too.
