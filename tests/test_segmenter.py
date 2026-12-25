"""Simulated Live Captions frames → expected caption rows. Run: python3 -m unittest discover tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from segmenter import Segmenter  # noqa: E402


class Feed:
    def __init__(self):
        self.seg, self.now, self.updates = Segmenter(), 0.0, []

    def __call__(self, text, dt=0.1):
        self.now += dt
        out = self.seg.feed(text, self.now)
        self.updates += out
        return out

    def sent(self):
        return [(row, text) for row, text, translate in self.updates if translate]


class SegmenterTest(unittest.TestCase):
    def test_baseline_is_never_sent(self):
        f = Feed()
        f("前の会議の内容です。社外秘の話を")          # on screen before start
        f("前の会議の内容です。社外秘の話を", 2.0)     # unchanged half sentence, long idle
        self.assertEqual(f.updates, [])
        f("前の会議の内容です。社外秘の話をしました。今日は")
        f("前の会議の内容です。社外秘の話をしました。今日はよろしくお願いします。")
        texts = [t for _, t in f.sent()]
        self.assertNotIn("前の会議の内容です。", texts)
        self.assertFalse(any("社外秘" in t for t in texts))
        self.assertIn("今日はよろしくお願いします。", texts)

    def test_sentence_flow_and_idle_flush(self):
        f = Feed()
        f("")
        f("今日は")
        f("今日はよろしくお願いします。")
        f("今日はよろしくお願いします。では、始めます")
        f("今日はよろしくお願いします。では、始めます", 1.5)
        f("今日はよろしくお願いします。では、始めましょう。")
        self.assertEqual(f.sent(), [(1, "今日はよろしくお願いします。"), (2, "では、始めます"),
                                    (2, "では、始めましょう。")])

    def test_repeated_short_sentence_is_kept(self):
        f = Feed()
        f("")
        f("はい。")
        f("はい。資料を共有します。")
        f("はい。資料を共有します。はい。")
        self.assertEqual([t for _, t in f.sent()], ["はい。", "資料を共有します。", "はい。"])
        self.assertEqual(len({r for r, _ in f.sent()}), 3)

    def test_similar_neighbour_is_a_new_row(self):
        f = Feed()
        f("")
        f("締め切りは来週の火曜日です。")
        f("締め切りは来週の火曜日です。締め切りは来週の水曜日です。")
        sent = f.sent()
        self.assertEqual(len(sent), 2)
        self.assertNotEqual(sent[0][0], sent[1][0])
        self.assertEqual(sent[1][1], "締め切りは来週の水曜日です。")

    def test_in_place_revision_keeps_row(self):
        f = Feed()
        f("")
        f("締め切りは来週の火曜日です。次に")
        f("締め切りは来週の水曜日です。次に")
        sent = f.sent()
        self.assertEqual([t for _, t in sent], ["締め切りは来週の火曜日です。", "締め切りは来週の水曜日です。"])
        self.assertEqual(sent[0][0], sent[1][0])

    def test_front_scroll_is_ignored(self):
        f = Feed()
        f("")
        f("一つ目の文です。二つ目の文です。")
        before = len(f.updates)
        f("目の文です。二つ目の文です。")        # start of the first sentence scrolled away
        f("二つ目の文です。三つ目")
        self.assertFalse(any(t == "目の文です。" for _, t, _ in f.updates[before:]))
        self.assertEqual(f.updates[-1][1:], ("三つ目", False))

    def test_tail_grows_long_without_punctuation(self):
        f = Feed()
        f("")
        f("あ" * 10)
        f("あ" * 45)
        self.assertEqual(f.sent(), [(1, "あ" * 45)])

    def test_empty_read_keeps_startup_baseline(self):
        f = Feed()
        f("社外秘の古い文です。")
        f("")                                    # a transient empty read
        f("社外秘の古い文です。")
        f("社外秘の古い文です。", 2.0)
        self.assertEqual(f.updates, [])
        f("社外秘の古い文です。新しい話。")
        self.assertEqual([t for _, t in f.sent()], ["新しい話。"])

    def test_scroll_plus_repeat_aligns_to_surviving_text(self):
        f = Feed()
        f("")
        f("資料を後で確認します。はい。")
        before = len(f.updates)
        f("はい。資料を後で確認します。")          # first sentence scrolled away, then spoken again
        new = [t for _, t, tr in f.updates[before:] if tr]
        self.assertEqual(new, ["資料を後で確認します。"])

    def test_revision_with_repeated_phrase_keeps_row(self):
        f = Feed()
        f("")
        f("締め切りは来週の火曜日です。締め切りは来週の")
        first = f.sent()[0][0]
        f("締め切りは来週の水曜日です。締め切りは来週の")
        self.assertEqual(f.sent()[-1], (first, "締め切りは来週の水曜日です。"))

    def test_revised_baseline_sentence_is_not_sent(self):
        f = Feed()
        f("今の暗証番号は1234です。")
        f("前回お伝えした暗証番号は1234です。")       # revision makes old text longer
        f("前回お伝えした暗証番号は1234です。", 2.0)
        self.assertEqual(f.sent(), [])
        f("前回お伝えした暗証番号は1234です。では次に進みます。")
        self.assertEqual([t for _, t in f.sent()], ["では次に進みます。"])

    def test_split_baseline_sentence_is_not_sent(self):
        f = Feed()
        f("前の会議は暗証番号は1234です。")
        f("前の会議は。暗証番号は1234です。")         # punctuation inserted into old text
        f("前の会議は。暗証番号は1234です。", 2.0)
        self.assertEqual(f.sent(), [])

    def test_baseline_half_sentence_continues_after_start(self):
        f = Feed()
        f("前の話。今日の議題は")                    # half a sentence on screen at Start
        f("前の話。今日の議題は予算です。")
        f("前の話。今日の議題は予算です。次の文です。")
        self.assertEqual([t for _, t in f.sent()], ["次の文です。"])   # the whole half sentence stays private

    def test_short_surviving_overlap_on_scroll(self):
        f = Feed()
        f("")
        f("資料を共有します。え。")
        before = len(f.updates)
        f("え。資料を共有します。")
        new = [t for _, t, tr in f.updates[before:] if tr]
        self.assertEqual(new, ["資料を共有します。"])

    def test_baseline_sentence_end_rewritten_longer(self):
        f = Feed()
        f("暗証番号は1234。")
        f("暗証番号は12345678！")
        f("暗証番号は12345678！", 2.0)
        self.assertEqual(f.sent(), [])
        f("暗証番号は12345678！次の話です。")
        self.assertEqual([t for _, t in f.sent()], ["次の話です。"])

    def test_deletion_in_old_sentence_does_not_eat_new_sentence(self):
        f = Feed()
        f("資料は後ほど共有します。")
        f("資料は共有します。次の議題です。")
        self.assertEqual([t for _, t in f.sent()], ["次の議題です。"])

    def test_clipped_preview_still_flushes_on_idle(self):
        f = Feed()
        f("")
        f("前の文です。予算について話します")
        f("について話します")                        # front scrolled before the first translation
        f("について話します", 1.5)
        self.assertEqual([t for _, t in f.sent()], ["前の文です。", "予算について話します"])

    def test_scroll_prefers_surviving_suffix_even_at_offset_zero(self):
        f = Feed()
        f("新しい資料を共有します。資料を共有します。")
        f("資料を共有します。はい。")                # first sentence scrolled away, then "はい。"
        self.assertEqual([t for _, t in f.sent()], ["はい。"])

    def test_split_fragment_reports_its_neighbour(self):
        f = Feed()
        f("")
        f("資料を共有します。次に予算について話します。")
        before = len(f.updates)
        f("資料を。共有します。次に予算について話します。")
        first = f.updates[0][0]
        created = [u for u in f.updates[before:] if u[0] not in (first, f.updates[1][0])]
        self.assertEqual(len(created), 1)
        self.assertEqual(f.seg.after.get(created[0][0]), first)

    def test_old_sentence_returning_at_the_front_is_not_new_speech(self):
        f = Feed()
        f("")
        f("一つ目の話です。二つ目の話です。三つ目。はい。")
        f("二つ目の話です。三つ目。はい。")                # the first sentence scrolled away
        before = len(f.updates)
        f("一つ目の話です。二つ目の話です。三つ目、はい。")   # a merge shortens the text: it is back
        self.assertEqual([t for _, t, _ in f.updates[before:]], ["三つ目、はい。"])

    def test_merged_sentence_is_reported_gone_but_scrolled_one_is_not(self):
        f = Feed()
        f("")
        f("一つ目の話です。二つ目の話です。はい。")
        last = f.updates[-1][0]
        f("二つ目の話です。はい。")
        self.assertEqual(f.seg.gone, [])
        f("二つ目の話です、はい。")
        self.assertEqual(f.seg.gone, [last])

    def test_punctuation_only_fragment_is_not_queued(self):
        f = Feed()
        f("")
        f("予算について話します。")
        f("。次は日程です。")
        self.assertEqual([t for _, t in f.sent()], ["予算について話します。", "次は日程です。"])

    def test_revised_baseline_ending_keeps_following_new_sentence(self):
        f = Feed()
        f("前の会議の議題です。")
        f("前の会議の議題ですか？次の話です。")
        f("前の会議の議題ですか？次の話です。", 2.0)
        self.assertEqual([t for _, t in f.sent()], ["次の話です。"])

    def test_half_sentence_at_start_rewritten_longer_stays_private(self):
        f = Feed()
        f("顧客名は佐藤")                              # mid-sentence when Start is clicked
        f("顧客名は鈴木一郎。")                        # recognition corrects it, nobody spoke since
        f("顧客名は鈴木一郎。", 2.0)
        self.assertEqual(f.sent(), [])
        f("顧客名は。鈴木一郎です。")                   # ...or splits and rewrites it
        f("顧客名は。鈴木一郎です。", 2.0)
        self.assertEqual(f.sent(), [])
        f("顧客名は。鈴木一郎です。次に進みます。")
        self.assertEqual([t for _, t in f.sent()], ["次に進みます。"])

    def test_rewritten_baseline_ending_then_new_sentence(self):
        f = Feed()
        f("確認しましたか？")
        f("確認しました。次に進みます。")
        self.assertEqual([t for _, t in f.sent()], ["次に進みます。"])

    def test_dropped_pause_mark_in_half_sentence_keeps_next_sentence_whole(self):
        f = Feed()
        f("本日の議題は、予算を")
        f("本日の議題は予算を確認します。")
        f("本日の議題は予算を確認します。次は日程です。")
        self.assertEqual([t for _, t in f.sent()], ["次は日程です。"])

    def test_private_sentence_merged_into_public_one_stays_private(self):
        f = Feed()
        f("社内計画の件。")
        f("社内計画の件。次回の定例会議の日程について確認します。")
        before = len(f.sent())
        f("社内計画の件、次回の定例会議の日程について確認します。")     # 。 corrected to 、
        f("社内計画の件、次回の定例会議の日程について確認します。", 2.0)
        self.assertFalse(any("社内計画" in t for _, t in f.sent()))
        self.assertEqual(len(f.sent()), before)

    def test_wrapped_private_sentence_stays_private(self):
        f = Feed()
        f("前の文です。来月の契約でお支払いいただく金額は")          # long half sentence at Start
        f("前の文です。来月の契約でお支払いいただく金額は\n五千万円です。")   # it wraps onto a new line
        f("前の文です。来月の契約でお支払いいただく金額は\n五千万円です。", 2.0)
        self.assertEqual(f.sent(), [])
        f("前の文です。来月の契約でお支払いいただく金額は\n五千万円です。次の話です。")
        self.assertEqual([t for _, t in f.sent()], ["次の話です。"])

    def test_wrapped_public_sentence_still_translated(self):
        f = Feed()
        f("")
        f("来月の契約でお支払いいただく金額は\n五千万円です。")
        self.assertEqual([t for _, t in f.sent()], ["来月の契約でお支払いいただく金額は。", "五千万円です。"])

    def test_private_sentence_split_and_rewritten_stays_private(self):
        f = Feed()
        f("暗証番号はよんごろく。")
        f("暗証番号は。456。")                  # recognition splits and rewrites the number
        f("暗証番号は。456。", 2.0)
        self.assertEqual(f.sent(), [])
        f("暗証番号は。456。次です。")
        self.assertEqual([t for _, t in f.sent()], ["次です。"])

    def test_private_number_rewritten_with_inner_break_stays_private(self):
        f = Feed()
        f("電話番号はゼロキュウゼロイチニサンヨン。")
        f("電話番号は090。1234。")
        f("電話番号は090。1234。", 2.0)
        self.assertEqual(f.sent(), [])
        f("電話番号は090。1234。次です。")
        self.assertEqual([t for _, t in f.sent()], ["次です。"])

    def test_random_edits_never_send_baseline_text(self):
        import random
        rng = random.Random(7)
        old_chars, new_chars = "アイウエオカキクケコサシスセソ", "あいうえおかきくけこさしすせそ"
        for _ in range(200):
            text = "".join(rng.choice(old_chars + "。") for _ in range(rng.randint(5, 40)))
            f = Feed()
            f(text)
            for _ in range(rng.randint(5, 30)):
                op = rng.random()
                if op < 0.4:                                     # new speech appended
                    text += "".join(rng.choice(new_chars) for _ in range(rng.randint(1, 6)))
                    if rng.random() < 0.4:
                        text += "。"
                elif op < 0.6 and text:                          # revise an old character in place
                    i = rng.randrange(len(text))
                    if text[i] in old_chars:
                        text = text[:i] + rng.choice(old_chars) + text[i + 1:]
                elif op < 0.75 and text:                         # punctuation inserted into old text
                    i = rng.randrange(len(text))
                    if text[i] in old_chars:
                        text = text[:i] + "。" + text[i:]
                elif op < 0.8 and text:                          # an old character deleted
                    i = rng.randrange(len(text))
                    if text[i] in old_chars:
                        text = text[:i] + text[i + 1:]
                elif op < 0.85 and "。" in text:                   # an old sentence end rewritten longer
                    i = text.index("。")
                    if i and text[i - 1] in old_chars and all(c not in new_chars for c in text[:i]):
                        text = text[:i] + "".join(rng.choice(old_chars) for _ in range(rng.randint(1, 5))) \
                            + "！" + text[i + 1:]
                elif op < 0.88 and "。" in text:                   # a sentence break revised away
                    i = rng.choice([k for k, c in enumerate(text) if c == "。"])
                    text = text[:i] + "、" + text[i + 1:]
                elif op < 0.9 and text:                          # Live Captions wraps the line
                    i = rng.randrange(1, len(text) + 1)
                    if "\n" not in text[max(0, i - 1):i + 1]:
                        text = text[:i] + "\n" + text[i:]
                elif op < 0.92:                                  # front scrolls away
                    text = text[rng.randint(0, 4):]
                else:
                    f("")                                        # transient empty read
                f(text, rng.choice([0.1, 1.5]))
            for _, sent in f.sent():
                self.assertFalse(set(sent) & set(old_chars), (sent, text))

    def test_random_edits_still_deliver_new_speech(self):
        import random
        rng = random.Random(3)
        old_chars, new_chars = "アイウエオカキクケコサシスセソ", "あいうえおかきくけこさしすせそ"
        spoken = delivered = 0
        for _ in range(300):
            text = "".join(rng.choice(old_chars + "。") for _ in range(rng.randint(5, 40))) + "。"
            f = Feed()
            f(text)
            for _ in range(rng.randint(5, 30)):
                op = rng.random()
                old_end = max(i for i, c in enumerate(text) if c in old_chars + "。") if text else 0
                if op < 0.5:
                    added = "".join(rng.choice(new_chars) for _ in range(rng.randint(1, 6)))
                    added += "。" if rng.random() < 0.4 else ""
                    text += added
                    spoken += len(added) - added.count("。")
                elif op < 0.75:                                  # revise old text in place
                    i = rng.randrange(old_end + 1)
                    if text[i] in old_chars:
                        text = text[:i] + rng.choice(old_chars) + text[i + 1:]
                else:                                            # delete inside a finished old sentence
                    i = rng.randrange(old_end + 1)
                    if text[i] in old_chars and "。" in text[i:old_end + 1]:
                        text = text[:i] + text[i + 1:]
                f(text, rng.choice([0.1, 1.5]))
            f(text, 2.0)
            latest = {}
            for row, sent in f.sent():
                latest[row] = sent
            delivered += sum(c in new_chars for t in latest.values() for c in t)
        self.assertEqual(delivered, spoken)


if __name__ == "__main__":
    unittest.main()
