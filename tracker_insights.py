"""Numbers for the Insights drawer, kept in a small database on this PC.

Two sources: the usage the widget sees while it runs, and the token counts in
Claude Code's own log files. Only counts are read from the logs, never messages.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import tracker_core as core

log = logging.getLogger("tracker")

DAYS = 7


@dataclass
class Insights:
    week_pct: float | None = None       # weekly limit used
    week_gone: float | None = None      # share of the week that has passed
    session_rate: float | None = None   # percent of the session limit per hour
    days: list = field(default_factory=list)        # [(date, percent of weekly limit or None)]
    code_days: list = field(default_factory=list)   # [(date, tokens)], empty without Claude Code
    code_models: list = field(default_factory=list) # [(name, tokens)], largest first
    code_detail: dict = field(default_factory=dict) # {date: (replies, [(name, tokens)])}
    scanning: bool = False


def claude_code_logs() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def last_days(now: datetime, n: int = DAYS) -> list:
    today = now.astimezone().date()
    return [today - timedelta(days=i) for i in range(n - 1, -1, -1)]


def model_name(model_id: str) -> str:
    """'claude-opus-5-6' becomes 'Opus 5.6', 'claude-haiku-4-5-20251001' becomes 'Haiku 4.5'."""
    parts = [p for p in re.split(r"[-_]", model_id.split("[")[0]) if p and p != "claude"]
    words = [p.capitalize() for p in parts if not p.isdigit()]
    digits = [p for p in parts if p.isdigit() and len(p) < 3]
    return " ".join(words + ([".".join(digits)] if digits else [])) or model_id


def short_number(n: int) -> str:
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= size * 0.9995:
            return f"{n / size:.1f}".rstrip("0").rstrip(".") + unit if n < size * 99.95 else f"{n / size:.0f}{unit}"
    return str(n)


class UsageLog:
    """path=None keeps everything in memory (demo mode, tests)."""

    def __init__(self, path: Path | None):
        self.path = path
        self._lock = threading.RLock()
        try:
            self._open()
        except (OSError, sqlite3.Error) as exc:
            log.warning("Insights history unreadable, starting fresh: %s", exc)
            try:
                path.unlink(missing_ok=True)
                self._open()
            except (OSError, sqlite3.Error, AttributeError):
                self.path = None
                self._open()

    def _open(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path) if self.path else ":memory:", check_same_thread=False)
        try:
            with self.db:
                self.db.executescript("""
                    CREATE TABLE IF NOT EXISTS seen(org TEXT PRIMARY KEY, pct REAL, resets REAL);
                    CREATE TABLE IF NOT EXISTS daily(org TEXT, day TEXT, used REAL, PRIMARY KEY(org, day));
                    CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, offset INTEGER);
                    CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, day TEXT, model TEXT, tokens INTEGER);
                """)
        except sqlite3.Error:
            self.db.close()             # so a damaged file can be deleted
            raise

    # ── Weekly limit per day ─────────────────────────────────────────────────

    def record(self, org: str, week: core.Limit | None, now: datetime):
        """Add what was used since the last reading to today."""
        if not week:
            return
        resets = week.resets_at.timestamp() if week.resets_at else 0.0
        day = now.astimezone().date().isoformat()
        with self._lock, self.db:
            prev = self.db.execute("SELECT pct, resets FROM seen WHERE org=?", (org,)).fetchone()
            if prev is None:
                gain = 0.0                          # used before the widget was watching
            elif abs(prev[1] - resets) > 3600:      # a new week; the exact time wobbles by seconds
                gain = week.pct
            else:
                gain = max(0.0, week.pct - prev[0])
            self.db.execute("REPLACE INTO seen VALUES(?,?,?)", (org, week.pct, resets))
            self.db.execute("INSERT INTO daily VALUES(?,?,?) ON CONFLICT(org, day) DO UPDATE SET used=used+excluded.used",
                            (org, day, gain))

    def week_by_day(self, org: str, now: datetime) -> list:
        with self._lock:
            rows = dict(self.db.execute("SELECT day, used FROM daily WHERE org=?", (org,)))
        return [(d, rows.get(d.isoformat())) for d in last_days(now)]

    # ── Claude Code logs ─────────────────────────────────────────────────────

    def scan_claude_code(self, root: Path, now: datetime):
        """Read what was added to the logs since the last scan."""
        first = last_days(now)[0]
        cutoff = datetime(first.year, first.month, first.day).timestamp()
        with self._lock, self.db:
            self.db.execute("DELETE FROM messages WHERE day < ?", (first.isoformat(),))
            known = dict(self.db.execute("SELECT path, offset FROM files"))
        for path in root.rglob("*.jsonl"):
            try:
                stat = path.stat()
                offset = known.get(str(path), 0)
                if stat.st_mtime < cutoff or stat.st_size == offset:
                    continue
                rows, offset = self._read(path, offset if offset < stat.st_size else 0, first)
            except OSError as exc:
                log.info("Claude Code log skipped: %s", type(exc).__name__)
                continue
            with self._lock, self.db:
                # One reply is logged several times while it streams, and copied when a chat is resumed.
                self.db.executemany("INSERT INTO messages VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE "
                                    "SET tokens=max(tokens, excluded.tokens)", rows)
                self.db.execute("REPLACE INTO files VALUES(?,?)", (str(path), offset))

    @staticmethod
    def _read(path: Path, offset: int, first: date) -> tuple:
        rows = []
        with open(path, "rb") as fh:
            fh.seek(offset)
            for line in fh:
                if not line.endswith(b"\n"):
                    break                           # still being written
                offset += len(line)
                if b'"usage"' not in line or b'"assistant"' not in line:
                    continue
                try:
                    data = json.loads(line)
                    if data.get("type") != "assistant":
                        continue
                    msg, usage = data["message"], data["message"]["usage"]
                    day = core.parse_time(data["timestamp"]).astimezone().date()
                    tokens = sum(int(usage.get(k) or 0) for k in
                                 ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
                    model, key = str(msg.get("model") or ""), str(msg["id"])
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if day >= first and tokens and model and not model.startswith("<"):
                    rows.append((key, day.isoformat(), model, tokens))
        return rows, offset

    def claude_code(self, now: datetime) -> tuple:
        """([(date, tokens)], [(model, tokens)]) for the last days; both empty if there is nothing."""
        days = last_days(now)
        with self._lock:
            by_day = dict(self.db.execute("SELECT day, SUM(tokens) FROM messages GROUP BY day"))
            by_model = self.db.execute("SELECT model, SUM(tokens) FROM messages WHERE day >= ? GROUP BY model "
                                       "ORDER BY 2 DESC", (days[0].isoformat(),)).fetchall()
        if not by_model:
            return [], []
        return ([(d, by_day.get(d.isoformat(), 0)) for d in days], [(model_name(m), t) for m, t in by_model])

    def code_detail(self, now: datetime) -> dict:
        """{date: (replies, [(model, tokens)])} for the last days with any use."""
        with self._lock:
            rows = self.db.execute("SELECT day, model, COUNT(*), SUM(tokens) FROM messages WHERE day >= ? "
                                   "GROUP BY day, model ORDER BY 4 DESC", (last_days(now)[0].isoformat(),)).fetchall()
        out: dict = {}
        for day, model, replies, tokens in rows:
            seen, models = out.get(date.fromisoformat(day), (0, []))
            out[date.fromisoformat(day)] = seen + replies, models + [(model_name(model), tokens)]
        return out
