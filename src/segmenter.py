"""Turn the rolling text of Windows Live Captions into caption rows.

Live Captions shows a window of recent text that keeps growing, gets revised
and drops old lines off the front. Each call to feed() takes that whole text
and returns updates: (row_id, japanese, translate) where translate=False is
only a live preview of the sentence still being spoken.
"""
from collections import deque
from difflib import SequenceMatcher
import re

EOS = "。？！?!"
_SENTENCE = re.compile(rf"[^{EOS}]*[{EOS}]+")
_SPACE_CJK = re.compile(r"(?<=[^\x00-\x7F]) +(?=[^\x00-\x7F])")
LONG_LINE = 14       # a line break after this many characters ends a sentence
IDLE_SECONDS = 1.2   # translate an unfinished sentence after this much silence
GROW_CHARS = 30      # ...or once it has grown this much since its last translation


def normalize(text):
    lines = [_SPACE_CJK.sub("", line.strip()) for line in text.splitlines()]
    lines = [line for line in lines if line]
    out = ""
    for i, line in enumerate(lines):
        out += line
        if i < len(lines) - 1 and line[-1] not in EOS + "、，,":
            # Japanese captions wrap a lot; a line break after a long unfinished
            # sentence is treated as its end, otherwise as a pause.
            unfinished = re.split(f"[{EOS}]", line)[-1]
            out += "。" if len(unfinished) >= LONG_LINE else "、"
    return out


def split(text):
    sentences = [s.strip() for s in _SENTENCE.findall(text)]
    tail = _SENTENCE.sub("", text).strip()
    return [s for s in sentences if s], tail


def continues(sentence, tail):
    """Is this finished sentence the unfinished tail we were showing?"""
    common = 0
    for x, y in zip(sentence, tail):
        if x != y:
            break
        common += 1
    return common >= min(2, len(tail)) or \
        SequenceMatcher(None, sentence, tail, autojunk=False).ratio() >= 0.5


def similar(a, b):
    if a.startswith(b) or b.startswith(a):
        return True
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.75


class Segmenter:
    def __init__(self):
        self.next_id = 0
        self.seen = deque(maxlen=40)   # (sentence, row_id), newest last
        self.started = False
        self.row = None                # row of the unfinished sentence
        self.tail = ""
        self.changed_at = 0.0
        self.flushed = ""

    def _new_row(self):
        self.next_id += 1
        return self.next_id

    def feed(self, raw, now):
        sentences, tail = split(normalize(raw))
        updates = []
        if not self.started:
            # Do not translate whatever was already on screen before we started.
            self.started = True
            self.seen.extend((s, None) for s in sentences)
            sentences = []
        known = [s for s, _ in self.seen]
        # A sentence whose start scrolled off the front is a suffix of one we already have.
        fresh = [s for s in sentences[-3:] if not any(k.endswith(s) for k in known)]
        for sentence in fresh:
            row = None
            if self.row is not None and self.tail and continues(sentence, self.tail):
                row = self.row
                self.row, self.tail, self.flushed = None, "", ""
            else:
                for old, old_row in list(self.seen)[-4:]:
                    if old_row is not None and similar(sentence, old):
                        row = old_row   # Live Captions revised a finished sentence
                        break
            if row is None:
                row = self._new_row()
            self.seen.append((sentence, row))
            updates.append((row, sentence, True))

        if tail and tail != self.tail:
            if self.row is None:
                self.row = self._new_row()
            self.tail, self.changed_at = tail, now
            updates.append((self.row, tail, False))
        elif not tail:
            self.row, self.tail, self.flushed = None, "", ""

        if self.tail and self.tail != self.flushed and (
                now - self.changed_at >= IDLE_SECONDS
                or len(self.tail) - len(self.flushed) >= GROW_CHARS):
            self.flushed = self.tail
            updates.append((self.row, self.tail, True))
        return updates
