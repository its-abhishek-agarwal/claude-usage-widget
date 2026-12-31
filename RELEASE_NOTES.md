**Fixed in 2.1.0**
- "Blocked by claude.ai" and old numbers that never recovered. claude.ai's bot protection often refuses requests from a program, so the browser extension now reads your usage and hands it to the widget whenever your browser is open. This needs extension 1.5 or newer
- With the browser closed, or with Firefox, the widget still asks claude.ai itself. If that is refused, it says "Open claude.ai to update"

---

**New in 2.0.4**
- Links to support the project, under Extra credits

---

**Changed in 2.0.3**
- The box with a day's details no longer flickers
- The Insights drawer shows your daily average and the 7-day Claude Code total next to today's numbers

---

**New in 2.0.2**
- Point at a bar in the Insights drawer to see that day: the share of the weekly limit, or Claude Code tokens, replies and models

**Fixed in 2.0.2**
- The widget could stay on "Loading" until it was restarted, when claude.ai refused its first request after the PC started. It now opens a new connection by itself
- While it waits for the first numbers, the widget says what is wrong instead of only "Loading"

---

**Fixed in 2.0.1**
- The widget could get stuck on old numbers, and refresh did nothing, after Windows or a cleanup tool emptied the Temp folder. It no longer keeps its files there
- Updating could fail without a message on a slow or busy PC

**New in 2.0.1**
- Choose what the pill shows: in the tray menu, **Show on the pill** has Automatic, Session limit and Weekly limit. Automatic shows the session and switches to the weekly limit when that is 90% full
- Refresh now shows that it is checking

---

Version 2 is a rewrite of the widget.

**New**
- Insights drawer: weekly pace, how much of the weekly limit you used each day, and Claude Code tokens per day and model on this PC
- Tells you when you will hit a limit at your current pace, and alerts you at 75% and 90%
- Weekly usage split by Claude Code, chats and more
- Extra credits with spending and balance
- Switch between accounts
- Firefox works without an extension

**Fixed**
- Credit amounts were shown 100 times too high
- Crashes at startup such as "No module named '_tkinter'"
- Claude Design was shown at 0% when Claude does not report it
- Sharp text on scaled displays

**Safer and smaller**
- No administrator rights needed
- Your login is stored encrypted, and websites cannot reach the widget
- 20 MB instead of 28 MB

**Updating:** download `ClaudeTracker.exe` and run it. It replaces the old version and keeps your login. Windows may warn about an unrecognized app because the file is not code-signed: choose **More info**, then **Run anyway**.
