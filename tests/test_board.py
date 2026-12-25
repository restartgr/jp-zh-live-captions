"""Caption board + translation queue, driven by a fake translator. Run: python3 -m unittest discover tests"""
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from board import MAX_PENDING, MAX_ROWS, SKIPPED, Board  # noqa: E402
from transcript import to_text  # noqa: E402


def shown(board):
    board.dirty = True    # read the current state even if nothing changed
    return [(jp, zh) for jp, zh, _, _ in board.snapshot()]


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        self.gen = self.board.start()
        self.stopped = threading.Event()

    def job(self):
        self.stopped.clear()
        timer = threading.Timer(0.05, self.stopped.set)
        timer.start()
        try:
            return self.board.next_job(self.stopped, timeout=0.01)
        finally:
            timer.cancel()

    def test_clear_drops_queue_and_late_results(self):
        b, g = self.board, self.gen
        b.update(g, 1, "一。", True)
        b.update(g, 2, "二。", True)
        in_flight = self.job()                   # row 1 already sent to the translator
        b.clear()
        self.assertEqual(b.pending, {})
        b.translated(*in_flight, "迟到的翻译")      # its answer arrives after clearing
        b.update(g, 2, "二です。", True)           # revision of a cleared row, tagged with the old generation
        b.update(g, 3, "三。", True)               # a row event that was still queued when Clear was clicked
        self.assertEqual(shown(b), [])
        self.assertIsNone(self.job())
        b.update(b.generation, 1, "新しい。", True)  # capture restarted with the new generation
        self.assertEqual(self.job(), (b.generation, 1, "新しい。"))

    def test_stop_then_restart_does_not_mix_sessions(self):
        b, old = self.board, self.gen
        b.update(old, 1, "古い文。", True)
        b.translated(old, 1, "古い文。", "旧句子。")
        b.stop()
        self.assertEqual(b.snapshot(), [])        # window is emptied on stop
        new = b.start()
        b.update(new, 1, "新しい文", False)        # same row id as before
        b.translated(old, 1, "古い文。", "旧句子。")  # late result from the old session
        b.update(old, 2, "古い残り。", True)        # late row from the old capture thread
        self.assertEqual(shown(b), [("新しい文", "…")])

    def test_slow_network_backlog_is_bounded(self):
        b, g = self.board, self.gen
        for i in range(1, 121):
            b.update(g, i, f"文{i}。", True)
        self.assertLessEqual(len(b.pending), MAX_PENDING)
        self.assertEqual(self.job(), (g, 121 - MAX_PENDING, f"文{121 - MAX_PENDING}。"))
        rows = shown(b)
        self.assertEqual(len(rows), MAX_ROWS)
        self.assertEqual(rows[0][1], SKIPPED)    # visible but skipped rows say so

    def test_skipped_revision_does_not_keep_old_translation(self):
        b, g = self.board, self.gen
        b.update(g, 1, "火曜日です。", True)
        job = self.job()
        b.translated(*job, "是星期二。")
        b.update(g, 1, "水曜日です。", True)       # revised; its job is then pushed out by newer speech
        for i in range(2, 3 + MAX_PENDING):
            b.update(g, i, f"文{i}。", True)
        self.assertEqual(shown(b)[0], ("水曜日です。", SKIPPED))
        b.translated(*job, "是星期二。")           # a late duplicate of the old result
        self.assertEqual(shown(b)[0], ("水曜日です。", SKIPPED))

    def test_old_in_flight_result_cannot_overwrite_revision(self):
        b, g = self.board, self.gen
        b.update(g, 1, "火曜日です。", True)
        old_job = self.job()
        b.update(g, 1, "水曜日です。", True)
        new_job = self.job()
        b.translated(*new_job, "是星期三。")
        b.translated(*old_job, "是星期二。")        # slower, older request finishes last
        self.assertEqual(shown(b), [("水曜日です。", "是星期三。")])

    def test_slow_translator_keeps_up_with_live_speech(self):
        b, g = self.board, self.gen
        done, stopped = [], threading.Event()

        def translator():
            while (job := b.next_job(stopped, timeout=0.05)) is not None:
                time.sleep(0.02)                 # each request takes 20 ms
                done.append(job[1])
                b.translated(*job, "译" + job[2])

        worker = threading.Thread(target=translator)
        worker.start()
        for i in range(1, 201):                  # a sentence every 2 ms: 10x faster than translation
            b.update(g, i, f"文{i}。", True)
            time.sleep(0.002)
        time.sleep(0.2)
        stopped.set()
        worker.join()
        self.assertIn(200, done)                 # the newest sentence did get translated
        self.assertLess(len(done), 60)           # without translating the whole backlog

    def test_split_fragment_is_placed_after_its_original_row(self):
        b, g = self.board, self.gen
        b.update(g, 1, "資料を共有します。", True)
        b.update(g, 2, "次に予算について話します。", True)
        b.update(g, 1, "資料を。", True)
        b.update(g, 3, "共有します。", True, after=1)
        self.assertEqual([jp for jp, _ in shown(b)], ["資料を。", "共有します。", "次に予算について話します。"])

    def test_job_is_cancelled_between_dequeue_and_dispatch(self):
        b, g = self.board, self.gen
        b.update(g, 1, "古い文。", True)
        job = self.job()
        b.clear()                                 # user clicks Clear before the request goes out
        self.assertFalse(b.is_current(job[0]))

    def test_old_revision_does_not_push_out_newer_speech(self):
        b, g = self.board, self.gen
        b.update(g, 1, "古い文。", True)
        b.translated(g, *self.job()[1:], "旧")
        for row_id in range(2, 6):
            b.update(g, row_id, f"新しい文{row_id}。", True)      # four newer sentences waiting
        b.update(g, 1, "古い文です。", True)                      # late correction to the old row
        self.assertEqual(list(b.pending), [2, 3, 4, 5])
        self.assertFalse(any(skipped for _, _, _, skipped in b.snapshot()[1:]))

    def test_record_keeps_the_whole_session(self):
        b, g = self.board, self.gen
        for i in range(1, MAX_ROWS + 11):
            b.update(g, i, f"文{i}。", True)
            b.translated(*self.job(), f"句{i}。")
        b.clear()                                 # tidying the screen mid-session keeps the record
        b.update(b.generation, 99, "最後。", True)
        b.stop()
        record = [(jp, zh) for _, jp, zh in b.export()]
        self.assertEqual(len(record), MAX_ROWS + 11)
        self.assertEqual(record[0], ("文1。", "句1。"))
        self.assertEqual(record[-1], ("最後。", ""))
        self.assertTrue(b.unsaved)
        self.assertTrue(to_text(b.export()).endswith("日：最後。\n中：（未翻译）\n"))
        b.clear()                                 # after stopping, Clear discards it
        self.assertEqual((b.export(), b.unsaved), ([], False))

    def test_translation_of_a_row_that_left_the_screen_is_recorded(self):
        b, g = self.board, self.gen
        b.update(g, 1, "一。", True)
        job = self.job()
        for i in range(2, MAX_ROWS + 3):
            b.update(g, i, f"文{i}。", False)
        b.translated(*job, "第一。")
        self.assertEqual(b.export()[0][1:], ("一。", "第一。"))

    def test_revision_of_a_row_that_left_the_screen_does_not_come_back(self):
        b, g = self.board, self.gen
        for i in range(1, MAX_ROWS + 3):
            b.update(g, i, f"文{i}。", False)
        b.update(g, 1, "文一。", True)
        self.assertEqual(shown(b)[-1][0], f"文{MAX_ROWS + 2}。")
        self.assertEqual(b.export()[0][1], "文一。")

    def test_removed_row_leaves_screen_queue_and_record(self):
        b, g = self.board, self.gen
        b.update(g, 1, "はい。", True)
        b.remove(g, 1)
        self.assertEqual((shown(b), dict(b.pending), b.export()), ([], {}, []))

    def test_revision_requeues_once(self):
        b, g = self.board, self.gen
        b.update(g, 1, "火曜日です。", True)
        b.update(g, 1, "水曜日です。", True)
        self.assertEqual(list(b.pending.items()), [(1, "水曜日です。")])


if __name__ == "__main__":
    unittest.main()
