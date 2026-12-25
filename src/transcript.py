"""Turn the record of one captioning session into Japanese/Chinese text for export."""
import time

UNTRANSLATED = "（未翻译）"


def to_text(record):
    """record: [(unix time, japanese, chinese or "")], oldest first."""
    if not record:
        return ""
    head = f"日中对照字幕  {time.strftime('%Y-%m-%d %H:%M', time.localtime(record[0][0]))}  共 {len(record)} 句"
    blocks = [head]
    for at, jp, zh in record:
        blocks.append(f"[{time.strftime('%H:%M:%S', time.localtime(at))}]\n日：{jp}\n"
                      f"中：{' '.join(zh.split()) or UNTRANSLATED}")
    return "\n\n".join(blocks) + "\n"


def file_name(record):
    return time.strftime("日中对照_%Y-%m-%d_%H%M.txt", time.localtime(record[0][0]))
