"""Functional + fail-closed tests for the real OTel SpanExporter -> audit log path.

These exercise a *real* in-process OpenTelemetry TracerProvider wired to our custom
exporter (SimpleSpanProcessor), emitting synthetic GenAI spans, then reconstructing
the full trajectory FROM THE AUDIT LOG ALONE via by_trace().
"""

from __future__ import annotations

from antfarm_c02_spine import REDACTED, build_tracer_provider
from antfarm_c02_spine.otel_exporter import (
    SEMCONV_OPT_IN_ENV,
    SEMCONV_OPT_IN_VALUE,
    AuditLogSpanExporter,
    enable_genai_semconv,
)
from opentelemetry.semconv._incubating.attributes import gen_ai_attributes as G


def _emit_chat_turn(tracer, model: str, prompt: str, completion: str):
    """Emit one synthetic GenAI 'chat' span using experimental semconv attrs."""
    with tracer.start_as_current_span("chat") as span:
        span.set_attribute(G.GEN_AI_OPERATION_NAME, "chat")
        span.set_attribute(G.GEN_AI_SYSTEM, "openai")
        span.set_attribute(G.GEN_AI_REQUEST_MODEL, model)
        span.set_attribute(G.GEN_AI_RESPONSE_MODEL, f"{model}-2024")
        span.set_attribute(G.GEN_AI_USAGE_INPUT_TOKENS, 11)
        span.set_attribute(G.GEN_AI_USAGE_OUTPUT_TOKENS, 7)
        span.set_attribute(G.GEN_AI_RESPONSE_FINISH_REASONS, ["stop"])
        span.set_attribute(G.GEN_AI_PROMPT, prompt)
        span.set_attribute(G.GEN_AI_COMPLETION, completion)


def test_setup_helper_opts_into_experimental_semconv():
    enable_genai_semconv()
    import os

    assert os.environ[SEMCONV_OPT_IN_ENV] == SEMCONV_OPT_IN_VALUE


def test_trajectory_reconstructable_from_log_alone():
    provider, log = build_tracer_provider(db_path=":memory:")
    tracer = provider.get_tracer("test")

    # A multi-turn trajectory within a single trace (a parent span groups them).
    with tracer.start_as_current_span("agent.run"):
        _emit_chat_turn(tracer, "gpt-4o", "first user msg", "first answer")
        _emit_chat_turn(tracer, "gpt-4o", "second user msg", "second answer")

    provider.shutdown()

    all_records = log.read_all()
    span_records = [r for r in all_records if r.kind == "span"]
    # The parent "agent.run" span has no gen_ai.* attrs -> not ingested.
    assert len(span_records) == 2

    # All chat spans share one trace_id; reconstruct via by_trace ALONE.
    trace_id = span_records[0].trace_id
    assert trace_id is not None
    by_trace = log.by_trace(trace_id)
    assert [r.seq for r in by_trace] == sorted(r.seq for r in by_trace)  # ordered
    assert len(by_trace) == 2  # completeness: both turns present

    # Trajectory content fields are redacted; telemetry intact.
    for rec in by_trace:
        assert rec.payload[G.GEN_AI_PROMPT] == REDACTED
        assert rec.payload[G.GEN_AI_COMPLETION] == REDACTED
        assert rec.payload[G.GEN_AI_REQUEST_MODEL] == "gpt-4o"
        assert rec.payload[G.GEN_AI_USAGE_INPUT_TOKENS] == 11
        assert "otel.span.name" in rec.payload
        assert "otel.span.start_time_unix_nano" in rec.payload

    # Chain is intact end to end.
    assert log.verify_chain().intact is True


def test_non_genai_spans_are_skipped_not_errored():
    provider, log = build_tracer_provider(db_path=":memory:")
    tracer = provider.get_tracer("test")
    with tracer.start_as_current_span("plain.http") as span:
        span.set_attribute("http.method", "GET")
    provider.shutdown()
    # No gen_ai.* -> not our telemetry -> nothing recorded, no error event.
    assert log.read_all() == []


def test_exporter_records_error_event_for_malformed_genai_span():
    """A span whose only gen_ai.* signal fails ingest validation must be captured
    as an error event (fail-closed), not silently dropped. We drive the exporter
    directly with a stub span to simulate a malformed-but-genai-tagged span."""
    from antfarm_c02_spine import SqliteAuditLog

    log = SqliteAuditLog(":memory:")
    exporter = AuditLogSpanExporter(log)

    class _StubStatus:
        from opentelemetry.trace import StatusCode

        status_code = StatusCode.UNSET

    class _StubCtx:
        trace_id = 0x0  # falsy trace id -> exporter passes trace_id=None
        span_id = 0xABC

    class _StubSpan:
        name = "weird"
        # gen_ai.* present so it is *our* telemetry, but we monkeypatch the log's
        # validator to reject it, simulating a malformed/wrong-schema gen_ai span.
        attributes = {"gen_ai.request.model": "x"}
        parent = None
        start_time = 1
        end_time = 2
        status = _StubStatus()

        def get_span_context(self):
            return _StubCtx()

    # Force ingest to treat this span as malformed.
    from antfarm_c02_spine.audit_log import SpanValidationError

    def _always_reject(span, trace_id=None):
        raise SpanValidationError("simulated malformed span")

    log.ingest_span = _always_reject  # type: ignore[assignment]

    result = exporter.export([_StubSpan()])
    from opentelemetry.sdk.trace.export import SpanExportResult

    assert result == SpanExportResult.SUCCESS  # pipeline not stalled
    records = log.read_all()
    assert len(records) == 1
    assert records[0].kind == "error"
    assert records[0].payload["error"] == "span_validation_failed"
