"""Scrolling of the caption area in a real Tk window; skipped where there is no display."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from view import CaptionView  # noqa: E402

try:
    import tkinter as tk
    ROOT = tk.Tk()
except Exception:    # no tkinter, no display, or the stub from test_threads
    ROOT = None


@unittest.skipIf(ROOT is None, "needs a display")
class ViewTest(unittest.TestCase):
    def setUp(self):
        ROOT.geometry("420x200")
        self.bar = tk.Scrollbar(ROOT)
        self.text = tk.Text(ROOT, wrap="char")
        self.bar.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)
        self.view = CaptionView(self.text, self.bar)
        self.text.tag_configure("jp", font=("TkDefaultFont", 11))     # like App.apply_font
        self.text.tag_configure("zh", font=("TkDefaultFont", 18), spacing3=9)
        ROOT.update()

    def tearDown(self):
        self.text.destroy()
        self.bar.destroy()

    def rows(self, first, last):
        return [(f"日本語{i}。" * 12, f"中文{i}。" * 15, True, False) for i in range(first, last)]

    def top(self):
        return self.text.get("@0,0", "@0,0 lineend")

    def test_follows_newest_when_translations_grow_and_window_resizes(self):
        for n in range(1, 60):
            rows = self.rows(max(0, n - 40), n)
            self.view.render(rows[:-1] + [(rows[-1][0], "…", False, False)])
            self.view.render(rows)
            if n == 30:
                ROOT.geometry("330x150")
            ROOT.update()
            self.assertIsNotNone(self.text.dlineinfo("end-1c"), n)

    def test_reading_older_captions_is_not_disturbed(self):
        self.view.render(self.rows(0, 40))
        ROOT.update()
        self.view._scrollbar_moved("41.0")         # row 20, which stays on screen throughout
        before = self.top()
        self.assertFalse(self.view.follow)
        for n in range(1, 6):                    # oldest rows leave while new ones arrive
            self.view.render(self.rows(n, 40 + n))
            ROOT.update()
            self.assertEqual(self.top(), before)
        self.view._scrollbar_moved("moveto", "1.0")
        self.assertTrue(self.view.follow)
        self.view.render(self.rows(6, 46))
        self.assertIsNotNone(self.text.dlineinfo("end-1c"))

    def test_drawn_text_matches_rows(self):
        for rows in (self.rows(0, 5), self.rows(2, 7), self.rows(2, 4) + self.rows(6, 9), [], self.rows(1, 2)):
            self.view.render(rows)
            expected = "".join(f"{jp}\n{zh}\n" for jp, zh, _, _ in rows)
            self.assertEqual(self.text.get("1.0", "end-1c"), expected)


if __name__ == "__main__":
    unittest.main()
