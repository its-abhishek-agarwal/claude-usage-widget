"""Pure logic: turn the claude.ai usage response into what the widget shows.

No network, no UI, no Windows calls, so everything here is easy to test.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

DEFAULT_WARNING  = 75.0
DEFAULT_CRITICAL = 90.0

SESSION_WINDOW = timedelta(hours=5)
WEEK_WINDOW    = timedelta(days=7)

# Weekly limits the API reports under their own key. Most accounts get null.
LEGACY_WEEKLY = {
    "seven_day_opus":       "Opus",
    "seven_day_sonnet":     "Sonnet",
    "seven_day_omelette":   "Claude Design",
    "seven_day_cowork":     "Cowork",
}

SYMBOLS = {"USD": "$", "EUR": "\u20ac", "GBP": "\u00a3", "INR": "\u20b9", "JPY": "\u00a5"}
ZERO_DECIMAL = {"JPY", "KRW", "VND", "CLP"}


@dataclass
class Limit:
    key: str
    label: str
    pct: float
    resets_at: datetime | None
    window: timedelta


@dataclass
class Credits:
    enabled: bool = False
    used: str | None = None
    limit: str | None = None
    balance: str | None = None
    pct: float | None = None


@dataclass
class Snapshot:
    session: Limit | None = None
    week: Limit | None = None
    extras: list = field(default_factory=list)
    breakdown: list = field(default_factory=list)     # [(name, percent of weekly limit)]
    credits: Credits = field(default_factory=Credits)
    warning: float = DEFAULT_WARNING
    critical: float = DEFAULT_CRITICAL

    def limits(self) -> list:
        return [l for l in (self.session, self.week) if l] + self.extras


# ── Small converters ─────────────────────────────────────────────────────────

def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _num(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


def parse_time(iso) -> datetime | None:
    if not isinstance(iso, str) or not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))   # "Z" fails before Python 3.11
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ── Money ────────────────────────────────────────────────────────────────────

def _exponent(currency: str, exponent) -> int:
    if isinstance(exponent, int) and not isinstance(exponent, bool) and 0 <= exponent <= 6:
        return exponent
    return 0 if currency in ZERO_DECIMAL else 2


def format_money(minor, currency=None, exponent=None) -> str:
    """The API sends minor units: 2000 with exponent 2 is $20.00."""
    cur = (currency or "USD").upper()
    exp = _exponent(cur, exponent)
    amount = Decimal(str(minor)).scaleb(-exp)
    text = f"{abs(amount):,.{exp}f}"
    return ("-" if amount < 0 else "") + SYMBOLS.get(cur, cur + " ") + text


def _money(value, currency=None, exponent=None):
    """Accept {amount_minor, currency, exponent} or a bare minor-unit number.
    Returns (text, value in major units) or None."""
    if isinstance(value, dict):
        currency = value.get("currency") or currency
        exponent = value.get("exponent", exponent)
        value = value.get("amount_minor")
    if _num(value) is None:
        return None
    try:
        exp = _exponent((currency or "USD").upper(), exponent)
        return format_money(value, currency, exponent), Decimal(str(value)).scaleb(-exp)
    except (InvalidOperation, AttributeError):
        return None


def _parse_credits(raw: dict) -> Credits:
    spend, extra = _dict(raw.get("spend")), _dict(raw.get("extra_usage"))
    cur, exp = extra.get("currency"), extra.get("decimal_places")

    used    = _money(spend.get("used"))    or _money(extra.get("used_credits"), cur, exp)
    limit   = _money(spend.get("limit"))   or _money(extra.get("monthly_limit"), cur, exp)
    balance = _money(spend.get("balance"))
    pct = None
    if used and limit and limit[1] > 0:
        pct = float(min(Decimal(100), used[1] / limit[1] * 100))
    return Credits(
        enabled=bool(spend.get("enabled") or extra.get("is_enabled")),
        used=used[0] if used else None,
        limit=limit[0] if limit and limit[1] > 0 else None,
        balance=balance[0] if balance else None,
        pct=pct,
    )


# ── Limits ───────────────────────────────────────────────────────────────────

def _limit(key, label, data, window) -> Limit | None:
    data = _dict(data)
    pct = _num(data.get("utilization"))
    if pct is None:
        pct = _num(data.get("percent"))
    if pct is None:
        return None
    return Limit(key, label, max(0.0, min(100.0, pct)), parse_time(data.get("resets_at")), window)


def _scope_name(scope) -> str | None:
    """Find a readable name inside a limit's scope, whatever its nesting."""
    if isinstance(scope, str):
        return scope.replace("_", " ").title()
    if isinstance(scope, dict):
        for k in ("display_name", "name"):
            if isinstance(scope.get(k), str) and scope[k]:
                return scope[k]
        for v in scope.values():
            if isinstance(v, dict) and _scope_name(v):
                return _scope_name(v)
    return None


