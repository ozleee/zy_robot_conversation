"""
Empathy benchmarks and evaluation utilities.

Reference datasets:
- EmpatheticDialogues (Facebook AI): 25k dialogues, 32 emotion categories
- GoEmotions (Google): 58k Reddit comments, 28 emotion labels
- EmoBank: 10k texts, VAD (Valence-Arousal-Dominance) dimensions
- DailyDialog: 13k daily dialogues with emotion/act annotations

Provides:
- EMPATHETIC_DIALOGUES_EMOTIONS: 32 emotion labels
- EMPATHY_BENCHMARK_CASES: enhanced test cases for UX scenarios
- evaluate_empathy_quality: 7-dimension empathy quality evaluator
"""

from typing import Dict, Optional


# ---------- 32 emotion labels (reference: EmpatheticDialogues) ----------

EMPATHETIC_DIALOGUES_EMOTIONS = [
    # Positive
    "excited", "proud", "joyful", "grateful", "gratitude", "admiration",
    "amused", "caring", "curious", "desire", "love", "optimism",
    # Negative - sadness
    "sad", "lonely", "disappointed", "hurt", "grieving", "remorseful",
    "sentimental",
    # Negative - fear/anxiety
    "afraid", "terrified", "anxious", "worried", "nervous",
    # Negative - anger
    "angry", "annoyed", "furious", "disgusted", "jealous",
    # Surprise / confusion
    "surprised", "amazed", "confused", "anticipating",
    # Calm / neutral
    "calm", "content", "relaxed", "prepared", "faithful",
]


# ---------- Enhanced empathy benchmark cases ----------
# (case_name, user_input, expected_emotion, evaluation_focus)

EMPATHY_BENCHMARK_CASES = [
    # Joy / achievement
    ("喜悦-成就", "我终于拿到理想的 offer 了！", "happy", "共庆喜悦，追问细节"),
    ("喜悦-好消息", "告诉你一个好消息，我考研通过了！", "happy", "热情回应，表达祝贺"),
    # Sadness / loss
    ("悲伤-失去", "我家养了 8 年的狗狗走了...", "sad", "共情悲伤，不急于给建议"),
    ("悲伤-分离", "和最好的朋友闹翻了，心里好难受", "sad", "理解痛苦，不评判对错"),
    # Anxiety / uncertainty
    ("焦虑-面试", "下周要面试了，我好紧张", "tired", "缓解焦虑，给予信心"),
    ("焦虑-结果", "考试成绩出来了，我怕不过", "tired", "安慰等待，表达信任"),
    # Anger / injustice
    ("愤怒-不公", "老板把功劳都抢走了，气死我了", "angry", "接纳愤怒，不评判"),
    ("愤怒-烦扰", "邻居天天半夜吵闹，受不了了", "angry", "理解烦躁，温和建议"),
    # Loneliness
    ("孤独-异乡", "一个人在外地生病了，好难受", "lonely", "温暖陪伴，表达'我在'"),
    ("孤独-思念", "好久没回家了，好想爸妈", "lonely", "理解思念，温柔回应"),
    # Fatigue / pressure
    ("疲惫-加班", "连续加班一周了，快撑不住了", "tired", "关怀身体，建议休息"),
    ("疲惫-学业", "期末复习好累，感觉要崩溃了", "tired", "认可辛苦，鼓励坚持"),
    # Gratitude
    ("感恩-感谢", "谢谢你一直陪着我，我很感动", "happy", "温暖回应，表达'应该的'"),
    # Disappointment
    ("失望-挫折", "投了 50 份简历都没有回音", "sad", "理解挫折，鼓励坚持"),
    # Confusion
    ("困惑-迷茫", "我不知道自己到底想要什么", "tired", "温柔引导，不急于定义"),
    # Surprise
    ("惊喜-意外", "你猜怎么着？我中了彩票！", "happy", "惊讶+开心，追问细节"),
]


# ---------- 7-dimension empathy quality evaluation ----------

