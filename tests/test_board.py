"""Caption board + translation queue, driven by a fake translator. Run: python3 -m unittest discover tests"""
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from board import MAX_PENDING, MAX_ROWS, SKIPPED, Board  # noqa: E402


def zh_of(board):
    return {jp: zh for jp, zh, _, _ in (board.snapshot() or [])}


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        self.session = self.board.start()
        self.stopped = threading.Event()

    def job(self):
        return self.board.next_job(self.session, self.stopped, timeout=0.01)

    def test_clear_drops_queue_and_late_results(self):
        b, s = self.board, self.session
        b.update(s, 1, "一。", True)
        b.update(s, 2, "二。", True)
        in_flight = self.job()                  # row 1 already sent to the translator
        b.clear()
        self.assertEqual(b.pending, {})
        b.translated(s, *in_flight[:1], "迟到的翻译")  # its answer arrives after clearing
        b.update(s, 2, "二です。", True)         # a revision of a cleared row
        self.assertEqual(zh_of(b), {})
        b.update(s, 3, "三。", True)             # new speech still works
        self.assertEqual(self.job(), (3, "三。"))

    def test_stop_then_restart_does_not_mix_sessions(self):
        b, old = self.board, self.session
        b.update(old, 1, "古い文。", True)
        b.translated(old, 1, "旧句子。")
        b.stop()
        self.assertEqual(b.snapshot(), [])       # window is emptied on stop
        new = b.start()
        b.update(new, 1, "新しい文", False)       # same row id as before
        b.translated(old, 1, "旧句子。")          # late result from the old session
        b.update(old, 2, "古い残り。", True)       # late row from the old capture thread
        rows = b.snapshot()
        self.assertEqual(rows, [("新しい文", "…", False, False)])
        self.assertIsNone(b.next_job(old, self.stopped, timeout=0.01))

    def test_slow_network_backlog_is_bounded(self):
        b, s = self.board, self.session
        for i in range(1, 121):
            b.update(s, i, f"文{i}。", True)
        self.assertLessEqual(len(b.pending), MAX_PENDING)
        self.assertEqual(self.job(), (121 - MAX_PENDING, f"文{121 - MAX_PENDING}。"))
        rows = b.snapshot()
        self.assertEqual(len(rows), MAX_ROWS)
        self.assertEqual(rows[0][1], SKIPPED)    # visible but skipped rows say so

    def test_slow_translator_keeps_up_with_live_speech(self):
        b, s = self.board, self.session
        done = []

        def translator():
            while (job := b.next_job(s, self.stopped, timeout=0.05)) is not None:
                time.sleep(0.02)                 # each request takes 20 ms
                done.append(job[0])
                b.translated(s, job[0], "译" + job[1])

        worker = threading.Thread(target=translator)
        worker.start()
        for i in range(1, 201):                  # a sentence every 2 ms: 10x faster than translation
            b.update(s, i, f"文{i}。", True)
            time.sleep(0.002)
        time.sleep(0.2)
        self.stopped.set()
        worker.join()
        self.assertIn(200, done)                 # the newest sentence did get translated
        self.assertLess(len(done), 60)           # without translating the whole backlog

    def test_revision_requeues_once(self):
        b, s = self.board, self.session
        b.update(s, 1, "火曜日です。", True)
        b.update(s, 1, "水曜日です。", True)
        self.assertEqual(list(b.pending.items()), [(1, "水曜日です。")])


if __name__ == "__main__":
    unittest.main()
