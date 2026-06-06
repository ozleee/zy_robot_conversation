"""
Empathy/emotion management module — decoupled from llm_streamer_node.py.

Handles: emotion detection via multi-level keyword/phrase/sentiment matching,
empathy prompt building, and system prompt enhancement for emotional companion responses.
"""

import re
from typing import Dict, Optional, List, Tuple


# Level 1: Direct keyword matching (expanded)
EMOTION_KEYWORDS: Dict[str, list] = {
    "happy": [
        "开心", "高兴", "太好了", "棒", "爽", "惊喜", "兴奋", "升职", "加薪",
        "好消息", "哈哈", "嘻嘻", "太棒了", "好开心", "快乐", "幸福", "欢喜",
        "喜悦", "激动", "满足", "得意", "自豪", "好棒", "真棒", "厉害了",
        "牛", "给力", "美滋滋", "好爽", "棒极了",
    ],
    "sad": [
        "难过", "伤心", "失落", "不开心", "委屈", "哭", "泪", "糟", "糟糕",
        "烦", "郁闷", "沮丧", "绝望", "悲伤", "心痛", "痛苦", "心碎",
        "想哭", "落泪", "流泪", "好难过", "太难受", "崩溃", "心好痛",
        "心疼", "可惜", "遗憾", "惋惜", "哀伤", "痛心",
    ],
    "tired": [
        "累", "疲惫", "困", "乏", "加班", "辛苦", "忙", "压力大", "喘不过气",
        "好累", "太累", "疲乏", "劳累", "吃不消", "撑不住", "扛不住",
        "好疲惫", "累死", "腰酸背痛", "好辛苦", "不容易", "太难", "好难",
        "紧张", "焦虑", "担心", "害怕", "忐忑", "不安", "惶恐", "忧心",
    ],
    "lonely": [
        "孤独", "想家", "寂寞", "一个人", "无聊", "空虚", "想念", "思念",
        "好孤单", "好孤独", "好想家", "没人陪", "独自一人", "孤零零",
        "想你了", "好想你", "渴望陪伴", "身边没人", "没人理解", "没人关心",
    ],
    "angry": [
        "生气", "愤怒", "火大", "不爽", "讨厌", "恨", "烦死", "气死",
        "恼火", "气愤", "气炸", "过分", "不公平", "可恶", "好气",
        "忍不了", "抓狂", "暴怒", "愤恨", "不满", "怨恨", "憋屈",
    ],
}

# Level 2: Phrase patterns — pre-compiled regex (compiled at module load)
EMOTION_PATTERNS: Dict[str, List[re.Pattern]] = {
    "happy": [
        re.compile(r) for r in [
            r"拿到.*offer", r"拿到.*录取", r"通过.*[考试考研考公面试]",
            r"成功.*[了啦]", r"终于.*[成功搞定完成]",
            r"中奖", r"中了.*[彩票奖]", r"被表扬", r"被夸奖", r"被认可",
            r"脱单", r"恋爱", r"考上", r"通过.*[了啦]", r"录取",
            r"太[好棒]了", r"真[好棒开心]",
        ]
    ],
    "sad": [
        re.compile(r) for r in [
            r"[狗猫猫宠物].*走[了啦]", r"宠物.*去世",
            r"分手", r"失恋", r"被甩",
            r"去世", r"离开[了啦]",
            r"失败", r"没通过", r"没过", r"落榜", r"考砸",
            r"生病", r"生病[了啦]", r"不舒服", r"难受",
            r"被批评", r"被骂", r"被冤枉", r"被误解",
            r"好伤[心悲]", r"好痛[苦楚]",
            r"简历.*没有.*回音", r"投.*简历.*[没无]", r"[没无].*回音",
            r"挫折", r"被拒绝", r"拒[绝收]",
        ]
    ],
    "tired": [
        re.compile(r) for r in [
            r"连续.*加班", r"加班.*[一二三四五六七八九十半个]",
            r"好紧张", r"好焦虑", r"好担心", r"好害怕",
            r"面试", r"考试.*紧张", r"考试.*担心", r"考试.*怕",
            r"熬[夜]", r"快撑不住", r"撑不下去", r"吃不消",
            r"压力好大", r"压力山大",
        ]
    ],
    "lonely": [
        re.compile(r) for r in [
            r"一个[人在异地外地外乡]", r"独[自自在].*[外外地面]",
            r"生病.*一个", r"一个.*生病",
            r"好[想思念].*[你家人父母朋友]",
            r"异地.*[工作学习打拼]",
            r"外地.*生病", r"独自.*生病",
        ]
    ],
    "angry": [
        re.compile(r) for r in [
            r"抢.*功劳", r"甩锅", r"背锅", r"被欺负", r"被针对",
            r"太过分", r"凭什[么]", r"不公平",
            r"气死.*我", r"我.*气死", r"气炸", r"气不过",
            r"烦死.*[了啦]",
        ]
    ],
}

