"""Caption rows on screen plus the queue of rows waiting for translation.

No Tk here, so it can be tested anywhere. start(), stop(), clear(), update()
and translated() run on the UI thread; next_job() runs on the translation
thread; the capture thread only reads `generation`.

Every start, stop and clear begins a new *generation*. Rows, queued jobs and
translations are tagged with the generation they belong to, and anything from
an older one is dropped. The capture thread restarts its segmenter when the
generation changes, so whatever Live Captions showed at that moment becomes
the new baseline and is never sent.
"""
from collections import OrderedDict
import threading

MAX_ROWS = 40      # rows kept on screen
MAX_PENDING = 4    # untranslated rows allowed to wait; older ones are skipped
SKIPPED = "（网络较慢，已跳过这句）"


class Board:
    def __init__(self):
        self.rows = OrderedDict()      # row_id -> row dict, see _row()
        self.pending = OrderedDict()   # row_id -> japanese text, oldest first
        self.lock = threading.Condition()
        self.generation = 0
        self.active = False
        self.dirty = True

    @staticmethod
    def _row():
        # jp: shown Japanese; queued: last text sent for translation;
        # zh / zh_for: latest translation and the Japanese it belongs to.
        return {"jp": "", "queued": "", "zh": "", "zh_for": "", "final": False, "skipped": False}

    def _next_generation(self, active):
        self.generation += 1
        self.active = active
        self.rows.clear()
        self.pending.clear()
        self.dirty = True
        self.lock.notify_all()
        return self.generation

    # ----- sessions (UI thread) -----
    def start(self):
        """Begin captioning with an empty screen and queue; return the generation."""
        with self.lock:
            return self._next_generation(True)

    def stop(self):
        """End captioning: empty the screen and queue (nothing lingers for screen sharing)."""
        with self.lock:
            self._next_generation(False)

    def clear(self):
        """Empty the screen and drop queued translations; captioning continues if active."""
        with self.lock:
            self._next_generation(self.active)

    # ----- caption updates (UI thread) -----
    def is_current(self, generation):
        """Is work from this generation still wanted? Checked right before a request goes out."""
        with self.lock:
            return generation == self.generation and self.active

    def update(self, generation, row_id, jp, translate, after=None):
        """after: the row this one followed when it appeared (a sentence split off an earlier row)."""
        with self.lock:
            if generation != self.generation or not self.active:
                return
            row = self.rows.get(row_id)
            if row is None:
                row = self.rows[row_id] = self._row()
                if after in self.rows and next(reversed(self.rows)) != after:
                    self._place_after(row_id, after)
            row["jp"] = jp
            if translate:
                row["final"], row["skipped"], row["queued"] = True, False, jp
                self.pending[row_id] = jp
                self.pending.move_to_end(row_id)
            while len(self.rows) > MAX_ROWS:
                old_id, _ = self.rows.popitem(last=False)
                self.pending.pop(old_id, None)       # scrolled away: no point translating it
            while len(self.pending) > MAX_PENDING:
                # Drop the job for the earliest caption on screen, not the one queued
                # first: a late correction to an old row must not push out newer speech.
                order = {key: index for index, key in enumerate(self.rows)}
                old_id = min(self.pending, key=lambda key: order.get(key, -1))
                del self.pending[old_id]
                old = self.rows.get(old_id)
                if old is not None and old["zh_for"] != old["queued"]:
                    old["skipped"] = True            # its current text will not be translated
            self.dirty = True
            self.lock.notify()

    def translated(self, generation, row_id, text, zh):
        """Show a translation, unless the row moved on to a newer text meanwhile."""
        with self.lock:
            row = self.rows.get(row_id) if generation == self.generation else None
            if row is None or text != row["queued"]:
                return
            row["zh"], row["zh_for"], row["skipped"] = zh, text, False
            self.dirty = True

    def _place_after(self, row_id, after):
        ids = list(self.rows)
        ids.remove(row_id)
        ids.insert(ids.index(after) + 1, row_id)
        for key in ids:
            self.rows.move_to_end(key)

    # ----- translation thread -----
    def next_job(self, stopped, timeout=0.5):
        """Oldest queued (generation, row_id, text); None once `stopped` is set."""
        with self.lock:
            while True:
                if stopped.is_set():
                    return None
                if self.pending:
                    row_id, text = self.pending.popitem(last=False)
                    return self.generation, row_id, text
                self.lock.wait(timeout)

    # ----- display -----
    def snapshot(self):
        """[(jp, zh_or_placeholder, final, skipped)] if anything changed since last call, else None."""
        with self.lock:
            if not self.dirty:
                return None
            self.dirty = False
            out = []
            for r in self.rows.values():
                if r["skipped"]:
                    zh = SKIPPED
                else:
                    zh = r["zh"] or "…"
                out.append((r["jp"], zh, r["final"], r["skipped"]))
            return out
