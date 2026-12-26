import sys, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tracker_core as core

NOW = datetime(2026, 12, 24, 7, 0, tzinfo=timezone.utc)
iso = lambda **kw: (NOW + timedelta(**kw)).isoformat()

def raw(**over):
    base = {
        "five_hour": {"utilization": 27.0, "resets_at": iso(hours=2)},
        "seven_day": {"utilization": 56.0, "resets_at": iso(days=5)},
        "seven_day_omelette": None,
        "extra_usage": {"is_enabled": False, "used_credits": None, "monthly_limit": None,
                        "currency": None, "decimal_places": None},
        "limits": [{"kind": "session", "group": "session", "percent": 27, "resets_at": iso(hours=2), "scope": None},
                   {"kind": "weekly_all", "group": "weekly", "percent": 56, "resets_at": iso(days=5), "scope": None}],
        "meter": {"show_from": 70.0, "warning": 75.0, "critical": 90.0},
        "spend": {"used": {"amount_minor": 0, "currency": "USD", "exponent": 2}, "limit": None, "balance": None, "enabled": False},
        "seven_day_breakdown": {"rows": [
            {"key": "claude_code", "display_name": "Claude Code", "percent": 100, "percent_of_limit": 56},
            {"key": "chat", "display_name": "Chats", "percent": 0, "percent_of_limit": 0},
            {"key": "other", "display_name": "Other", "percent": 0, "percent_of_limit": 0}]},
    }
    base.update(over)
    return base

class Money(unittest.TestCase):
    def test_minor_units(self):
        self.assertEqual(core.format_money(2000, "USD", 2), "$20.00")
        self.assertEqual(core.format_money(123456, "INR", 2), "\u20b91,234.56")
        self.assertEqual(core.format_money(2000, "JPY", 0), "\u00a52,000")
        self.assertEqual(core.format_money(2000, "JPY", None), "\u00a52,000")
        self.assertEqual(core.format_money(2000, None, None), "$20.00")
        self.assertEqual(core.format_money(2000, "CHF", 2), "CHF 20.00")
        self.assertEqual(core.format_money(-150, "USD", 2), "-$1.50")

    def test_reported_bug_20_dollars(self):
        c = core.parse_usage(raw(spend=None, extra_usage={"is_enabled": True, "used_credits": 2000,
            "monthly_limit": 5000, "currency": "USD", "decimal_places": 2})).credits
        self.assertEqual((c.used, c.limit, c.pct), ("$20.00", "$50.00", 40.0))

    def test_spend_object_with_balance(self):
        m = lambda n: {"amount_minor": n, "currency": "USD", "exponent": 2}
        c = core.parse_usage(raw(spend={"used": m(2000), "limit": m(5000), "balance": m(1240), "enabled": True})).credits
        self.assertTrue(c.enabled)
        self.assertEqual((c.used, c.limit, c.balance, c.pct), ("$20.00", "$50.00", "$12.40", 40.0))

    def test_no_cap_still_shows_spend(self):
        c = core.parse_usage(raw(spend=None, extra_usage={"is_enabled": True, "used_credits": 2000,
            "monthly_limit": None, "currency": "USD", "decimal_places": 2})).credits
        self.assertEqual((c.used, c.limit, c.pct), ("$20.00", None, None))

    def test_zero_cap_and_junk(self):
        c = core.parse_usage(raw(spend={"used": "junk", "limit": [], "balance": {}, "enabled": True},
            extra_usage={"is_enabled": True, "used_credits": 5, "monthly_limit": 0})).credits
        self.assertEqual((c.used, c.pct, c.balance), ("$0.05", None, None))

