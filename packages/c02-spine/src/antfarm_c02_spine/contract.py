"""C0.2 public surface — the observability & audit spine.

Everything other compartments may use lives here. Internal modules may be
refactored freely as long as these names keep their meaning (stable, additive).
Depends only on ``antfarm_core``; no sibling-compartment imports.
"""

from __future__ import annotations

from .audit_log import SpanValidationError, SqliteAuditLog
from .langfuse_adapter import LangfuseConfigError, LangfuseExporterAdapter
from .otel_exporter import (
    AuditLogSpanExporter,
    build_tracer_provider,
    enable_genai_semconv,
)
from .privacy import REDACTED, PrivacyPolicy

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
