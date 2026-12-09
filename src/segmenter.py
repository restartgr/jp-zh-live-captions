"""Turn the rolling text of Windows Live Captions into caption rows.

Live Captions shows a window of recent text that keeps growing at the end, gets
revised in place and drops old text off the front. feed() takes that whole text
and returns updates (row_id, japanese, translate); translate=False is only a
live preview of the sentence still being spoken.

Rows are tracked by *position*, not by content: each frame is aligned
character by character with the previous one, and a sentence inherits the row
of the old text it overlaps. That way a sentence spoken again later ("はい。"
twice) or a similar neighbour ("火曜日" then "水曜日") gets a new row, while a
real in-place revision keeps its row.
"""
from difflib import SequenceMatcher
import re

EOS = "。？！?!"
_SEGMENT = re.compile(rf"[^{EOS}]+[{EOS}]*|[{EOS}]+")
_SPACE_CJK = re.compile(r"(?<=[^\x00-\x7F]) +(?=[^\x00-\x7F])")
_CONTENT = re.compile(rf"[^\s{EOS}、，,]")
LONG_LINE = 14       # a line break after this many characters ends a sentence
IDLE_SECONDS = 1.2   # translate an unfinished sentence after this much silence
GROW_CHARS = 30      # ...or once it has grown this much since its last translation
WINDOW = 600         # only the newest characters are aligned (keeps feed() fast)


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
    return out[-WINDOW:]


def segments(text):
    """[(start, end, finished)] for each sentence; the last may be unfinished."""
    return [(m.start(), m.end(), text[m.end() - 1] in EOS) for m in _SEGMENT.finditer(text)]


def has_content(text):
    return bool(_CONTENT.search(text))


class Row:
    __slots__ = ("id", "text", "baseline", "sent", "shown", "changed_at")

    def __init__(self, row_id, text, now, baseline=""):
        self.id = row_id
        self.text = text            # full text as Live Captions shows it now
        self.baseline = baseline    # part that was already on screen before we started
        self.sent = ""              # text last queued for translation
        self.shown = ""             # text last sent to the window
        self.changed_at = now

    def visible(self):
        """The part of this row that was spoken after we started listening."""
        if not self.baseline:
            return self.text
        rest = self.text[len(self.baseline):] if len(self.text) > len(self.baseline) else ""
        return rest.lstrip("、，, ") if has_content(rest) else ""


class Segmenter:
    def __init__(self):
        self.next_id = 0
        self.text = None            # previous normalized frame; None before the first
        self.spans = []             # [(start, end, Row)] for the previous frame

    def _row(self, text, now, baseline=""):
        self.next_id += 1
        return Row(self.next_id, text, now, baseline)

    def _match(self, text, segs):
        """For each new segment, the Row of the old text it overlaps most (or None)."""
        owner = [None] * len(self.text)
        for start, end, row in self.spans:
            for i in range(start, end):
                owner[i] = row
        seg_of = [None] * len(text)
        for index, (start, end, _) in enumerate(segs):
            for i in range(start, end):
                seg_of[i] = index
        votes = [{} for _ in segs]
        for a, b, size in self._blocks(text):
            for k in range(size):
                index, row = seg_of[b + k], owner[a + k]
                if index is not None and row is not None:
                    votes[index][row] = votes[index].get(row, 0) + 1
        taken, result = set(), []
        for index, (start, end, _) in enumerate(segs):
            best = None
            for row, count in sorted(votes[index].items(), key=lambda item: -item[1]):
                if row in taken:
                    continue
                if count * 2 >= min(end - start, len(row.text)):
                    best = row
                break
            if best is not None:
                taken.add(best)
            result.append(best)
        return result

    def _blocks(self, text):
        """Matching (old_pos, new_pos, size) blocks between the previous frame and this one.

        Live Captions only appends, revises and drops text from the front, so new
        text can never appear *before* everything that survived. If the general
        diff says it does (it latched onto a sentence that was spoken again), use
        the overlap of the old frame's end with the new frame's start instead.
        """
        blocks = SequenceMatcher(None, self.text, text, autojunk=False).get_matching_blocks()
        first = next((block for block in blocks if block[2]), None)
        if first is None or first[1] <= 2:
            return blocks
        old = self.text
        for k in range(min(len(old), len(text)), 0, -1):
            if old.endswith(text[:k]):
                return [(len(old) - k, 0, k)]
        return blocks

    def feed(self, raw, now):
        text = normalize(raw)
        segs = segments(text)
        updates = []
        if not text and self.text is not None:
            # An empty read is usually a glitch or a pause; keep what we know
            # (including the startup baseline) instead of forgetting it.
            return updates
        if self.text is None:
            # Baseline: everything already on screen when we start is never sent anywhere.
            self.text = text
            self.spans = [(s, e, self._row(text[s:e], now, baseline=text[s:e])) for s, e, _ in segs]
            return updates
        if text == self.text:
            matched = [row for _, _, row in self.spans]
        else:
            matched = self._match(text, segs)
        spans = []
        for index, ((start, end, finished), row) in enumerate(zip(segs, matched)):
            piece = text[start:end]
            if row is None:
                row = self._row(piece, now)
            elif piece != row.text:
                if index == 0 and row.text.endswith(piece):
                    pass    # its beginning scrolled off the front; nothing new was said
                else:
                    row.text, row.changed_at = piece, now
            spans.append((start, end, row))
            visible = row.visible()
            if not visible:
                continue
            if finished:
                if visible != row.sent:
                    row.sent = row.shown = visible
                    updates.append((row.id, visible, True))
            else:
                if visible != row.shown:
                    row.shown = visible
                    updates.append((row.id, visible, False))
                if visible != row.sent and (now - row.changed_at >= IDLE_SECONDS
                                            or len(visible) - len(row.sent) >= GROW_CHARS):
                    row.sent = visible
                    updates.append((row.id, visible, True))
        self.text, self.spans = text, spans
        return updates