class Limits(unittest.TestCase):
    def test_live_shape(self):
        s = core.parse_usage(raw())
        self.assertEqual((s.session.pct, s.week.pct, s.extras), (27.0, 56.0, []))
        self.assertEqual(s.breakdown, [("Claude Code", 56.0), ("Chats", 0.0)])
        self.assertFalse(s.credits.enabled)

    def test_design_only_when_sent(self):
        s = core.parse_usage(raw(seven_day_omelette={"utilization": 12, "resets_at": iso(days=3)}))
        self.assertEqual([(l.label, l.pct) for l in s.extras], [("Claude Design", 12.0)])
        rows = [{"key": "design", "display_name": "Design", "percent_of_limit": 9}]
        self.assertEqual(core.parse_usage(raw(seven_day_breakdown={"rows": rows})).breakdown, [("Design", 9.0)])

    def test_scoped_model_limit(self):
        lim = raw()["limits"] + [{"kind": "weekly_scoped", "group": "weekly", "percent": 80,
            "resets_at": iso(days=5), "scope": {"model": {"display_name": "Fable"}}}]
        s = core.parse_usage(raw(limits=lim))
        self.assertEqual([(l.label, l.pct) for l in s.extras], [("Fable", 80.0)])

    def test_missing_everything(self):
        for r in ({}, {"five_hour": None, "limits": None, "meter": None}, {"five_hour": 3, "limits": [None, 1]}):
            s = core.parse_usage(r)
            self.assertIsNone(s.session); self.assertIsNone(s.week)
            self.assertEqual(core.pill_view(s, NOW), ("No usage yet", 0.0))

    def test_pill_choice(self):
        self.assertEqual(core.pill_view(core.parse_usage(raw()), NOW), ("27% \u00b7 2h 0m", 27.0))
        no_session = raw(five_hour=None, limits=[])
        self.assertEqual(core.pill_view(core.parse_usage(no_session), NOW), ("Week 56% \u00b7 5d 0h", 56.0))
        full = raw(seven_day={"utilization": 96, "resets_at": iso(days=2)})
        full = core.parse_usage(full)
        self.assertEqual(core.pill_view(full, NOW)[0], "Week 96% \u00b7 2d 0h")
        self.assertEqual(core.pill_view(full, NOW, "session"), ("27% \u00b7 2h 0m", 27.0))
        self.assertEqual(core.pill_view(core.parse_usage(raw()), NOW, "week")[0], "Week 56% \u00b7 5d 0h")
        # The chosen limit is missing: show what there is
        self.assertEqual(core.pill_view(core.parse_usage(no_session), NOW, "session")[1], 56.0)

class Time(unittest.TestCase):
    def test_z_suffix_and_junk(self):
        self.assertEqual(core.parse_time("2026-12-24T09:00:00Z"), NOW + timedelta(hours=2))
        self.assertIsNone(core.parse_time("soon")); self.assertIsNone(core.parse_time(None))

    def test_until(self):
        u = lambda **k: core.time_until(NOW + timedelta(**k), NOW)
        self.assertEqual([u(minutes=5), u(hours=2, minutes=3), u(days=1, hours=1), u(seconds=-5)],
                         ["5m", "2h 3m", "1d 1h", "now"])

class Pace(unittest.TestCase):
    lim = lambda self, pct, **k: core.Limit("session", "Session", pct, NOW + timedelta(**k), timedelta(hours=5))
    def test_average_pace_hits_limit(self):     # 60% in 2h -> 40% more takes 1h20m
        self.assertEqual(core.projected_limit(self.lim(60, hours=3), [], NOW), NOW + timedelta(minutes=80))
    def test_safe_pace(self):
        self.assertIsNone(core.projected_limit(self.lim(20, hours=2), [], NOW))
    def test_too_early_or_done(self):
        self.assertIsNone(core.projected_limit(self.lim(9, hours=4, minutes=55), [], NOW))
        self.assertIsNone(core.projected_limit(self.lim(100, hours=2), [], NOW))
    def test_recent_idle_beats_average(self):
        idle = [(NOW - timedelta(minutes=m), 60.0) for m in (28, 14, 0)]
        self.assertIsNone(core.projected_limit(self.lim(60, hours=3), idle, NOW))

class Alerts(unittest.TestCase):
    def snap(self, pct, **k):
        return core.parse_usage(raw(five_hour={"utilization": pct, "resets_at": iso(**(k or {"hours": 2}))}))
    def test_once_per_level_then_reset(self):
        st = {}
        run = lambda p, **k: [t for t, _ in core.check_alerts(self.snap(p, **k), st, NOW)]
        self.assertEqual(run(50), [])
        self.assertEqual(run(76), ["Session at 76%"])
        self.assertEqual(run(77), [])
        self.assertEqual(run(77, hours=2, seconds=1), [])        # API jitter is the same window
        self.assertEqual(run(91), ["Session at 91%"])
        self.assertEqual(run(3, hours=7), ["Session limit reset"])
        self.assertEqual(run(3, hours=7), [])
    def test_startup_high_fires_once(self):
        st = {}
        self.assertEqual(len(core.check_alerts(self.snap(95), st, NOW)), 1)

class Plan(unittest.TestCase):
    def test_labels(self):
        p = lambda caps, **k: core.plan_label({"capabilities": caps, **k})
        self.assertEqual(p(["chat", "claude_pro"]), "Pro")
        self.assertEqual(p(["chat", "claude_max"], rate_limit_tier="default_claude_max_20x"), "Max 20x")
        self.assertEqual(p(["chat", "raven"]), "Team")
        self.assertEqual(p(["chat"]), "Free")
        self.assertEqual(p(None), "Free")
    def test_api_orgs_hidden(self):
        orgs = [{"uuid": "a", "id": 1, "capabilities": ["chat"]}, {"uuid": "b", "id": 2, "capabilities": ["api"]}, {"id": 3}]
        self.assertEqual([o["uuid"] for o in core.chat_orgs(orgs)], ["a"])
        self.assertEqual(core.chat_orgs({"error": 1}), [])

if __name__ == "__main__":
    unittest.main()
