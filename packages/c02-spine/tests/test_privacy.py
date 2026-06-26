"""Privacy redaction tests for PrivacyPolicy and ingest_span integration."""

from __future__ import annotations

from antfarm_c02_spine import REDACTED, PrivacyPolicy, SqliteAuditLog


def _span_with_content() -> dict:
    return {
        "gen_ai.system": "openai",
        "gen_ai.request.model": "gpt-4o",
        "gen_ai.response.model": "gpt-4o-2024",
        "gen_ai.usage.input_tokens": 42,
        "gen_ai.usage.output_tokens": 17,
        "gen_ai.response.finish_reasons": ["stop"],
        "gen_ai.response.id": "resp_123",
        # content-bearing:
        "gen_ai.prompt": "SECRET PROMPT with PII",
        "gen_ai.completion": "SECRET COMPLETION",
        "gen_ai.prompt.0.content": "indexed prompt content",
        "gen_ai.input.messages": [{"role": "user", "content": "hi"}],
    }


def test_default_redacts_content_keeps_telemetry():
    policy = PrivacyPolicy()  # capture_content=False by default
    out = policy.redact(_span_with_content())
    # Content redacted:
    assert out["gen_ai.prompt"] == REDACTED
    assert out["gen_ai.completion"] == REDACTED
    assert out["gen_ai.prompt.0.content"] == REDACTED
    assert out["gen_ai.input.messages"] == REDACTED
    # Telemetry survives verbatim:
    assert out["gen_ai.request.model"] == "gpt-4o"
    assert out["gen_ai.response.model"] == "gpt-4o-2024"
    assert out["gen_ai.usage.input_tokens"] == 42
    assert out["gen_ai.usage.output_tokens"] == 17
    assert out["gen_ai.response.finish_reasons"] == ["stop"]
    assert out["gen_ai.response.id"] == "resp_123"
    assert out["gen_ai.system"] == "openai"


def test_capture_content_true_keeps_content():
    policy = PrivacyPolicy(capture_content=True)
    out = policy.redact(_span_with_content())
    assert out["gen_ai.prompt"] == "SECRET PROMPT with PII"
    assert out["gen_ai.completion"] == "SECRET COMPLETION"


def test_generic_message_body_fields_redacted_by_default():
    policy = PrivacyPolicy()
    out = policy.redact({"input": "x", "output": "y", "content": "z", "model": "m"})
    assert out["input"] == REDACTED
    assert out["output"] == REDACTED
    assert out["content"] == REDACTED
    assert out["model"] == "m"


def test_ingest_span_stores_redacted_payload_by_default():
    log = SqliteAuditLog(":memory:")
    rec = log.ingest_span(_span_with_content(), trace_id="trace-1")
    assert rec.kind == "span"
    assert rec.payload["gen_ai.prompt"] == REDACTED
    assert rec.payload["gen_ai.completion"] == REDACTED
    # Telemetry survived into the durable record:
    assert rec.payload["gen_ai.usage.input_tokens"] == 42
    assert rec.payload["gen_ai.request.model"] == "gpt-4o"


def test_ingest_span_capture_content_policy_keeps_content():
    log = SqliteAuditLog(":memory:", privacy=PrivacyPolicy(capture_content=True))
    rec = log.ingest_span(_span_with_content(), trace_id="trace-1")
    assert rec.payload["gen_ai.prompt"] == "SECRET PROMPT with PII"


def test_redaction_recurses_into_nested_containers():
    """Content buried under a telemetry-keyed dict/list is still redacted
    (fail-closed on privacy holds for non-flat payloads, not only flat OTel attrs)."""
    policy = PrivacyPolicy()
    out = policy.redact(
        {
            "gen_ai.request": {  # telemetry-keyed container hiding content
                "model": "gpt-4o",
                "prompt": "SECRET nested prompt",
                "messages": [{"role": "user", "content": "nested secret"}],
            },
            "events": [
                {"name": "ok", "gen_ai.completion": "SECRET nested completion"},
            ],
            "gen_ai.usage.input_tokens": 7,
        }
    )
    assert out["gen_ai.request"]["prompt"] == REDACTED
    assert out["gen_ai.request"]["messages"] == REDACTED
    assert out["events"][0]["gen_ai.completion"] == REDACTED
    # Non-content telemetry, nested or flat, survives:
    assert out["gen_ai.request"]["model"] == "gpt-4o"
    assert out["events"][0]["name"] == "ok"
    assert out["gen_ai.usage.input_tokens"] == 7
