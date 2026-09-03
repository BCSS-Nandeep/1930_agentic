"""Guards for the two things that made live turns take ~40s.

1. Qwen3 reasoned before every answer (~550 output tokens instead of ~190) and
   overran max_tokens, truncating JSON into a full retry.
2. The LLM critic ran on any turn containing a digit, spending a second round
   trip to return "valid".
"""

from __future__ import annotations

import pytest

from app.agent.language_agent import needs_llm_critic
from app.config import get_settings
from app.llm.client import (
    _disable_thinking_kwarg,
    reset_thinking_support_for_tests,
    thinking_extra_body,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_thinking_support_for_tests()
    yield
    reset_thinking_support_for_tests()
    get_settings.cache_clear()


def test_thinking_is_disabled_by_default():
    assert get_settings().llm_disable_thinking is True
    body = thinking_extra_body()
    assert body == {"chat_template_kwargs": {"enable_thinking": False}}


def test_unsupported_server_stops_sending_the_kwarg():
    assert thinking_extra_body() != {}
    handled = _disable_thinking_kwarg(
        Exception("400: unexpected keyword argument 'chat_template_kwargs'")
    )
    assert handled is True
    # Subsequent calls must go out plain rather than failing forever.
    assert thinking_extra_body() == {}


def test_unrelated_errors_do_not_disable_the_kwarg():
    assert _disable_thinking_kwarg(Exception("connection reset by peer")) is False
    assert thinking_extra_body() != {}


def test_critic_skipped_for_a_single_unambiguous_amount():
    # "50000 UPI se gaye" — nothing for the critic to disambiguate.
    assert needs_llm_critic("UPI se 50000 chale gaye", {"financial_loss.amount": 50000}, 0.9) is False


def test_critic_runs_when_two_amounts_compete():
    assert needs_llm_critic("7000 ka product tha lekin 25000 kat gaye", {}, 0.9) is True


def test_critic_runs_on_corrections_and_low_confidence():
    assert needs_llm_critic("nahi, 45000 tha", {}, 0.9) is True
    assert needs_llm_critic("पैसा गया", {}, 0.3) is True
    assert needs_llm_critic("koi baat nahi", {"financial_loss.debit_legs": [{"amount": 1, "count": 1}]}, 0.9) is True
