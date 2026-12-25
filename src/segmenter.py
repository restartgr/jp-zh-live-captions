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

Privacy: every sentence already on screen when we start (or after Clear) is
private, including one that is still being spoken. A private row is never shown
or sent, whatever Live Captions later revises it into, and so is a sentence split
off it or a rewrite that runs on from its unfinished end. Only sentences that
begin after that are translated. The price is that the sentence being spoken at
the moment of Start/Clear gets no translation.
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
    return _normalize(text)[0]


def _normalize(text):
    """(text, positions of the 。 that only stand for a line wrap)."""
    lines = [_SPACE_CJK.sub("", line.strip()) for line in text.splitlines()]
    lines = [line for line in lines if line]
    out, wraps = "", []
    for i, line in enumerate(lines):
        out += line
        if i < len(lines) - 1 and line[-1] not in EOS + "、，,":
            # Japanese captions wrap a lot; a line break after a long unfinished
            # sentence is treated as its end, otherwise as a pause.
            unfinished = re.split(f"[{EOS}]", line)[-1]
            if len(unfinished) >= LONG_LINE:
                wraps.append(len(out))
                out += "。"
            else:
                out += "、"
    drop = max(0, len(out) - WINDOW)
    return out[drop:], {pos - drop for pos in wraps if pos >= drop}


def segments(text):
    """[(start, end, finished)] for each sentence; the last may be unfinished."""
    return [(m.start(), m.end(), text[m.end() - 1] in EOS) for m in _SEGMENT.finditer(text)]


def has_content(text):
    return bool(_CONTENT.search(text))


def _bare(text):
    """Only the content characters (no punctuation or spaces)."""
    return "".join(_CONTENT.findall(text))


class Row:
    __slots__ = ("id", "text", "sent", "shown", "changed_at", "private", "finished", "returned")

    def __init__(self, row_id, text, now, private=False, finished=False):
        self.id = row_id
        self.private = private      # on screen at Start/Clear (or split off such a row): never sent
        self.finished = finished    # ended with a sentence mark in the previous frame
        self.returned = False       # old text that came back at the front: never shown or sent
        self.text = text            # full text as Live Captions shows it now
        self.sent = ""              # text last queued for translation
        self.shown = ""             # text last sent to the window
        self.changed_at = now


