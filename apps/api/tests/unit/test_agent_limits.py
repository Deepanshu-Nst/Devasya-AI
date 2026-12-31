"""Run limits and usage accounting (``Meter``)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from devasya_api.agents.limits import LimitReachedError, Meter, limits_from_settings
from devasya_api.core.config import Settings
from devasya_api.domain.agents import RunLimits


def limits(**kw: float) -> RunLimits:
    base = {
        "max_steps": 3,
        "max_tool_calls": 2,
        "max_llm_calls": 2,
        "token_budget": 100,
        "max_external_calls": 1,
        "timeout_seconds": 60.0,
        "max_retries": 2,
    }
    base.update(kw)
    return RunLimits.model_validate(base)


def test_limits_come_from_settings() -> None:
    settings = Settings(_env_file=None, app_env="test", agent_max_steps=5, agent_token_budget=5000)
    result = limits_from_settings(settings)
    assert (result.max_steps, result.token_budget) == (5, 5000)
    assert result.timeout_seconds == settings.agent_timeout_seconds


def test_steps_tool_calls_llm_calls_stop_at_the_limit() -> None:
    meter = Meter.new(limits(), None)
    for _ in range(3):
        meter.charge_step()
    with pytest.raises(LimitReachedError) as steps:
        meter.charge_step()
    assert steps.value.limit == "steps"
    assert steps.value.code == "limit_steps"
    meter.charge_tool_call(external=False)
    meter.charge_tool_call(external=False)
    with pytest.raises(LimitReachedError, match="tool calls"):
        meter.charge_tool_call(external=False)
    meter.check_llm()
    meter.check_llm()
    with pytest.raises(LimitReachedError) as llm:
        meter.check_llm()
    assert llm.value.limit == "llm_calls"
    assert meter.counters["llm_calls"] == 2  # a refused call is not counted


def test_external_calls_have_their_own_limit_and_count_as_tool_calls() -> None:
    meter = Meter.new(limits(max_tool_calls=5), None)
    meter.charge_tool_call(external=True)
    with pytest.raises(LimitReachedError) as err:
        meter.charge_tool_call(external=True)
    assert err.value.limit == "external_calls"
    assert meter.counters["tool_calls"] == 1
    assert meter.counters["external_calls"] == 1


def test_token_budget_trips_before_the_next_call() -> None:
    meter = Meter.new(limits(max_llm_calls=10), None)
    meter.check_llm()
    meter.add_tokens(60, 30)
    meter.check_llm()  # 90 < 100
    meter.add_tokens(8, 4)
    with pytest.raises(LimitReachedError) as err:
        meter.check_llm()
    assert err.value.limit == "token_budget"


def test_deadline() -> None:
    now = datetime.now(UTC)
    Meter.new(limits(), now + timedelta(seconds=5)).check_deadline(now)
    with pytest.raises(LimitReachedError) as err:
        Meter.new(limits(), now - timedelta(seconds=1)).check_deadline(now)
    assert err.value.limit == "timeout"
    Meter.new(limits(), None).check_deadline()  # no deadline: never trips


def test_counters_load_from_checkpointed_usage_and_window_resets_budget() -> None:
    meter = Meter.new(limits(), None)
    meter.load({"steps": 3, "tool_calls": 2, "llm_calls": 2})
    with pytest.raises(LimitReachedError):
        meter.charge_step()
    # after a user retry the window starts at the counters of the failed attempt
    meter.window_start = meter.snapshot()
    meter.charge_step()
    meter.charge_tool_call(external=False)
    assert meter.snapshot()["steps"] == 4  # lifetime counters keep growing
    meter.load({"steps": "x"})  # garbage never crashes the run
    assert meter.counters["steps"] == 0
