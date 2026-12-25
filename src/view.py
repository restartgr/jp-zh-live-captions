"""The scrolling caption area: draws rows into a Tk Text and follows the newest one.

Whether to follow is remembered in `follow` and only changed by the user scrolling.
It is never guessed from the scroll position after a redraw: Tk measures wrapped
lines in the background, so that position is briefly wrong. Only rows that changed
are touched, so someone reading older captions keeps their place.
"""
from difflib import SequenceMatcher

LINES_PER_ROW = 2    # Japanese, then Chinese


class CaptionView:
    def __init__(self, text, scrollbar):
        self.text, self.scrollbar = text, scrollbar
        self.rows = []          # rows as drawn: (jp, zh, final, skipped)
        self.follow = True
        # Every caption has its own font; this one only sizes the empty last line Tk always keeps.
        text.config(yscrollcommand=scrollbar.set, font=("Microsoft YaHei UI", 1))
        scrollbar.config(command=self._scrollbar_moved)
        # Bindings on the widget run before Tk scrolls, so look at the result afterwards.
        for event in ("<MouseWheel>", "<B1-Motion>", "<ButtonRelease-1>", "<KeyPress>"):
            text.bind(event, lambda _: text.after_idle(self._user_scrolled), add="+")
        text.bind("<Configure>", lambda _: text.after_idle(self.keep_up), add="+")

    def _scrollbar_moved(self, *args):
        self.text.yview(*args)
        self._user_scrolled()

    def _user_scrolled(self):
        self.follow = self._end_visible()

    def _end_visible(self):
        self.text.update_idletasks()
        return self.text.dlineinfo("end-1c") is not None

    def keep_up(self):
        """Go to the newest caption, unless the user scrolled up to read older ones."""
        if self.follow:
            self.text.see("end")

    def render(self, rows):
        changes = SequenceMatcher(None, self.rows, rows, autojunk=False).get_opcodes()
        self.text.config(state="normal")
        for kind, old_start, old_end, new_start, new_end in reversed(changes):    # bottom up: line numbers stay valid
            if kind == "equal":
                continue
            at = f"{old_start * LINES_PER_ROW + 1}.0"
            self.text.delete(at, f"{old_end * LINES_PER_ROW + 1}.0")
            pieces = []
            for jp, zh, final, skipped in rows[new_start:new_end]:
                pieces += [jp + "\n", ("jp",) if final else ("jp", "live"),
                           " ".join(zh.splitlines()) + "\n", ("zh", "skipped") if skipped else ("zh",)]
            if pieces:
                self.text.insert(at, *pieces)
        self.text.config(state="disabled")
        self.rows = list(rows)
        if not rows:
            self.follow = True      # emptied by Clear/Stop: start following again
        self.keep_up()
