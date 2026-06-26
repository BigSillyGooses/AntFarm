"""A real OpenTelemetry SpanExporter that lands GenAI spans in the audit spine.

The audit log is the SOLE write path: :class:`AuditLogSpanExporter.export` maps each
``ReadableSpan`` carrying ``gen_ai.*`` attributes into a kind="span" audit record via
:meth:`SqliteAuditLog.ingest_span`, applying the :class:`PrivacyPolicy`. Spans with no
GenAI signal are skipped (they are not telemetry we own); a span that *looks* like a
GenAI span but is malformed is recorded as a kind="error" event (fail-closed: the
export still reports SUCCESS so the OTel pipeline does not retry-storm, but the failure
is durably captured, never silently dropped).

The experimental GenAI semantic conventions are opt-in; :func:`build_tracer_provider`
sets ``OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental`` so downstream
instrumentation emits the ``gen_ai.*`` attribute shape this exporter consumes.
"""

from __future__ import annotations

import os
from collections.abc import Sequence

from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)

from .audit_log import SpanValidationError, SqliteAuditLog
from .privacy import PrivacyPolicy

# Opt-in token for the experimental GenAI semantic conventions.
SEMCONV_OPT_IN_ENV = "OTEL_SEMCONV_STABILITY_OPT_IN"
SEMCONV_OPT_IN_VALUE = "gen_ai_latest_experimental"


def _trace_id_hex(span: ReadableSpan) -> str | None:
    ctx = span.get_span_context()
    if ctx is None or not ctx.trace_id:
        return None
    return format(ctx.trace_id, "032x")


def _span_id_hex(span: ReadableSpan) -> str | None:
    ctx = span.get_span_context()
    if ctx is None or not ctx.span_id:
        return None
    return format(ctx.span_id, "016x")


def _is_genai_span(attributes: dict) -> bool:
    return any(isinstance(k, str) and k.startswith("gen_ai.") for k in attributes)


class AuditLogSpanExporter(SpanExporter):
    """OTel SpanExporter writing GenAI spans into a :class:`SqliteAuditLog`.

    The audit log is the only durable sink; this exporter never writes elsewhere.
    Construct with an existing log so the same hash chain spans process restarts.
    """

    def __init__(self, audit_log: SqliteAuditLog):
        self._audit_log = audit_log
        self._shutdown = False

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        if self._shutdown:
            return SpanExportResult.FAILURE
        for span in spans:
            attributes = dict(span.attributes or {})
            if not _is_genai_span(attributes):
                # Not our telemetry; leave for other exporters. Not an error.
                continue
            payload = self._build_payload(span, attributes)
            trace_id = _trace_id_hex(span)
            try:
                self._audit_log.ingest_span(payload, trace_id=trace_id)
            except SpanValidationError as exc:
                # Fail-closed: capture the rejection durably instead of dropping it.
                self._audit_log.append(
                    kind="error",
                    actor=self._audit_log.actor,
                    payload={
                        "error": "span_validation_failed",
                        "detail": str(exc),
                        "span_name": span.name,
                        "gen_ai.attributes_present": sorted(
                            k for k in attributes if isinstance(k, str) and k.startswith("gen_ai.")
                        ),
                    },
                    trace_id=trace_id,
                )
        return SpanExportResult.SUCCESS

    @staticmethod
    def _build_payload(span: ReadableSpan, attributes: dict) -> dict:
        payload: dict = dict(attributes)
        # Carry span-level identity/timing so a trajectory is reconstructable from
        # the log alone (these are non-content telemetry, never redacted).
        payload["otel.span.name"] = span.name
        payload["otel.span.id"] = _span_id_hex(span)
        if span.parent is not None:
            payload["otel.span.parent_id"] = format(span.parent.span_id, "016x")
        if span.start_time is not None:
            payload["otel.span.start_time_unix_nano"] = span.start_time
        if span.end_time is not None:
            payload["otel.span.end_time_unix_nano"] = span.end_time
        if span.status is not None:
            payload["otel.span.status_code"] = span.status.status_code.name
        return payload

    def shutdown(self) -> None:
        self._shutdown = True

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return True


def enable_genai_semconv() -> None:
    """Opt in to the experimental GenAI semantic conventions for this process."""
    os.environ.setdefault(SEMCONV_OPT_IN_ENV, SEMCONV_OPT_IN_VALUE)


def build_tracer_provider(
    audit_log: SqliteAuditLog | None = None,
    *,
    db_path: str = ":memory:",
    privacy: PrivacyPolicy | None = None,
) -> tuple[TracerProvider, SqliteAuditLog]:
    """Build an in-process TracerProvider wired to the audit-log exporter.

    Uses a ``SimpleSpanProcessor`` so spans land synchronously (deterministic for
    tests and tight audit latency). Returns the provider and the underlying log so
    callers can read/verify the chain. Opts in to the experimental GenAI semconv.
    """
    enable_genai_semconv()
    log = audit_log or SqliteAuditLog(db_path, privacy=privacy)
    exporter = AuditLogSpanExporter(log)
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider, log
