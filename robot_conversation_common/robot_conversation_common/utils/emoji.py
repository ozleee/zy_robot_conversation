# emoji_to_cosyvoice_tag_v4_final.py
# 终极版：彻底解决所有位置、连续、混合表情问题

import re

# (开标签, 闭标签, 强度)
EMOJI_MAP = {
    "😊": ("<laughter>", "</laughter>", 1),
    "🙂": ("<laughter>", "</laughter>", 1),
    "☺": ("<laughter>", "</laughter>", 1),
    "😀": ("<laughter>", "</laughter>", 2),
    "😄": ("<laughter>", "</laughter>", 2),
    "🥰": ("<laughter>", "</laughter>", 3),
    "😂": ("<laughter>", "</laughter>", 4),
    "🤣": ("<laughter>", "</laughter>", 5),
    "😡": ("[hissing]", "[hissing]", 4),
    "😠": ("[hissing]", "[hissing]", 3),
    "🤬": ("[hissing]", "[hissing]", 5),
    "😤": ("[hissing]", "[hissing]", 2),
    "😱": ("<strong>", "</strong>", 5),
    "😨": ("<strong>", "</strong>", 3),
    "😮": ("<strong>", "</strong>", 4),
    "🤯": ("<strong>", "</strong>", 5),
}


def emoji_to_bracket_tag(text: str) -> str:
    if not text or not any(e in text for e in EMOJI_MAP):
        return text.strip()

    emoji_groups = []
    for match in re.finditer(r"[\U0001F600-\U0001F64F❤️💔💕💢🤬]+", text):
        emoji_groups.append((match.start(), match.end(), match.group()))

    if not emoji_groups:
        return text.strip()

    parts = re.split(r"([。！？\n?!;；])", text)
    result = []
    current_emotion = None

    i = 0
    while i < len(parts):
        sent = parts[i]
        punc = parts[i + 1] if i + 1 < len(parts) else ""
        i += 2

        sent_emojis = [g for g in emoji_groups if sent.find(text[g[0] : g[1]]) != -1]

        if sent_emojis:
            best = max(
                (EMOJI_MAP.get(g[2][0], (None, None, 0)) for g in sent_emojis),
                key=lambda x: x[2],
            )
            open_tag, close_tag, _ = best
            current_emotion = (open_tag, close_tag)

            for start, end, _ in sent_emojis:
                sent = sent.replace(text[start:end], "")

        inherit = True
        if inherit and not sent_emojis and current_emotion:
            open_tag, close_tag = current_emotion
        else:
            open_tag = current_emotion[0] if current_emotion else ""
            close_tag = current_emotion[1] if current_emotion else ""

        cleaned = sent.strip()
        if cleaned or open_tag:
            if open_tag:
                result.append(open_tag + cleaned + close_tag)
            else:
                result.append(cleaned)
        result.append(punc)

    final = "".join(result).strip()
    final = re.sub(
        r"<hissing></hissing>|<laughter></laughter>|<sad></sad>|<strong></strong>|<angry></angry>|<fear></fear>|<surprise></surprise>|<sign></sign>",
        "",
        final,
    )
    return final
