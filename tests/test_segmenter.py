"""Simulated Live Captions frames → expected caption rows. Run: python3 -m unittest discover tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from segmenter import Segmenter  # noqa: E402


class Feed:
    def __init__(self):
        self.seg, self.now, self.updates = Segmenter(), 0.0, []

    def __call__(self, text, dt=0.1):
        self.now += dt
        out = self.seg.feed(text, self.now)
        self.updates += out
        return out

    def sent(self):
        return [(row, text) for row, text, translate in self.updates if translate]


class SegmenterTest(unittest.TestCase):
    def test_baseline_is_never_sent(self):
        f = Feed()
        f("前の会議の内容です。社外秘の話を")          # on screen before start
        f("前の会議の内容です。社外秘の話を", 2.0)     # unchanged half sentence, long idle
        self.assertEqual(f.updates, [])
        f("前の会議の内容です。社外秘の話をしました。今日は")
        f("前の会議の内容です。社外秘の話をしました。今日はよろしくお願いします。")
        texts = [t for _, t in f.sent()]
        self.assertNotIn("前の会議の内容です。", texts)
        self.assertFalse(any("社外秘" in t for t in texts))
        self.assertIn("今日はよろしくお願いします。", texts)

    def test_sentence_flow_and_idle_flush(self):
        f = Feed()
        f("")
        f("今日は")
        f("今日はよろしくお願いします。")
        f("今日はよろしくお願いします。では、始めます")
        f("今日はよろしくお願いします。では、始めます", 1.5)
        f("今日はよろしくお願いします。では、始めましょう。")
        self.assertEqual(f.sent(), [(1, "今日はよろしくお願いします。"), (2, "では、始めます"),
                                    (2, "では、始めましょう。")])

    def test_repeated_short_sentence_is_kept(self):
        f = Feed()
        f("")
        f("はい。")
        f("はい。資料を共有します。")
        f("はい。資料を共有します。はい。")
        self.assertEqual([t for _, t in f.sent()], ["はい。", "資料を共有します。", "はい。"])
        self.assertEqual(len({r for r, _ in f.sent()}), 3)

    def test_similar_neighbour_is_a_new_row(self):
        f = Feed()
        f("")
        f("締め切りは来週の火曜日です。")
        f("締め切りは来週の火曜日です。締め切りは来週の水曜日です。")
        sent = f.sent()
        self.assertEqual(len(sent), 2)
        self.assertNotEqual(sent[0][0], sent[1][0])
        self.assertEqual(sent[1][1], "締め切りは来週の水曜日です。")

    def test_in_place_revision_keeps_row(self):
        f = Feed()
        f("")
        f("締め切りは来週の火曜日です。次に")
        f("締め切りは来週の水曜日です。次に")
        sent = f.sent()
        self.assertEqual([t for _, t in sent], ["締め切りは来週の火曜日です。", "締め切りは来週の水曜日です。"])
        self.assertEqual(sent[0][0], sent[1][0])

    def test_front_scroll_is_ignored(self):
        f = Feed()
        f("")
        f("一つ目の文です。二つ目の文です。")
        before = len(f.updates)
        f("目の文です。二つ目の文です。")        # start of the first sentence scrolled away
        f("二つ目の文です。三つ目")
        self.assertFalse(any(t == "目の文です。" for _, t, _ in f.updates[before:]))
        self.assertEqual(f.updates[-1][1:], ("三つ目", False))

    def test_tail_grows_long_without_punctuation(self):
        f = Feed()
        f("")
        f("あ" * 10)
        f("あ" * 45)
        self.assertEqual(f.sent(), [(1, "あ" * 45)])

    def test_empty_read_keeps_startup_baseline(self):
        f = Feed()
        f("社外秘の古い文です。")
        f("")                                    # a transient empty read
        f("社外秘の古い文です。")
        f("社外秘の古い文です。", 2.0)
        self.assertEqual(f.updates, [])
        f("社外秘の古い文です。新しい話。")
        self.assertEqual([t for _, t in f.sent()], ["新しい話。"])

    def test_scroll_plus_repeat_aligns_to_surviving_text(self):
        f = Feed()
        f("")
        f("資料を後で確認します。はい。")
        before = len(f.updates)
        f("はい。資料を後で確認します。")          # first sentence scrolled away, then spoken again
        new = [t for _, t, tr in f.updates[before:] if tr]
        self.assertEqual(new, ["資料を後で確認します。"])

    def test_revision_with_repeated_phrase_keeps_row(self):
        f = Feed()
        f("")
        f("締め切りは来週の火曜日です。締め切りは来週の")
        first = f.sent()[0][0]
        f("締め切りは来週の水曜日です。締め切りは来週の")
        self.assertEqual(f.sent()[-1], (first, "締め切りは来週の水曜日です。"))


if __name__ == "__main__":
    unittest.main()