def parse_usage(raw) -> Snapshot:
    raw = _dict(raw)
    rows = [r for r in raw.get("limits") or [] if isinstance(r, dict)] \
        if isinstance(raw.get("limits"), list) else []
    by_kind = {r.get("kind"): r for r in rows}

    snap = Snapshot(
        session=_limit("session", "Session", raw.get("five_hour") or by_kind.get("session"), SESSION_WINDOW),
        week=_limit("week", "This week", raw.get("seven_day") or by_kind.get("weekly_all"), WEEK_WINDOW),
        credits=_parse_credits(raw),
    )

    for r in rows:
        if r.get("kind") in ("session", "weekly_all") or r.get("group") != "weekly":
            continue
        name = _scope_name(r.get("scope")) or str(r.get("kind") or "Weekly").replace("_", " ").capitalize()
        lim = _limit("week:" + name, name, r, WEEK_WINDOW)
        if lim:
            snap.extras.append(lim)
    seen = {l.label.lower() for l in snap.extras}
    for key, label in LEGACY_WEEKLY.items():
        lim = _limit("week:" + label, label, raw.get(key), WEEK_WINDOW)
        if lim and label.lower() not in seen:
            snap.extras.append(lim)

    b_rows = _dict(raw.get("seven_day_breakdown")).get("rows")
    for r in b_rows if isinstance(b_rows, list) else []:
        pct = _num(_dict(r).get("percent_of_limit"))
        if pct is not None and (pct > 0 or r.get("key") != "other"):
            snap.breakdown.append((str(r.get("display_name") or r.get("key") or "Other"), pct))

    meter = _dict(raw.get("meter"))
    snap.warning  = _num(meter.get("warning"))  or DEFAULT_WARNING
    snap.critical = _num(meter.get("critical")) or DEFAULT_CRITICAL
    return snap


# ── Text ─────────────────────────────────────────────────────────────────────

def time_until(dt: datetime | None, now: datetime) -> str:
    if dt is None:
        return ""
    secs = int((dt - now).total_seconds())
    if secs <= 0:
        return "now"
    minutes = secs // 60
    d, h, m = minutes // 1440, minutes // 60 % 24, minutes % 60
    if d:
        return f"{d}d {h}h"
    return f"{h}h {m}m" if h else f"{m}m"


def clock(dt: datetime | None, now: datetime) -> str:
    """Local wall-clock text, for example '1:40 PM' or 'Tue 3:30 PM'."""
    if dt is None:
        return ""
    lt, ln = dt.astimezone(), now.astimezone()
    text = f"{lt.hour % 12 or 12}:{lt.minute:02d} {'AM' if lt.hour < 12 else 'PM'}"
    if lt.date() == ln.date():
        return text
    if (lt.date() - ln.date()).days < 7:
        return f"{lt:%a} {text}"
    return f"{lt:%b} {lt.day}, {text}"


