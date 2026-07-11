"""LLM 熔断器单元测试。"""

from __future__ import annotations

from src.llm_models.circuit_breaker import LLMCircuitBreaker


def test_opens_after_threshold_failures():
    breaker = LLMCircuitBreaker(failure_threshold=3, base_cooldown_sec=30.0, max_cooldown_sec=60.0)
    for i in range(3):
        permit = breaker.try_acquire("prov_a", "m1")
        assert permit.allowed
        breaker.record_failure(permit, f"err{i}")
    denied = breaker.try_acquire("prov_a", "m1")
    assert denied.allowed is False
    assert "熔断" in denied.reason


def test_success_resets_failures():
    breaker = LLMCircuitBreaker(failure_threshold=3, base_cooldown_sec=30.0)
    for _ in range(2):
        p = breaker.try_acquire("prov_b")
        breaker.record_failure(p, "x")
    p = breaker.try_acquire("prov_b")
    breaker.record_success(p)
    p2 = breaker.try_acquire("prov_b")
    assert p2.allowed
    statuses = breaker.get_statuses()
    assert statuses["prov_b"]["state"] == "closed"
    assert statuses["prov_b"]["consecutive_failures"] == 0


def test_providers_isolated():
    breaker = LLMCircuitBreaker(failure_threshold=2, base_cooldown_sec=10.0)
    for _ in range(2):
        p = breaker.try_acquire("bad")
        breaker.record_failure(p, "e")
    assert breaker.try_acquire("bad").allowed is False
    assert breaker.try_acquire("good").allowed is True
