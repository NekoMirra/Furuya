"""回复必要性评分单元测试。"""

from __future__ import annotations

from src.maisaka.reply_necessity import (
    REPLY_NECESSITY_TRIGGER_SCORE,
    ReplyNecessityInput,
    score_reply_necessity,
)


def _base_input(**overrides):
    data = dict(
        texts=["普通闲聊内容"],
        pending_count=1,
        trigger_threshold=4,
        has_at=False,
        has_mention=False,
        is_group_chat=True,
        focus_active=False,
        recent_self_replies=0,
        recent_window_messages=0,
        effective_frequency=0.2,
        idle_seconds=0.0,
        idle_reached_average=False,
    )
    data.update(overrides)
    return ReplyNecessityInput(**data)


def test_no_frequency_multiplier_on_final_score():
    """频率不应再压低 final（S2）。"""
    low = score_reply_necessity(_base_input(effective_frequency=0.1, has_at=True))
    high = score_reply_necessity(_base_input(effective_frequency=1.0, has_at=True))
    # @ = 100 relevance，两边 final 应同为 100（无内容惩罚时）
    assert low.score == high.score
    assert "倍率" not in low.detail


def test_at_force_trigger():
    result = score_reply_necessity(_base_input(has_at=True, texts=["@麦麦 在吗"]))
    assert result.force_trigger is True
    assert result.components["force_trigger"] is True
    assert result.score >= REPLY_NECESSITY_TRIGGER_SCORE


def test_components_present_for_observability():
    result = score_reply_necessity(_base_input(texts=["这个怎么弄？帮我看看"], has_mention=True))
    assert "relevance" in result.components
    assert "content" in result.components
    assert "pressure" in result.components
    assert "would_trigger" in result.components


def test_ordinary_group_low_score_without_signals():
    result = score_reply_necessity(_base_input(texts=["哈哈"], pending_count=1))
    # 短反应扣分，无相关度
    assert result.score < REPLY_NECESSITY_TRIGGER_SCORE
    assert result.force_trigger is False