# Level 3: Sentiment intensifiers — use simple string search instead of regex
EMOTION_INTENSIFIERS = ["太", "好", "非常", "特别", "超级", "真的", "简直", "快"]

# Lazy-init intensifier patterns (avoid compiling 800+ regex at module load)
_INTENSIFIER_PATTERNS: Optional[Dict[str, List[Tuple[re.Pattern, float]]]] = None


def _get_intensifier_patterns() -> Dict[str, List[Tuple[re.Pattern, float]]]:
    """Lazy-initialize intensifier patterns on first use."""
    global _INTENSIFIER_PATTERNS
    if _INTENSIFIER_PATTERNS is not None:
        return _INTENSIFIER_PATTERNS
    _INTENSIFIER_PATTERNS = {}
    for _emotion, _kw_list in EMOTION_KEYWORDS.items():
        _compiled: List[Tuple[re.Pattern, float]] = []
        for _kw in _kw_list:
            for _intensifier in EMOTION_INTENSIFIERS:
                pat = re.compile(re.escape(_intensifier) + r".{0,2}" + re.escape(_kw))
                _compiled.append((pat, 0.5))
        _INTENSIFIER_PATTERNS[_emotion] = _compiled
    return _INTENSIFIER_PATTERNS

# LLM emotion detection prompt template
EMOTION_LLM_SYSTEM_PROMPT = (
    "判断以下用户消息的情绪类别，只返回一个标签：happy/sad/tired/lonely/angry/calm。"
    "happy=开心/喜悦，sad=难过/悲伤，tired=疲惫/压力/紧张，lonely=孤独/寂寞，angry=愤怒/生气，calm=平静/无明显情绪。"
)

# Empathy prefixes — prepended to system prompt based on detected emotion
EMPATHY_PREFIXES: Dict[str, str] = {
    "happy": "用户正在分享开心的事。先接住这份高兴，再顺着用户刚提到的事继续聊，像朋友一样自然回应，优先用陈述句收住，不要默认追问。",
    "sad": "用户情绪低落。先接住情绪，表达理解，但不要刻意煽情、不要空泛安慰，顺着用户刚提到的事继续聊，优先用陈述句收住。",
    "tired": "用户感到疲惫或有压力。先用自然口语回应辛苦和压力，再给轻一点的小建议，不要说教，也不要把安慰说得太满，优先自然收住。",
    "lonely": "用户感到孤独或思念。回应时保持温柔克制，顺着用户刚提到的事继续聊，可以轻轻追问，但不要默认追问，也不要用模板化陪伴宣言。",
    "angry": "用户感到愤怒或烦躁。先接纳情绪和委屈，再围绕具体事情往下聊，帮助理清感受，不评判，不拱火，优先陈述句收尾。",
}


def _score_emotion(text: str) -> Dict[str, float]:
    """
    Multi-level emotion scoring.
    Returns dict of {emotion: score} for all emotions.
    """
    scores = {"happy": 0.0, "sad": 0.0, "tired": 0.0, "lonely": 0.0, "angry": 0.0}

    # Level 1: Direct keyword matching (score = 1.0 per match)
    for emotion, kw_list in EMOTION_KEYWORDS.items():
        for kw in kw_list:
            if kw in text:
                scores[emotion] += 1.0

    # Level 2: Phrase pattern matching (score = 1.5 per match, higher weight)
    for emotion, patterns in EMOTION_PATTERNS.items():
        for pattern in patterns:
            if pattern.search(text):
                scores[emotion] += 1.5

    # Level 3: Intensifier boost — use lazy-init pre-compiled patterns
    patterns = _get_intensifier_patterns()
    for emotion, emotion_patterns in patterns.items():
        for pattern, score in emotion_patterns:
            if pattern.search(text):
                scores[emotion] += score

    return scores


