"""LLM service-layer semantic response cache unit tests."""

from __future__ import annotations

from typing import Any

import asyncio
import time

import pytest

from src.common.data_models.llm_service_data_models import LLMGenerationOptions, LLMResponseResult
from src.llm_models.payload_content.message import MessageBuilder
from src.services.llm_response_cache import (
    LLMResponseContentCache,
    build_response_cache_key,
    clear_response_cache,
    get_response_cache_stats,
    should_skip_response_cache,
)
from src.services.llm_service import LLMServiceClient


@pytest.fixture(autouse=True)
def _enable_and_reset_response_cache(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAIBOT_LLM_RESPONSE_CACHE", "1")
    monkeypatch.setenv("MAIBOT_LLM_RESPONSE_CACHE_TTL_SECONDS", "600")
    asyncio.run(clear_response_cache())
    yield
    asyncio.run(clear_response_cache())
    monkeypatch.delenv("MAIBOT_LLM_RESPONSE_CACHE", raising=False)
    monkeypatch.delenv("MAIBOT_LLM_RESPONSE_CACHE_TTL_SECONDS", raising=False)


@pytest.fixture
def llm_client(monkeypatch: pytest.MonkeyPatch) -> LLMServiceClient:
    """Build a unit-testable client without real task config resolution."""

    monkeypatch.setattr(
        "src.services.llm_service._resolve_task_name",
        lambda task_name: task_name or "utils",
    )

    class _DummyOrchestrator:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def generate_response_async(self, **kwargs: Any) -> LLMResponseResult:
            raise NotImplementedError

        async def generate_response_with_message_async(self, **kwargs: Any) -> LLMResponseResult:
            raise NotImplementedError

        async def generate_response_for_image(self, **kwargs: Any) -> LLMResponseResult:
            raise NotImplementedError

    monkeypatch.setattr("src.services.llm_service.LLMOrchestrator", _DummyOrchestrator)
    return LLMServiceClient(task_name="utils", request_type="unit.cache")


def test_build_response_cache_key_is_stable_for_same_payload() -> None:
    key_a = build_response_cache_key(
        task_name="utils",
        request_type="unit.test",
        prompt_payload='{"messages":[{"role":"user","parts":[{"type":"text","text":"hi"}]}]}',
        model_name="m1",
        temperature=0.1,
        max_tokens=128,
        response_format=None,
        tool_options=None,
    )
    key_b = build_response_cache_key(
        task_name="utils",
        request_type="unit.test",
        prompt_payload='{"messages":[{"role":"user","parts":[{"type":"text","text":"hi"}]}]}',
        model_name="m1",
        temperature=0.1,
        max_tokens=128,
        response_format=None,
        tool_options=None,
    )
    key_c = build_response_cache_key(
        task_name="utils",
        request_type="unit.test",
        prompt_payload='{"messages":[{"role":"user","parts":[{"type":"text","text":"hello"}]}]}',
        model_name="m1",
        temperature=0.1,
        max_tokens=128,
        response_format=None,
        tool_options=None,
    )
    assert key_a == key_b
    assert key_a != key_c


def test_should_skip_response_cache_policy() -> None:
    skip, reason = should_skip_response_cache(tool_options=[{"name": "x"}])
    assert skip is True
    assert reason == "tools"

    skip, reason = should_skip_response_cache(temperature=0.9)
    assert skip is True
    assert "temperature" in reason

    skip, reason = should_skip_response_cache(interrupt_flag=object())
    assert skip is True
    assert reason == "interrupt_flag"

    skip, reason = should_skip_response_cache(model_dependent_messages=True)
    assert skip is True
    assert reason == "model_dependent_messages"

    skip, reason = should_skip_response_cache(temperature=0.1)
    assert skip is False
    assert reason == ""


@pytest.mark.asyncio
async def test_content_cache_ttl_and_deepcopy() -> None:
    cache = LLMResponseContentCache()
    original = LLMResponseResult(response="hello", model_name="m1", prompt_tokens=3)

    await cache.set("k1", original)
    hit = await cache.get("k1")
    assert hit is not None
    assert hit.response == "hello"
    assert hit is not original

    hit.response = "mutated"
    hit_again = await cache.get("k1")
    assert hit_again is not None
    assert hit_again.response == "hello"

    cache._entries["k1"].expires_at = time.monotonic() - 1  # noqa: SLF001 - unit test
    assert await cache.get("k1") is None
    stats = cache.snapshot_stats()
    assert stats["hits"] == 2
    assert stats["misses"] >= 1


@pytest.mark.asyncio
async def test_generate_response_uses_content_cache(
    monkeypatch: pytest.MonkeyPatch,
    llm_client: LLMServiceClient,
) -> None:
    call_count = {"n": 0}

    async def fake_generate_response_async(**kwargs: Any) -> LLMResponseResult:
        call_count["n"] += 1
        return LLMResponseResult(
            response=f"answer-{call_count['n']}",
            model_name="mock-model",
            prompt_tokens=10,
            completion_tokens=2,
            total_tokens=12,
        )

    monkeypatch.setattr(llm_client._orchestrator, "generate_response_async", fake_generate_response_async)

    options = LLMGenerationOptions(temperature=0.0, max_tokens=64)
    first = await llm_client.generate_response("same prompt", options=options)
    second = await llm_client.generate_response("same prompt", options=options)
    third = await llm_client.generate_response("different prompt", options=options)

    assert first.response == "answer-1"
    assert second.response == "answer-1"
    assert third.response == "answer-2"
    assert call_count["n"] == 2

    stats = get_response_cache_stats()
    assert stats["hits"] >= 1
    assert stats["stores"] >= 2


@pytest.mark.asyncio
async def test_generate_response_skips_cache_when_tools(
    monkeypatch: pytest.MonkeyPatch,
    llm_client: LLMServiceClient,
) -> None:
    call_count = {"n": 0}

    async def fake_generate_response_async(**kwargs: Any) -> LLMResponseResult:
        call_count["n"] += 1
        return LLMResponseResult(response=f"tool-answer-{call_count['n']}", model_name="mock-model")

    monkeypatch.setattr(llm_client._orchestrator, "generate_response_async", fake_generate_response_async)

    options = LLMGenerationOptions(
        temperature=0.0,
        tool_options=[{"type": "function", "function": {"name": "demo"}}],
    )
    first = await llm_client.generate_response("prompt", options=options)
    second = await llm_client.generate_response("prompt", options=options)

    assert first.response == "tool-answer-1"
    assert second.response == "tool-answer-2"
    assert call_count["n"] == 2


@pytest.mark.asyncio
async def test_generate_response_with_messages_cache(
    monkeypatch: pytest.MonkeyPatch,
    llm_client: LLMServiceClient,
) -> None:
    call_count = {"n": 0}

    async def fake_generate_with_message_async(**kwargs: Any) -> LLMResponseResult:
        call_count["n"] += 1
        return LLMResponseResult(response=f"msg-{call_count['n']}", model_name="mock-model")

    monkeypatch.setattr(
        llm_client._orchestrator,
        "generate_response_with_message_async",
        fake_generate_with_message_async,
    )

    def message_factory(_client: Any) -> list:
        return [MessageBuilder().add_text_content("factory prompt").build()]

    options = LLMGenerationOptions(temperature=0.0)
    first = await llm_client.generate_response_with_messages(message_factory, options=options)
    second = await llm_client.generate_response_with_messages(message_factory, options=options)

    assert first.response == "msg-1"
    assert second.response == "msg-1"
    assert call_count["n"] == 1


@pytest.mark.asyncio
async def test_model_dependent_message_factory_skips_cache(
    monkeypatch: pytest.MonkeyPatch,
    llm_client: LLMServiceClient,
) -> None:
    call_count = {"n": 0}

    async def fake_generate_with_message_async(**kwargs: Any) -> LLMResponseResult:
        call_count["n"] += 1
        return LLMResponseResult(response=f"dep-{call_count['n']}", model_name="mock-model")

    monkeypatch.setattr(
        llm_client._orchestrator,
        "generate_response_with_message_async",
        fake_generate_with_message_async,
    )

    def message_factory(_client: Any, _model_info: Any = None) -> list:
        return [MessageBuilder().add_text_content("depends on model").build()]

    options = LLMGenerationOptions(temperature=0.0)
    first = await llm_client.generate_response_with_messages(message_factory, options=options)
    second = await llm_client.generate_response_with_messages(message_factory, options=options)

    assert first.response == "dep-1"
    assert second.response == "dep-2"
    assert call_count["n"] == 2
