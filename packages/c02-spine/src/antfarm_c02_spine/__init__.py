"""C0.2 — Observability & audit spine.

Public surface lives in :mod:`antfarm_c02_spine.contract`; re-exported here for
convenience. A hash-chained, append-only SQLite audit log fed by a real
OpenTelemetry GenAI span exporter, with an opt-in Langfuse fan-out.
"""

from .contract import (
    REDACTED,
    AuditLogSpanExporter,
    LangfuseConfigError,
    LangfuseExporterAdapter,
    PrivacyPolicy,
    SpanValidationError,
    SqliteAuditLog,
    build_tracer_provider,
    enable_genai_semconv,
)

__version__ = "0.1.0"

__all__ = [
    "SqliteAuditLog",
    "SpanValidationError",
    "PrivacyPolicy",
    "REDACTED",
    "AuditLogSpanExporter",
    "build_tracer_provider",
    "enable_genai_semconv",
    "LangfuseExporterAdapter",
    "LangfuseConfigError",
]