class Segmenter:
    def __init__(self, first_id=0):
        self.next_id = first_id     # row ids continue across a restart of alignment
        self.text = None            # previous normalized frame; None before the first
        self.spans = []             # [(start, end, Row)] for the previous frame
        # row_id -> id of the row it followed in the frame where it appeared, so a
        # fragment split off an earlier sentence can be shown next to it. None when no
        # known sentence came after it: that is new speech and belongs at the bottom.
        self.after = {}
        self.before = {}            # row_id -> id of the next known row, used when `after` is not on screen
        self.gone = []              # row ids the last feed() found merged away or taken back

    def _row(self, text, now, private=False, finished=False):
        self.next_id += 1
        return Row(self.next_id, text, now, private, finished)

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

    def _from_private(self, text, blocks):
        """For each new character: is it a matched copy of a character of a private row?"""
        private_old = [False] * len(self.text)
        for start, end, row in self.spans:
            if row.private:
                private_old[start:end] = [True] * (end - start)
        result = [False] * len(text)
        prev_a = prev_b = 0
        owed = False    # private words were deleted and nothing has replaced them yet
        for a, b, size in list(blocks) + [(len(self.text), len(text), 0)]:
            deleted_private = any(private_old[i] and has_content(self.text[i]) for i in range(prev_a, a))
            if b > prev_b and (owed or (a > prev_a and any(private_old[prev_a:a]))):
                # Private text was replaced, here or by a diff that matched its 。 to an
                # earlier break ("よんごろく。" → "。456。"): the replacement is a revision
                # of it. New speech only ever arrives at the end, so a replacement with
                # matched text after it is a revision all the way ("090。1234"); at the
                # end, it runs to the first sentence end and anything after is new.
                stop = b
                if b == len(text):
                    stop = next((i + 1 for i in range(prev_b, b) if text[i] in EOS), b)
                result[prev_b:stop] = [True] * (stop - prev_b)
                # A replacement much shorter than the private words it replaced may go
                # on after the next 。 ("ゼロキュウゼロイチニサンヨン" → "090。1234").
                words_old = sum(has_content(self.text[i]) for i in range(prev_a, a))
                words_new = sum(has_content(text[i]) for i in range(prev_b, stop))
                owed = words_new * 2 < words_old
            elif deleted_private:
                owed = True
            if size and any(has_content(self.text[i]) for i in range(a, a + size)):
                owed = False    # words lined up again after the deletion: it was only a deletion
            result[b:b + size] = private_old[a:a + size]
            prev_a, prev_b = max(prev_a, a + size), max(prev_b, b + size)
        return result

    @staticmethod
    def _mostly(text, start, end, flags):
        """Are at least half of this sentence's content characters copies of private text?"""
        content = [i for i in range(start, end) if has_content(text[i])]
        return bool(content) and sum(flags[i] for i in content) * 2 >= len(content)

    @staticmethod
    def _touches(text, start, end, flags):
        """Does this sentence contain any content character copied from private text?"""
        return any(flags[i] and has_content(text[i]) for i in range(start, end))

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
        if first is None or (first[1] > 0 and first[0] == 0 and has_content(text[:first[1]])):
            # New text *before* all of the old text can't be an insertion at the front:
            # the front scrolled away and a sentence was spoken again.
            return [(len(old) - overlap, 0, overlap)]
        # Both explanations are possible: "the front scrolled away" (overlap) or
        # "text was revised in place" (diff, which may also revise the very first
        # characters). Pick the one that needs fewer edits: old text after the first
        # match that vanished, plus new text unaccounted for.
        matched_new = sum(size for _, _, size in blocks)
        lost_old = len(old) - first[0] - matched_new
        diff_cost = lost_old + (len(text) - matched_new)
        overlap_cost = len(text) - overlap
        return [(len(old) - overlap, 0, overlap)] if overlap_cost < diff_cost else blocks

    def _merged_away(self, text, kept):
        """Ids of shown rows whose sentence disappeared from the middle or end of the text.

        Rows before the first surviving one just scrolled off the front and stay on
        screen. So does a finished sentence whose words are nowhere in the new text:
        better an outdated line than losing a translation someone is reading.
        """
        ids, survivor, words = [], False, _bare(text)
        for _, _, row in self.spans:
            if id(row) in kept:
                survivor = True
            elif survivor and row.shown and (not row.finished or _bare(row.text) in words):
                ids.append(row.id)
        return ids

    def feed(self, raw, now):
        self.gone = []
        text, wraps = _normalize(raw)
        segs = segments(text)
        updates = []
        if not text and self.text is not None:
            # An empty read is usually a glitch or a pause; keep what we know
            # (including the startup baseline) instead of forgetting it.
            return updates
        if self.text is None:
            # Baseline: every sentence already on screen when we start, finished or not,
            # is private and never sent anywhere.
            self.text = text
            self.spans = [(s, e, self._row(text[s:e], now, True, f)) for s, e, f in segs]
            return updates
        if text == self.text:
            matched, from_private = [row for _, _, row in self.spans], None
        else:
            blocks = self._blocks(text)
            matched, from_private = self._match(text, segs, blocks), self._from_private(text, blocks)
        spans = []
        open_private = False    # the previous sentence is private and was unfinished last frame
        # A private half sentence whose row vanished (merged into a neighbour by a
        # revision) may continue as the next new sentence: that one is private too.
        kept = {id(row) for row in matched if row is not None}
        self.gone = self._merged_away(text, kept)
        known = [i for i, row in enumerate(matched) if row is not None]
        first_known, last_known = (known[0], known[-1]) if known else (-1, -1)
        # When a revision makes the text shorter, the window reaches further back and
        # sentences that had scrolled away show up again before the old first one.
        # New speech never appears there. Words that were part of that first sentence
        # don't count: then it was split in two.
        old_front = _bare(self.spans[0][2].text) \
            if known and self.spans and matched[first_known] is self.spans[0][2] else None
        vanished = any(row.private and not row.finished and id(row) not in kept
                       for _, _, row in self.spans)
        for index, ((start, end, finished), row) in enumerate(zip(segs, matched)):
            piece = text[start:end]
            if row is None:
                private = open_private or vanished or (from_private is not None and self._mostly(
                    text, start, end, from_private))
                vanished = False
                row = self._row(piece, now, private, finished)
                self.after[row.id] = spans[-1][2].id if spans and index < last_known else None
                self.before[row.id] = next((matched[i].id for i in known if i > index), None)
                row.returned = index < first_known and old_front is not None and _bare(piece) not in old_front
                if len(self.after) > 200:
                    oldest = next(iter(self.after))
                    del self.after[oldest], self.before[oldest]
            # A private sentence that was still being spoken and got *rewritten* (its old
            # words replaced, not just continued) may have spilled into the next sentence.
            if not row.private and from_private is not None and self._touches(
                    text, start, end, from_private):
                # Live Captions merged private text into this sentence (e.g. 。 → 、):
                # the merged sentence now carries text from before Start/Clear.
                row.private = True
            # ...and a line wrap is not a real sentence end: a private sentence that was
            # still being spoken continues on the next line.
            open_private = row.private and (
                (not row.finished and not _bare(piece).startswith(_bare(row.text)))
                or (finished and end - 1 in wraps))
            row.finished = finished
            if row.private or row.returned:
                row.text = piece
                spans.append((start, end, row))
                continue    # on screen at Start/Clear (or a revision of that), or old text: never shown or sent
            if piece != row.text:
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
            visible = piece
            if not has_content(visible):
                continue    # nothing but punctuation here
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
