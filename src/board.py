"""Caption rows on screen plus the queue of rows waiting for translation.

No Tk here, so it can be tested anywhere. update(), clear(), translated() and
the session calls run on the UI thread; next_job() runs on the translation
thread and blocks until there is work.

Every start of captioning is a new *session*. Row ids restart at 1 in each
session, so anything tagged with an older session (late translations, rows
from a stopping capture thread) is dropped.
"""
from collections import OrderedDict
import threading

MAX_ROWS = 40      # rows kept on screen
MAX_PENDING = 4    # untranslated rows allowed to wait; older ones are skipped
SKIPPED = "（网络较慢，已跳过这句）"


class Board:
    def __init__(self):
        self.rows = OrderedDict()      # row_id -> {"jp", "zh", "final", "skipped"}
        self.pending = OrderedDict()   # row_id -> japanese text, oldest first
        self.lock = threading.Condition()
        self.session = 0
        self.active = False
        self.floor = 0                 # rows with id <= floor were cleared; ignore them
        self.max_id = 0
        self.dirty = True

    # ----- sessions -----
    def start(self):
        """Begin a new session with an empty screen and queue; return its number."""
        with self.lock:
            self.session += 1
            self.active = True
            self._reset()
            return self.session

    def stop(self):
        """End the session: empty the screen and the queue (nothing lingers for screen sharing)."""
        with self.lock:
            self.session += 1          # late results of the old session no longer match
            self.active = False
            self._reset()
            self.lock.notify_all()

    def _reset(self):
        self.rows.clear()
        self.pending.clear()
        self.floor = self.max_id = 0
        self.dirty = True

    def clear(self):
        """Empty the screen and drop queued (not yet sent) translations of what was shown."""
        with self.lock:
            self.rows.clear()
            self.pending.clear()
            self.floor = self.max_id
            self.dirty = True

    # ----- caption updates (UI thread) -----
    def update(self, session, row_id, jp, translate):
        with self.lock:
            if session != self.session or not self.active or row_id <= self.floor:
                return
            self.max_id = max(self.max_id, row_id)
            row = self.rows.get(row_id)
            if row is None:
                row = self.rows[row_id] = {"jp": "", "zh": "", "final": False, "skipped": False}
            row["jp"] = jp
            if translate:
                row["final"], row["skipped"] = True, False
                self.pending[row_id] = jp
                self.pending.move_to_end(row_id)
            while len(self.rows) > MAX_ROWS:
                old_id, _ = self.rows.popitem(last=False)
                self.pending.pop(old_id, None)       # scrolled away: no point translating it
            while len(self.pending) > MAX_PENDING:
                old_id, _ = self.pending.popitem(last=False)
                if old_id in self.rows and not self.rows[old_id]["zh"]:
                    self.rows[old_id]["skipped"] = True
            self.dirty = True
            self.lock.notify()

    def translated(self, session, row_id, zh):
        with self.lock:
            if session != self.session or row_id <= self.floor or row_id not in self.rows:
                return
            row = self.rows[row_id]
            row["zh"], row["skipped"] = zh, False
            self.dirty = True

    # ----- translation thread -----
    def next_job(self, session, stopped, timeout=0.5):
        """Oldest queued (row_id, text) of this session; None once the session is over."""
        with self.lock:
            while True:
                if stopped.is_set() or session != self.session:
                    return None
                if self.pending:
                    return self.pending.popitem(last=False)
                self.lock.wait(timeout)

    # ----- display -----
    def snapshot(self):
        """[(jp, zh_or_placeholder, final, skipped)] if anything changed since last call, else None."""
        with self.lock:
            if not self.dirty:
                return None
            self.dirty = False
            return [(r["jp"], r["zh"] or (SKIPPED if r["skipped"] else "…"), r["final"], r["skipped"])
                    for r in self.rows.values()]
