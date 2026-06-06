from robot_llm_node.conversation_profiles import SYSTEM_PROMPT_CH
from robot_llm_node.utils.empathy import EMPATHY_PREFIXES, get_empathy_prompt


def test_chinese_system_prompt_prefers_daily_conversation_over_overwrought_comfort():
    assert "像日常聊天一样自然" in SYSTEM_PROMPT_CH
    assert "不刻意煽情" in SYSTEM_PROMPT_CH
    assert "不过度安慰" in SYSTEM_PROMPT_CH
    assert "避免频繁使用" in SYSTEM_PROMPT_CH
    assert "我会一直陪着你" in SYSTEM_PROMPT_CH
    assert "慢慢聊" in SYSTEM_PROMPT_CH


def test_empathy_prompt_discourages_companion_cliches():
    lonely_prompt = get_empathy_prompt("lonely", "基础设定", prefixes=EMPATHY_PREFIXES)
    sad_prompt = get_empathy_prompt("sad", "基础设定", prefixes=EMPATHY_PREFIXES)

    assert "我在这里陪着你" not in lonely_prompt
    assert "让对方知道你在陪伴" not in sad_prompt
    assert "顺着用户刚提到的事继续聊" in lonely_prompt
    assert "先接住情绪" in sad_prompt


def test_chinese_system_prompt_includes_daily_chat_style_examples():
    assert "用户说：今天上班好累" in SYSTEM_PROMPT_CH
    assert "示例里可以有低能量收住、正常接话、轻松一点带起气氛这几种语气变化" in SYSTEM_PROMPT_CH
    assert "可以回：😔这班上得人都快没电了，先缓缓。" in SYSTEM_PROMPT_CH
    assert "不要回：😔辛苦了，我会一直陪着你。" in SYSTEM_PROMPT_CH
    assert "用户说：我有点想家" in SYSTEM_PROMPT_CH
    assert "可以回：😔这种时候最容易想家，心里会空一下。" in SYSTEM_PROMPT_CH
    assert "不要回：😔你不是一个人，我会一直在。" in SYSTEM_PROMPT_CH


def test_chinese_system_prompt_avoids_question_ending_every_turn():
    assert "不要每轮都用问句收尾" in SYSTEM_PROMPT_CH
    assert "有些回复用自然陈述句收住" in SYSTEM_PROMPT_CH
    assert "示例里可以有低能量收住、正常接话、轻松一点带起气氛这几种语气变化" in SYSTEM_PROMPT_CH
    assert "可以回：😔这班上得人都快没电了，先缓缓。" in SYSTEM_PROMPT_CH


def test_chinese_system_prompt_prefers_statements_for_calm_turns():
    assert "默认优先用自然陈述句收尾" in SYSTEM_PROMPT_CH
    assert "只有确实能推进聊天时，才偶尔加一句轻追问" in SYSTEM_PROMPT_CH
    assert "平静内容就按平静内容来接" in SYSTEM_PROMPT_CH
    assert "不要硬套成低落、委屈或需要被安慰的语气" in SYSTEM_PROMPT_CH
    assert "用户说：晚上吃什么比较好" in SYSTEM_PROMPT_CH
    assert "可以回：😊看你今天想吃热乎的，还是想省事一点。" in SYSTEM_PROMPT_CH
    assert "不要回：😔深夜挑食最容易纠结，先想想肚子最馋啥？" in SYSTEM_PROMPT_CH
