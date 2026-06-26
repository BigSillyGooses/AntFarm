"""Langfuse fan-out adapter tests: offline import-safety + gated real push."""

from __future__ import annotations

import os

import pytest
from antfarm_c02_spine import LangfuseConfigError, LangfuseExporterAdapter


def test_module_imports_and_constructs_without_creds(monkeypatch):
    # Import-safe with no env at all.
    for var in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"):
        monkeypatch.delenv(var, raising=False)
    adapter = LangfuseExporterAdapter()
    assert adapter.is_configured() is False


def test_endpoint_and_exporter_raise_without_creds(monkeypatch):
    for var in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        monkeypatch.delenv(var, raising=False)
    adapter = LangfuseExporterAdapter()
    with pytest.raises(LangfuseConfigError):
        adapter.endpoint()
    with pytest.raises(LangfuseConfigError):
        adapter.build_exporter()


def test_endpoint_built_from_explicit_creds():
    adapter = LangfuseExporterAdapter(
        public_key="pk", secret_key="sk", host="https://lf.example.com/"
    )
    assert adapter.is_configured() is True
    assert adapter.endpoint() == "https://lf.example.com/api/public/otel/v1/traces"


def test_default_host_used_when_unset(monkeypatch):
    monkeypatch.delenv("LANGFUSE_HOST", raising=False)
    adapter = LangfuseExporterAdapter(public_key="pk", secret_key="sk")
    assert adapter.endpoint() == "https://cloud.langfuse.com/api/public/otel/v1/traces"


@pytest.mark.integration
def test_real_push_to_langfuse():
    """Push a synthetic GenAI span to a REAL Langfuse via the adapter's OTLP
    exporter. Skipped offline (no LANGFUSE_* env)."""
    if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        pytest.skip("LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY not set")

    from antfarm_c02_spine.otel_exporter import enable_genai_semconv
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.semconv._incubating.attributes import gen_ai_attributes as G

    enable_genai_semconv()
    adapter = LangfuseExporterAdapter()
    provider = TracerProvider()
    provider.add_span_processor(adapter.span_processor())
    tracer = provider.get_tracer("c02-spine-integration")

    with tracer.start_as_current_span("chat") as span:
        span.set_attribute(G.GEN_AI_OPERATION_NAME, "chat")
        span.set_attribute(G.GEN_AI_SYSTEM, "openai")
        span.set_attribute(G.GEN_AI_REQUEST_MODEL, "gpt-4o")
        span.set_attribute(G.GEN_AI_USAGE_INPUT_TOKENS, 5)
        span.set_attribute(G.GEN_AI_USAGE_OUTPUT_TOKENS, 3)

    # force_flush returns True if the batch was exported without error.
    assert provider.force_flush() is True
    provider.shutdown()