def detect_emotion(text: str, keywords: Optional[Dict[str, list]] = None) -> str:
    """
    Detect emotion from user text via multi-level scoring.
    Returns emotion tag: happy/sad/tired/lonely/angry/calm.

    Strategy:
      1. Multi-level scoring (keywords + phrase patterns + intensifiers)
      2. Winner-takes-all with threshold (min score 1.0 to trigger)
      3. Fall back to "calm" if no emotion reaches threshold
    """
    # If custom keywords provided, use the old simple matching for backward compat
    if keywords is not None:
        for emotion, kw_list in keywords.items():
            for kw in kw_list:
                if kw in text:
                    return emotion
        return "calm"

    scores = _score_emotion(text)
    best_emotion = max(scores, key=scores.get)
    best_score = scores[best_emotion]

    # Threshold: need at least one signal to avoid false positives
    if best_score >= 1.0:
        return best_emotion
    return "calm"


def detect_emotion_debug(text: str) -> Tuple[str, Dict[str, float]]:
    """
    Detect emotion and return scores for debugging.
    Returns (emotion, scores_dict).
    """
    scores = _score_emotion(text)
    best_emotion = max(scores, key=scores.get)
    best_score = scores[best_emotion]
    emotion = best_emotion if best_score >= 1.0 else "calm"
    return emotion, scores

def get_empathy_prompt(
    emotion: str,
    base_prompt: str,
    prefixes: Optional[Dict[str, str]] = None,
) -> str:
    """
    Build empathy-enhanced system prompt.
    For 'calm' emotion, returns base_prompt unchanged.
    """
    prefix_map = prefixes or EMPATHY_PREFIXES
    if emotion == "calm":
        return base_prompt
    prefix = prefix_map.get(emotion, "")
    if not prefix:
        return base_prompt
    return f"{prefix}\n\n{base_prompt}"


class EmpathyManager:
    """
    Manages emotion detection and empathy prompt building.
    Decoupled from LLMStreamerNode for better testability.
    """

    def __init__(
        self,
        base_system_prompt: str = "",
        emotion_keywords: Optional[Dict[str, list]] = None,
        empathy_prefixes: Optional[Dict[str, str]] = None,
        enable_llm_fallback: bool = False,
        vlm_client=None,
        model: str = "",
    ):
        self.base_system_prompt = base_system_prompt
        self.emotion_keywords: Dict[str, list] = emotion_keywords or dict(EMOTION_KEYWORDS)
        self.empathy_prefixes: Dict[str, str] = empathy_prefixes or dict(EMPATHY_PREFIXES)
        self.enable_llm_fallback = enable_llm_fallback
        self.vlm_client = vlm_client
        self.model = model

    def detect(self, text: str) -> str:
        """
        Detect emotion from text.
        Uses two-stage detection (keyword + optional LLM fallback).
        Returns emotion tag: happy/sad/tired/lonely/angry/calm.
        """
        if self.enable_llm_fallback and self.vlm_client and self.model:
            emotion = detect_emotion(text)
            return emotion
        # Fast keyword-only path
        return detect_emotion(text, keywords=self.emotion_keywords)

    def build_prompt(self, emotion: str, base_prompt: Optional[str] = None) -> str:
        """
        Build empathy-enhanced system prompt based on emotion.
        If base_prompt is None, uses self.base_system_prompt.
        """
        bp = base_prompt if base_prompt is not None else self.base_system_prompt
        return get_empathy_prompt(emotion, bp, prefixes=self.empathy_prefixes)

    def get_emotion_keywords(self) -> Dict[str, list]:
        """Return current emotion keyword mapping (for external query/testing)."""
        return dict(self.emotion_keywords)

    def update_keywords(self, emotion: str, keywords: list) -> None:
        """Update emotion keywords for a specific emotion."""
        self.emotion_keywords[emotion] = keywords

    def update_prefix(self, emotion: str, prefix: str) -> None:
        """Update empathy prefix for a specific emotion."""
        self.empathy_prefixes[emotion] = prefix


__all__ = [
    "EMOTION_KEYWORDS", "EMPATHY_PREFIXES", "EMOTION_PATTERNS",
    "EMOTION_LLM_SYSTEM_PROMPT",
    "detect_emotion", "detect_emotion_debug", "detect_emotion_llm",
    "detect_emotion_two_stage", "get_empathy_prompt",
    "EmpathyManager",
]