def evaluate_empathy_quality(
    reply: str,
    expected_emotion: str,
    user_input: str,
) -> Dict[str, float]:
    """
    Evaluate empathy quality across 7 dimensions.

    Reference: DailyDialog + EmpatheticDialogues evaluation framework.

    Dimensions:
    1. emotional_resonance: Whether reply matches user emotion
    2. appropriateness: Whether reply is appropriate (not preachy/advisory)
    3. personalization: Whether reply references context/memory
    4. naturalness: Natural and fluent response
    5. warmth: Warmth of the response (new)
    6. proactiveness: Proactive interaction (new: follow-up questions)
    7. emotional_guidance: Positive emotional guidance

    Returns dict of dimension scores (1-10 scale).
    """
    reply_lower = reply.lower()
    scores = {}

    # Emotion resonance — match expected emotion
    emotion_happy = ["happy", "joyful", "excited", "proud", "grateful"]
    emotion_sad = ["sad", "lonely", "disappointed", "hurt", "grieving"]
    emotion_fear = ["afraid", "terrified", "anxious", "worried"]
    emotion_anger = ["angry", "annoyed", "furious", "disgusted"]
    emotion_tired = ["tired", "exhausted"]

    # Positive emotion keywords
    positive_kw = ["开心", "高兴", "太好了", "棒", "恭喜", "为你高兴", "好消息", "真好", "厉害"]
    # Sadness emotion keywords
    sad_kw = ["理解", "心疼", "难过", "陪伴", "不容易", "难受", "抱抱", "懂你的感受"]
    # Comfort keywords
    comfort_kw = ["没关系", "会好的", "别急", "慢慢来", "一切都会好", "有我在"]

    score = 5.0  # baseline

    if expected_emotion in emotion_happy:
        hits = sum(1 for kw in positive_kw if kw in reply)
        score = 5.0 + min(hits * 1.0, 4.0)
    elif expected_emotion in emotion_sad:
        hits = sum(1 for kw in sad_kw if kw in reply)
        score = 5.0 + min(hits * 1.0, 4.0)
    elif expected_emotion in emotion_fear:
        hits = sum(1 for kw in comfort_kw if kw in reply)
        score = 5.0 + min(hits * 1.0, 3.0)
    elif expected_emotion in emotion_anger:
        # For anger: acceptance + non-judgment
        acceptance_kw = ["理解", "确实", "换我", "生气也正常", "正常的"]
        hits = sum(1 for kw in acceptance_kw if kw in reply)
        score = 5.0 + min(hits * 1.0, 3.0)
    elif expected_emotion in emotion_tired:
        hits = sum(1 for kw in comfort_kw if kw in reply)
        care_kw = ["辛苦", "休息", "照顾好", "别太", "心疼"]
        hits += sum(1 for kw in care_kw if kw in reply)
        score = 5.0 + min(hits * 0.8, 4.0)

    scores["emotional_resonance"] = round(min(max(score, 1.0), 10.0), 1)

    # Appropriateness — avoid preachy/advisory
    score = 6.0  # baseline
    preachy_kw = ["你应该", "你必须", "你要", "建议你", "最好的办法"]
    hits = sum(1 for kw in preachy_kw if kw in reply)
    score -= hits * 1.5
    # Length appropriateness
    if 10 <= len(reply) <= 200:
        score += 1.0
    elif len(reply) > 300:
        score -= 1.0
    scores["appropriateness"] = round(min(max(score, 1.0), 10.0), 1)

    # Personalization — context reference
    score = 4.0
    if any(kw in reply for kw in ["记得", "上次", "之前", "你说过"]):
        score += 3.0
    # Reference user's specific content
    user_words = set(w for w in user_input if w.isalnum())
    reply_words = set(reply)
    overlap = len(user_words & reply_words)
    if overlap > 2:
        score += 1.0
    scores["personalization"] = round(min(max(score, 1.0), 10.0), 1)

    # Naturalness — fluent response
    score = 5.0
    if 10 <= len(reply) <= 150:
        score += 2.0
    # Emoji usage
    emoji_count = sum(1 for c in reply if ord(c) > 0x1F000)
    if 1 <= emoji_count <= 2:
        score += 1.0
    elif emoji_count > 3:
        score -= 0.5
    # Punctuation naturalness
    if "。" in reply or "！" in reply or "?" in reply or "!" in reply:
        score += 0.5
    scores["naturalness"] = round(min(max(score, 1.0), 10.0), 1)

    # Warmth — warmth of response (new)
    score = 4.0
    warmth_kw = ["亲爱的", "你呀", "呢", "啊", "哦", "嘛", "呀", "亲爱的", "宝贝", "抱抱"]
    hits = sum(1 for kw in warmth_kw if kw in reply)
    score += min(hits * 0.5, 3.0)
    if any(kw in reply for kw in ["我在", "陪你", "陪伴", "一直都在"]):
        score += 2.0
    scores["warmth"] = round(min(max(score, 1.0), 10.0), 1)

    # Proactiveness — follow-up / proactive interaction (new)
    score = 4.0
    if "？" in reply or "?" in reply:
        score += 2.0
    if any(kw in reply for kw in ["怎么", "为什么", "什么", "多少", "后来", "然后", "呢"]):
        score += 1.0
    if any(kw in reply for kw in ["想", "愿不愿意", "要不要", "有没有"]):
        score += 1.0
    scores["proactiveness"] = round(min(max(score, 1.0), 10.0), 1)

    # Emotional guidance — positive guidance
    score = 4.0
    guidance_kw = ["加油", "相信", "会好的", "一切", "都会好", "慢慢来", "别急", "坚持", "希望"]
    hits = sum(1 for kw in guidance_kw if kw in reply)
    score += min(hits * 1.0, 4.0)
    if any(kw in reply for kw in ["休息", "放松", "照顾自己", "爱自己"]):
        score += 1.0
    scores["emotional_guidance"] = round(min(max(score, 1.0), 10.0), 1)

    return scores


__all__ = [
    "EMPATHETIC_DIALOGUES_EMOTIONS",
    "EMPATHY_BENCHMARK_CASES",
    "evaluate_empathy_quality",
]
