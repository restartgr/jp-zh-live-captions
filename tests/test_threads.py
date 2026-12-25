"""Capture / translation threads with a fake Live Captions reader and translator."""
import sys
import threading
import types
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for name in ("winreg", "credentials", "translator", "tkinter", "tkinter.simpledialog", "tkinter.ttk",
             "tkinter.filedialog", "tkinter.messagebox",
             "uiautomation", "livecaptions"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["tkinter"].simpledialog = sys.modules["tkinter.simpledialog"]
sys.modules["tkinter"].filedialog = sys.modules["tkinter.filedialog"]
sys.modules["tkinter"].messagebox = sys.modules["tkinter.messagebox"]
sys.modules["tkinter"].ttk = sys.modules["tkinter.ttk"]
sys.modules["translator"].translate = lambda *a: ""


class _Init:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


sys.modules["uiautomation"].UIAutomationInitializerInThread = _Init
import app  # noqa: E402
from board import Board  # noqa: E402


class FakeReader:
    """Returns scripted frames; `during_read` runs inside read() for a given call number."""

    def __init__(self, frames, token, during_read=None):
        self.frames, self.token, self.during_read, self.calls = list(frames), token, during_read or {}, 0
        self.closed_after = set()

    def open(self):
        pass

    def alive(self):
        if self.calls in self.closed_after:
            self.closed_after.discard(self.calls)
            return False                    # the user closed the Live Captions window
        return True

    def read(self):
        self.calls += 1
        if self.calls in self.during_read:
            self.during_read[self.calls]()
        if not self.frames:
            self.token.set()
            return ""
        return self.frames.pop(0)

    def hide(self):
        pass

    def show(self):
        pass

    def close(self, quit=False):
        pass


class FakeApp:
    def __init__(self):
        self.board, self.events, self.reader, self.quitting = Board(), [], None, False

    def send(self, token, kind, value):
        self.events.append((kind, value))


class ThreadTest(unittest.TestCase):
    def run_capture(self, frames, during_read, closed_after=()):
        fake = FakeApp()
        fake.board.start()
        token = threading.Event()
        reader = FakeReader(frames, token, {k: (lambda f=f: f(fake)) for k, f in during_read.items()})
        reader.closed_after = set(closed_after)
        sys.modules["livecaptions"].Reader = lambda: reader
        clock = iter(range(0, 10_000, 2)).__next__                  # 2 s per frame: idle flush allowed
        with mock.patch.object(app.time, "monotonic", clock):
            app.App.capture(fake, token, False, "Google")
        for kind, value in fake.events:
            if kind == "row":
                fake.board.update(*value)
            elif kind == "gone":
                fake.board.remove(*value)
        return fake, [text for text in fake.board.pending.values()]

    def test_clear_during_read_does_not_use_stale_sample_as_baseline(self):
        frames = ["会議の前の文です。",                          # 1: first sample (baseline)
                  "会議の前の文です。",                          # 2: read while Clear happens -> discarded
                  "会議の前の文です。社外秘の続きです。",          # 3: after Clear: new baseline
                  "会議の前の文です。社外秘の続きです。新しい話。"]  # 4: real new speech
        # Clear lands while frame 2 is being read, and "社外秘の続きです。" was said before the click.
        fake, queued = self.run_capture(frames, {2: lambda f: f.board.clear()})
        self.assertEqual(queued, ["新しい話。"])

    def test_blank_first_read_after_clear_keeps_old_text_as_baseline(self):
        frames = ["会議の前の文です。社外秘です。",                  # 1: baseline at start
                  "会議の前の文です。社外秘です。",                  # 2: read while Clear happens -> discarded
                  "",                                              # 3: first read after Clear is blank
                  "会議の前の文です。社外秘です。",                  # 4: the same old text comes back
                  "会議の前の文です。社外秘です。新しい話。"]         # 5: real new speech
        fake, queued = self.run_capture(frames, {2: lambda f: f.board.clear()})
        self.assertEqual(queued, ["新しい話。"])

    def test_reopened_window_first_sentence_is_translated(self):
        frames = ["前の会議の話です。",                         # 1: baseline at Start
                  "前の会議の話です。今日の話。",               # 2: new speech
                  "おはようございます。",                     # 3: window was closed and reopened
                  "おはようございます。次の話です。"]
        fake, queued = self.run_capture(frames, {}, closed_after={2})
        rows = [jp for jp, _, _, _ in fake.board.snapshot()]
        self.assertEqual(rows, ["今日の話。", "おはようございます。", "次の話です。"])
        self.assertNotIn("前の会議の話です。", queued)

    def test_sentence_merged_into_its_neighbour_does_not_stick_at_the_bottom(self):
        frames = ["前。",
                  "前。会議を始めます。",
                  "前。会議を始めます。はい。",
                  "前。会議を始めますはい、では。",             # "はい。" merged into the sentence before it
                  "前。会議を始めますはい、では。次の議題です。",
                  "前。会議を始めますはい、では。次の議題です。最新の文です。"]
        fake, _ = self.run_capture(frames, {})
        self.assertEqual([jp for jp, *_ in fake.board.snapshot()],
                         ["会議を始めますはい、では。", "次の議題です。", "最新の文です。"])

    def test_capture_test_restores_clock(self):
        self.run_capture(["文です。"], {})
        self.assertIs(app.time.monotonic, time.monotonic)

    def test_job_dequeued_before_clear_is_never_sent(self):
        sent, board, token = [], Board(), threading.Event()
        generation = board.start()
        board.update(generation, 1, "古い文。", True)
        real_next = board.next_job

        def next_then_clear(stopped):
            job = real_next(stopped, timeout=0.01)
            if job is not None:
                board.clear()                       # Clear lands right after the job was dequeued
            else:
                token.set()
            return job if job is not None else None

        board.next_job = next_then_clear
        fake = types.SimpleNamespace(board=board, send=lambda *a: None)
        stopper = threading.Timer(0.3, token.set)
        stopper.start()
        app.translate = lambda text, *a: sent.append(text) or "译"
        try:
            app.App.translations(fake, token, "key", "", "Google")
        finally:
            stopper.cancel()
        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
