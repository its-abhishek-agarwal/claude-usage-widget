import sys, unittest
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tracker_ui as ui

WORK = (0, 0, 1920, 1040)

class Placement(unittest.TestCase):
    def test_panel_stays_on_screen(self):
        size = (400, 500)
        self.assertEqual(ui.panel_position((1700, 1000, 200, 30), size, WORK), (1500, 530))   # grows up and left
        self.assertEqual(ui.panel_position((100, 5, 200, 30), size, WORK), (0, 5))            # top left: grows down
        self.assertEqual(ui.panel_position((2000, 5, 200, 30), size, (1920, 0, 3840, 1040)), (1920, 5))

    def test_off_screen_is_detected(self):
        self.assertIsNone(ui.work_area(-90000, -90000, nearest=False))
        self.assertIsNotNone(ui.work_area(-90000, -90000))

    def test_tray_icon(self):
        for pct in (None, 0, 5, 62, 100):
            self.assertEqual(ui.tray_image(pct, ui.GREEN).size, (64, 64))

class Drawn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        cls.root = tk.Tk()
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def test_measured_width_is_the_drawn_width(self):
        # Bold values are placed after measured text, so a wrong width makes them overlap.
        for scale in (1.0, 1.25, 1.5, 2.0):
            panel = ui.Panel(self.root, scale, {})
            for family in (ui.FONT, ui.BOLD):
                text = "At this pace, you'll hit the limit by "
                box = panel.cv.bbox(panel.text(0, 0, text, 11, family=family))
                self.assertAlmostEqual(panel.measure(text, 11, family) * scale, box[2] - box[0], delta=3)

    def test_breakdown_fits_and_wraps(self):
        panel = ui.Panel(self.root, 1.0, {})
        width = ui.PANEL_W - 44
        three = [("Claude Code", 51), ("Chats", 9), ("Cowork", 3)]
        self.assertEqual(panel._breakdown(three, 22, 0, width), 17)
        self.assertEqual(panel._breakdown(three + [("Design", 18), ("A much longer product", 2)], 22, 0, width) % 17, 0)
        box = panel.cv.bbox("all")
        self.assertTrue(box[0] >= 20 and box[2] <= 22 + width + 3, box)
        self.assertEqual(panel._breakdown([("Chats", 9)], 22, 0, width), 17)

    def test_loading_says_why_it_waits(self):
        pill, now = ui.Pill(self.root, 1.0, *[None] * 4), datetime.now(timezone.utc)
        shown = lambda: [pill.cv.itemcget(i, "text") for i in pill.cv.find_all() if pill.cv.type(i) == "text"][0]
        pill.render(ui.View(now))
        self.assertEqual(shown(), "Loading\u2026")
        pill.render(ui.View(now, status="Blocked by claude.ai", stale=True))
        self.assertEqual(shown(), "Blocked by claude.ai")

    def test_bar_details(self):
        self.assertEqual(ui.Drawer._week_rows(21.4, 11.1), [("Of the weekly limit", "21%"), ("Your daily average", "11%")])
        self.assertEqual(ui.Drawer._week_rows(None, 11), [("Not recorded, the widget was not running", "")])
        self.assertEqual(ui.Drawer._code_rows(0, 0, []), [("No Claude Code use", "")])
        self.assertEqual(ui.Drawer._code_rows(2_000_000, 1234, [("Opus 5.6", 1_990_000), ("Haiku 4.5", 10_000)]), [
            ("Tokens", "2M"), ("Replies", "1,234"), ("Opus 5.6", "2M \u00b7 100%"), ("Haiku 4.5", "10K \u00b7 <1%")])

    def test_details_stay_on_screen(self):
        tip = ui.Tip(self.root, 1.0)
        left, top, right, bottom = ui.work_area(0, 0)
        for cx, at in ((right - 2, bottom - 100), (left + 2, top + 5)):
            tip.show_at("bar", "Monday, 21 Dec", [("Of the weekly limit", "21%")], cx, at, at + 60)
            tip.win.update()
            x, y, w, h = tip.rect()
            self.assertTrue(left <= x and x + w <= right and y >= top, (x, y, w, h))
            self.assertTrue(y + h <= at or y >= at + 60)        # never over the bar
        tip.hide()

if __name__ == "__main__":
    unittest.main()