def pill_view(snap: Snapshot, now: datetime, choice: str = "auto") -> tuple:
    """(text, percent). `choice` is session, week or auto.
    Auto: the session normally; a nearly full weekly limit takes over."""
    limits = snap.limits()
    if not limits:
        return "No usage yet", 0.0
    show = next((l for l in limits if l.key == choice), limits[0])
    worst = max(limits, key=lambda l: l.pct)
    if choice == "auto" and worst.pct >= snap.critical and worst.pct > show.pct:
        show = worst
    name = "" if show.key == "session" else ("Week " if show.key == "week" else show.label + " ")
    left = time_until(show.resets_at, now)
    return f"{name}{show.pct:.0f}%" + (f" \u00b7 {left}" if left else ""), show.pct


# ── Pace ─────────────────────────────────────────────────────────────────────

def usage_rate(lim: Limit, samples: list, now: datetime) -> float | None:
    """Percent per second, or None if it is too early to say.

    The session uses the last 30 minutes when there is enough history. Otherwise
    it is the average since the window opened.
    """
    if lim.resets_at is None or lim.resets_at <= now:
        return None
    start = lim.resets_at - lim.window
    elapsed = (now - start).total_seconds()
    if elapsed < lim.window.total_seconds() * 0.05:
        return None
    if lim.key == "session":
        recent = [(t, p) for t, p in samples if t >= max(start, now - timedelta(minutes=30))]
        if recent and (now - recent[0][0]).total_seconds() >= 600:
            return max(0.0, lim.pct - recent[0][1]) / (now - recent[0][0]).total_seconds()
    return lim.pct / elapsed


def projected_limit(lim: Limit, samples: list, now: datetime) -> datetime | None:
    """When the limit fills at the current pace, or None if it resets first."""
    rate = usage_rate(lim, samples, now)
    if not rate or not 0 < lim.pct < 100:
        return None
    eta = now + timedelta(seconds=(100 - lim.pct) / rate)
    return eta if eta < lim.resets_at else None


def window_gone(lim: Limit, now: datetime) -> float | None:
    """How much of the limit's window has passed, in percent."""
    if lim.resets_at is None or lim.resets_at <= now:
        return None
    return max(0.0, 100 - (lim.resets_at - now) / lim.window * 100)


# ── Alerts ───────────────────────────────────────────────────────────────────

def _window_id(dt: datetime | None) -> str:
    # The API's reset time wobbles by a second or so; round to 10 minutes.
    return str(round(dt.timestamp() / 600)) if dt else ""


def check_alerts(snap: Snapshot, state: dict, now: datetime) -> list:
    """Return [(title, body)] for newly crossed levels. Updates `state` in place."""
    out = []
    for lim in snap.limits():
        window = _window_id(lim.resets_at)
        prev = _dict(state.get(lim.key))
        level = prev.get("level", 0)
        if prev.get("window") != window:
            if level == 2 and lim.pct < snap.warning:
                out.append((f"{lim.label} limit reset", "You can use Claude again at full allowance."))
            level = 0
        new = 2 if lim.pct >= snap.critical else 1 if lim.pct >= snap.warning else 0
        if new > level:
            left = time_until(lim.resets_at, now)
            out.append((f"{lim.label} at {lim.pct:.0f}%", f"Resets in {left}." if left else "Close to the limit."))
        state[lim.key] = {"window": window, "level": max(level, new)}
    return out


# ── Accounts ─────────────────────────────────────────────────────────────────

def chat_orgs(data) -> list:
    """Only organizations with a Claude plan. API-only ones have no usage page."""
    return [o for o in data if isinstance(o, dict) and o.get("uuid")
            and "chat" in (o.get("capabilities") or [])] if isinstance(data, list) else []


def plan_label(org: dict) -> str:
    caps = [str(c).lower() for c in org.get("capabilities") or []]
    tier = str(org.get("rate_limit_tier") or "").lower()
    if "raven" in caps:
        return str(org.get("raven_type") or "team").capitalize()
    for c in caps:
        if c.startswith("claude_"):
            name = c[len("claude_"):].replace("_", " ").title()
            mult = tier.rsplit("_", 1)[-1]
            return f"{name} {mult}" if mult.endswith("x") and mult[:-1].isdigit() else name
    return "Free"
