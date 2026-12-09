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
    __slots__ = ("id", "text", "sent", "shown", "changed_at")

    def __init__(self, row_id, text, now):
        self.id = row_id
        self.text = text            # full text as Live Captions shows it now
        self.sent = ""              # text last queued for translation
        self.shown = ""             # text last sent to the window
        self.changed_at = now


class Segmenter:
    def __init__(self):
        self.next_id = 0
        self.text = None            # previous normalized frame; None before the first
        self.spans = []             # [(start, end, Row)] for the previous frame
        # Characters before this index of self.text were on screen when we started
        # (or were revisions of such text) and are never sent anywhere.
        self.cutoff = 0
        # row_id -> id of the row it followed in the frame where it appeared, so a
        # fragment split off an earlier sentence can be shown next to it.
        self.after = {}

    def _row(self, text, now):
        self.next_id += 1
        return Row(self.next_id, text, now)

    def _cutoff(self, blocks, text):
        """Carry the baseline cutoff into the new frame.

        Matched baseline characters stay baseline. So do characters that replace
        baseline characters, and characters inserted *inside* the baseline (e.g.
        punctuation added later): those are revisions of old speech, not new
        speech. A diff may also describe a revision as "delete inside, insert at
        the end", so baseline characters deleted after the first match are
        remembered and offset that many characters inserted at the baseline's end,
        until a matched sentence end shows that old sentence is over. A rewrite
        that replaces old sentence ends covers the new text up to as many sentence
        ends. Only text beyond all of that is new.
        """
        cutoff, debt, seen_match, capped = 0, 0, False, False
        prev_a = prev_b = 0
        for a, b, size in list(blocks) + [(len(self.text), len(text), 0)]:
            if capped:
                break
            old_gap = max(0, min(a, self.cutoff) - prev_a)     # baseline chars without a match
            new_gap = b - prev_b                                # new chars without a match
            if new_gap > 0 and old_gap > 0:                     # replaced
                covered = min(new_gap, old_gap)
                ends = sum(c in EOS for c in self.text[prev_a:prev_a + old_gap])
                if ends:    # a rewritten sentence end: the rewrite runs to the matching new end
                    for i in range(prev_b, b):
                        if text[i] in EOS:
                            ends -= 1
                            if not ends:
                                covered = max(covered, i + 1 - prev_b)
                                break
                if seen_match:
                    debt += max(0, old_gap - covered)
                take = max(0, min(new_gap - covered, debt))
                debt -= take
                cutoff = max(cutoff, prev_b + covered + take)
            elif new_gap > 0 and prev_a < self.cutoff:         # inserted inside the baseline
                inserted = text[prev_b:b]
                end = next((i for i, c in enumerate(inserted) if c in EOS), None)
                if end is not None and not has_content(self.text[prev_a:self.cutoff]) \
                        and has_content(inserted[end + 1:]):
                    # Only the old ending's punctuation is left: the old sentence now ends at
                    # the revised mark (。→？) and what follows is a new sentence, even if the
                    # old 。 gets matched to its end.
                    cutoff = max(cutoff, prev_b + end + 1)
                    capped = True
                    continue
                cutoff = max(cutoff, b)
            elif new_gap > 0 and debt:                          # inserted at the baseline's end
                take = min(new_gap, debt)
                debt -= take
                cutoff = max(cutoff, prev_b + take)
            elif old_gap > 0 and seen_match:                    # deleted inside the baseline
                debt += old_gap
            if size:
                seen_match = True
                if a < self.cutoff:
                    cutoff = max(cutoff, b + min(size, self.cutoff - a))
                    if any(c in EOS for c in self.text[a:min(a + size, self.cutoff)]):
                        debt = 0    # that old sentence ended; deletions in it say nothing about later text
            prev_a, prev_b = max(prev_a, a + size), max(prev_b, b + size)
        return cutoff

    def _match(self, text, segs, blocks):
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
        for a, b, size in blocks:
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
        old = self.text
        blocks = SequenceMatcher(None, old, text, autojunk=False).get_matching_blocks()
        overlap = next((k for k in range(min(len(old), len(text)), 1, -1)   # at least two characters
                        if old.endswith(text[:k])), 0)
        if not overlap or overlap == len(old):
            return blocks           # no scroll overlap, or the old frame simply grew
        first = next((block for block in blocks if block[2]), None)
        if first is None or first[1] > 0:
            return [(len(old) - overlap, 0, overlap)]
        # Both explanations are possible: "the front scrolled away" (overlap) or
        # "text was revised in place" (diff). Pick the one that needs fewer edits:
        # old text after the first match that vanished, plus new text unaccounted for.
        matched_new = sum(size for _, _, size in blocks)
        lost_old = len(old) - first[0] - matched_new
        diff_cost = lost_old + (len(text) - matched_new)
        overlap_cost = len(text) - overlap
        return [(len(old) - overlap, 0, overlap)] if overlap_cost < diff_cost else blocks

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
            self.text, self.cutoff = text, len(text)
            self.spans = [(s, e, self._row(text[s:e], now)) for s, e, _ in segs]
            return updates
        if text == self.text:
            matched, cutoff = [row for _, _, row in self.spans], self.cutoff
        else:
            blocks = self._blocks(text)
            matched, cutoff = self._match(text, segs, blocks), self._cutoff(blocks, text)
        spans = []
        for index, ((start, end, finished), row) in enumerate(zip(segs, matched)):
            piece = text[start:end]
            if row is None:
                row = self._row(piece, now)
                self.after[row.id] = spans[-1][2].id if spans else None
                if len(self.after) > 200:
                    del self.after[next(iter(self.after))]
            elif piece != row.text:
                if index == 0 and row.text.endswith(piece):
                    # Its beginning scrolled off the front; nothing new was said. Keep the
                    # full preview, but an unfinished one still gets its idle translation.
                    spans.append((start, end, row))
                    if not finished and row.shown and row.shown != row.sent \
                            and now - row.changed_at >= IDLE_SECONDS:
                        row.sent = row.shown
                        updates.append((row.id, row.shown, True))
                    continue
                row.text, row.changed_at = piece, now
            spans.append((start, end, row))
            visible = text[max(start, cutoff):end]
            if start < cutoff:
                visible = visible.lstrip("、，, ")
            if not has_content(visible):
                continue    # nothing but punctuation (or nothing new) here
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
        self.text, self.spans, self.cutoff = text, spans, cutoff
        return updates
