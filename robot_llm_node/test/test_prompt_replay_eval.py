from robot_llm_node.utils.prompt_replay_eval import (
    COMFORT_CLICHES,
    REPLAY_CASES,
    analyze_reply,
    summarize_analyses,
)


def test_replay_cases_cover_target_scenarios():
    assert len(REPLAY_CASES) >= 12
    emotions = {case["emotion"] for case in REPLAY_CASES}
    assert {"happy", "sad", "tired", "lonely", "angry", "calm"} <= emotions


def test_analyze_reply_detects_question_endings_and_cliches():
    reply = "😔我会一直陪着你，慢慢聊？"

    analysis = analyze_reply("sad", "老板刚刚又说我了", reply)

    assert analysis["question_ending"] is True
    assert analysis["comfort_cliche_hit"] is True
    assert set(COMFORT_CLICHES) & set(analysis["matched_cliches"])


def test_analyze_reply_flags_flat_happy_replies():
    analysis = analyze_reply("happy", "今天项目终于搞定了", "😊好的，知道了。")

    assert analysis["flat_happy_hit"] is True


def test_happy_reply_with_energy_is_not_flagged_as_flat():
    analysis = analyze_reply("happy", "今天项目终于搞定了", "😊哇，这下是真能松口气了。")

    assert analysis["flat_happy_hit"] is False


def test_analyze_reply_detects_space_after_emoji_and_low_mood_calm_reply():
    analysis = analyze_reply("calm", "晚上吃什么比较好", "😔 晚上随便吃点？")

    assert analysis["emoji_spacing_hit"] is True
    assert analysis["calm_mismatch_hit"] is True
    assert analysis["question_ending"] is True


def test_summarize_analyses_counts_rates():
    analyses = [
        analyze_reply("happy", "项目搞定了", "😊好的，知道了。"),
        analyze_reply("sad", "我有点难受", "😔先缓缓。"),
        analyze_reply("tired", "今天好累", "😔我会一直陪着你？"),
        analyze_reply("calm", "晚上吃什么比较好", "😔 晚上随便吃点？"),
    ]

    summary = summarize_analyses(analyses)

    assert summary["total_cases"] == 4
    assert summary["question_ending_count"] == 2
    assert summary["comfort_cliche_hits"] == 1
    assert summary["flat_happy_hits"] == 1
    assert summary["emoji_spacing_hits"] == 1
    assert summary["calm_mismatch_hits"] == 1
    assert summary["happy_case_count"] == 1
    assert summary["calm_case_count"] == 1


def test_format_summary_report_contains_target_metrics():
    from robot_llm_node.utils.prompt_replay_eval import format_summary_report

    report = format_summary_report({
        "total_cases": 12,
        "happy_case_count": 2,
        "calm_case_count": 2,
        "question_ending_count": 3,
        "question_ending_rate": 0.25,
        "comfort_cliche_hits": 1,
        "comfort_cliche_rate": 0.0833,
        "flat_happy_hits": 1,
        "flat_happy_rate": 0.5,
        "emoji_spacing_hits": 1,
        "emoji_spacing_rate": 0.0833,
        "calm_mismatch_hits": 1,
        "calm_mismatch_rate": 0.5,
    })

    assert "question_ending_rate" in report
    assert "comfort_cliche_hits" in report
    assert "flat_happy_hits" in report
    assert "emoji_spacing_hits" in report
    assert "calm_mismatch_hits" in report
    assert "12" in report
