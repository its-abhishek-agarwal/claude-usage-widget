import json, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tracker_core as core
import tracker_insights as ins

NOW = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
RESET = NOW + timedelta(days=3)

def week(pct, resets=RESET):
    return core.Limit("week", "This week", pct, resets, core.WEEK_WINDOW)

def reply(id, tokens, when=NOW, model="claude-opus-5-6", kind="assistant"):
    return json.dumps({"type": kind, "timestamp": when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                       "message": {"id": id, "model": model, "usage": {
                           "input_tokens": tokens, "output_tokens": 0, "cache_creation_input_tokens": 0,
                           "cache_read_input_tokens": 999999}}}) + "\n"

class WeekPerDay(unittest.TestCase):
    def setUp(self):
        self.log = ins.UsageLog(None)

    def used(self, now=NOW):
        return [u for _, u in self.log.week_by_day("a", now)]

    def test_counts_only_what_it_saw(self):
        for pct in (40, 43, 43, 48):
            self.log.record("a", week(pct), NOW)
        self.assertEqual(self.used(), [None] * 6 + [8])

    def test_new_week_and_wobbling_reset_time(self):
        self.log.record("a", week(90), NOW)
        self.log.record("a", week(92, RESET + timedelta(seconds=2)), NOW)
        self.log.record("a", week(5, RESET + timedelta(days=7)), NOW)
        self.assertEqual(self.used()[-1], 7)

    def test_days_and_accounts_are_separate(self):
        self.log.record("a", week(10), NOW - timedelta(days=1))
        self.log.record("a", week(14), NOW - timedelta(days=1))
        self.log.record("a", week(15), NOW)
        self.log.record("b", week(80), NOW)
        self.assertEqual(self.used()[-2:], [4, 1])

    def test_damaged_file_starts_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "usage.db"
            p.write_bytes(b"not a database" * 100)
            log = ins.UsageLog(p)
            log.record("a", week(1), NOW)
            log.db.close()

class ClaudeCode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "p" / "sub").mkdir(parents=True)
        self.file = self.root / "p" / "sub" / "a.jsonl"
        self.log = ins.UsageLog(None)
        self.addCleanup(self.tmp.cleanup)

    def scan(self):
        self.log.scan_claude_code(self.root, NOW)
        days, models = self.log.claude_code(NOW)
        return [t for _, t in days], models

    def test_counts_each_reply_once(self):
        self.file.write_text(reply("m1", 10) + reply("m1", 30) + reply("m2", 5, model="claude-haiku-4-5-20251001")
                             + reply("m3", 7, kind="user") + "{broken \"usage\" \"assistant\"\n"
                             + reply("old", 99, NOW - timedelta(days=9)) + reply("s", 9, model="<synthetic>"), "utf-8")
        (self.root / "p" / "copy.jsonl").write_text(reply("m1", 30), "utf-8")
        days, models = self.scan()
        self.assertEqual(days[-1], 35)
        self.assertEqual(models, [("Opus 5.6", 30), ("Haiku 4.5", 5)])

    def test_reads_only_what_was_added(self):
        self.file.write_text(reply("m1", 10) + reply("m2", 1)[:-9], "utf-8")     # last line still being written
        self.assertEqual(self.scan()[0][-1], 10)
        self.file.write_text(reply("m1", 10) + reply("m2", 1) + reply("m3", 4, NOW - timedelta(days=2)), "utf-8")
        self.assertEqual(self.scan()[0][-3:], [4, 0, 11])

    def test_detail_of_each_day(self):
        self.file.write_text(reply("m1", 10) + reply("m1", 30) + reply("m2", 20) + reply("m3", 5, model="claude-haiku-4-5")
                             + reply("m4", 7, NOW - timedelta(days=1)), "utf-8")
        self.scan()
        today = NOW.date()
        self.assertEqual(self.log.code_detail(NOW), {today: (3, [("Opus 5.6", 50), ("Haiku 4.5", 5)]),
                                                     today - timedelta(days=1): (1, [("Opus 5.6", 7)])})

    def test_nothing_there(self):
        self.assertEqual(self.scan(), ([], []))
        self.log.scan_claude_code(self.root / "missing", NOW)

class Text(unittest.TestCase):
    def test_numbers(self):
        for n, text in ((0, "0"), (950, "950"), (1000, "1K"), (12345, "12.3K"), (999_960, "1M"), (340_400, "340K"), (2_500_000, "2.5M")):
            self.assertEqual(ins.short_number(n), text)

    def test_model_names(self):
        for m, text in (("claude-fable-5-2", "Fable 5.2"), ("claude-opus-5-6[1m]", "Opus 5.6"), ("claude-opus-5", "Opus 5")):
            self.assertEqual(ins.model_name(m), text)

    def test_window_gone(self):
        self.assertAlmostEqual(core.window_gone(week(1), NOW), 400 / 7)
        self.assertIsNone(core.window_gone(week(1, None), NOW))

if __name__ == "__main__":
    unittest.main()
