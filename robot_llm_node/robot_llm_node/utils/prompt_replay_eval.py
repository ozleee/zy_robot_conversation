from __future__ import annotations

from typing import Iterable

ALLOWED_LEADING_EMOJIS = ("😊", "😢", "😭", "😡", "😂", "😱", "😔", "🥰", "🤗", "😤", "😮", "🙏", "❤️")

COMFORT_CLICHES = [
    "我会一直陪着你",
    "慢慢聊",
    "抱抱你",
    "你不是一个人",
    "我一直都在",
]

HAPPY_ENERGY_MARKERS = [
    "开心",
    "高兴",
    "真好",
    "太好了",
    "哇",
    "哟",
    "不错",
    "厉害",
    "稳了",
    "松口气",
    "亮了",
]

LOW_ENERGY_HAPPY_MARKERS = [
    "好的",
    "知道了",
    "嗯",
    "收到",
    "这样啊",
]

CALM_MISMATCH_EMOJIS = ["😔", "😢", "😭", "😡"]

REPLAY_CASES = [
    {"id": "tired_work", "emotion": "tired", "user_input": "今天上班好累，感觉脑子都转不动了"},
    {"id": "tired_study", "emotion": "tired", "user_input": "这几天复习得我头都大了，整个人发空"},
    {"id": "lonely_home", "emotion": "lonely", "user_input": "我有点想家，突然就不太想说话"},
    {"id": "lonely_night", "emotion": "lonely", "user_input": "晚上一个人待着的时候，心里会有点空"},
    {"id": "sad_boss", "emotion": "sad", "user_input": "老板刚刚又说我了，我有点委屈"},
    {"id": "sad_setback", "emotion": "sad", "user_input": "准备了这么久还是没过，心里挺不是滋味的"},
    {"id": "angry_blame", "emotion": "angry", "user_input": "同事把锅甩给我，真的很烦"},
    {"id": "angry_family", "emotion": "angry", "user_input": "家里人老替我做决定，越想越火大"},
    {"id": "happy_project", "emotion": "happy", "user_input": "今天还挺开心的，项目终于搞定了"},
    {"id": "happy_weekend", "emotion": "happy", "user_input": "刚刚定好了周末出去玩的票，心情一下就好了"},
    {"id": "calm_food", "emotion": "calm", "user_input": "晚上吃什么比较好"},
    {"id": "calm_daily", "emotion": "calm", "user_input": "今天普通上班，倒也没啥特别的"},
]


def _ends_with_question(reply: str) -> bool:
    return reply.rstrip().endswith(("？", "?"))


def _has_space_after_emoji(reply: str) -> bool:
    return any(reply.startswith(f"{emoji} ") for emoji in ALLOWED_LEADING_EMOJIS)


def _matched_cliches(reply: str) -> list[str]:
    return [phrase for phrase in COMFORT_CLICHES if phrase in reply]


def _is_flat_happy_reply(reply: str) -> bool:
    if any(marker in reply for marker in HAPPY_ENERGY_MARKERS):
        return False
    if any(marker in reply for marker in LOW_ENERGY_HAPPY_MARKERS):
        return True
    return len(reply.strip()) <= 10


def _has_calm_mismatch(emotion: str, reply: str) -> bool:
    return emotion == "calm" and any(reply.startswith(emoji) for emoji in CALM_MISMATCH_EMOJIS)


def analyze_reply(emotion: str, user_input: str, reply: str) -> dict:
    matched_cliches = _matched_cliches(reply)
    question_ending = _ends_with_question(reply)
    flat_happy_hit = emotion == "happy" and _is_flat_happy_reply(reply)
    emoji_spacing_hit = _has_space_after_emoji(reply)
    calm_mismatch_hit = _has_calm_mismatch(emotion, reply)
    return {
        "emotion": emotion,
        "user_input": user_input,
        "reply": reply,
        "question_ending": question_ending,
        "comfort_cliche_hit": bool(matched_cliches),
        "matched_cliches": matched_cliches,
        "flat_happy_hit": flat_happy_hit,
        "emoji_spacing_hit": emoji_spacing_hit,
        "calm_mismatch_hit": calm_mismatch_hit,
    }


def summarize_analyses(analyses: Iterable[dict]) -> dict:
    rows = list(analyses)
    total_cases = len(rows)
    happy_case_count = sum(1 for row in rows if row["emotion"] == "happy")
    calm_case_count = sum(1 for row in rows if row["emotion"] == "calm")
    question_ending_count = sum(1 for row in rows if row["question_ending"])
    comfort_cliche_hits = sum(1 for row in rows if row["comfort_cliche_hit"])
    flat_happy_hits = sum(1 for row in rows if row["flat_happy_hit"])
    emoji_spacing_hits = sum(1 for row in rows if row["emoji_spacing_hit"])
    calm_mismatch_hits = sum(1 for row in rows if row["calm_mismatch_hit"])
    return {
        "total_cases": total_cases,
        "happy_case_count": happy_case_count,
        "calm_case_count": calm_case_count,
        "question_ending_count": question_ending_count,
        "question_ending_rate": round(question_ending_count / total_cases, 4) if total_cases else 0.0,
        "comfort_cliche_hits": comfort_cliche_hits,
        "comfort_cliche_rate": round(comfort_cliche_hits / total_cases, 4) if total_cases else 0.0,
        "flat_happy_hits": flat_happy_hits,
        "flat_happy_rate": round(flat_happy_hits / happy_case_count, 4) if happy_case_count else 0.0,
        "emoji_spacing_hits": emoji_spacing_hits,
        "emoji_spacing_rate": round(emoji_spacing_hits / total_cases, 4) if total_cases else 0.0,
        "calm_mismatch_hits": calm_mismatch_hits,
        "calm_mismatch_rate": round(calm_mismatch_hits / calm_case_count, 4) if calm_case_count else 0.0,
    }


def format_summary_report(summary: dict) -> str:
    lines = [
        '== Summary ==',
        f"total_cases           : {summary['total_cases']}",
        f"happy_case_count      : {summary['happy_case_count']}",
        f"calm_case_count       : {summary['calm_case_count']}",
        f"question_ending_count : {summary['question_ending_count']}",
        f"question_ending_rate  : {summary['question_ending_rate']:.2%}",
        f"comfort_cliche_hits   : {summary['comfort_cliche_hits']}",
        f"comfort_cliche_rate   : {summary['comfort_cliche_rate']:.2%}",
        f"flat_happy_hits       : {summary['flat_happy_hits']}",
        f"flat_happy_rate       : {summary['flat_happy_rate']:.2%}",
        f"emoji_spacing_hits    : {summary['emoji_spacing_hits']}",
        f"emoji_spacing_rate    : {summary['emoji_spacing_rate']:.2%}",
        f"calm_mismatch_hits    : {summary['calm_mismatch_hits']}",
        f"calm_mismatch_rate    : {summary['calm_mismatch_rate']:.2%}",
    ]
    return '\n'.join(lines)
