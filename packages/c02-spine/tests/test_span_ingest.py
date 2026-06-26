"""Fail-closed validation tests for span ingestion."""

from __future__ import annotations

import pytest
from antfarm_c02_spine import SqliteAuditLog
from antfarm_c02_spine.audit_log import SpanValidationError


def test_malformed_span_not_a_dict_is_rejected():
    log = SqliteAuditLog(":memory:")
    with pytest.raises(SpanValidationError):
        log.ingest_span("not-a-dict")  # type: ignore[arg-type]
    assert log.read_all() == []  # nothing silently stored


def test_empty_span_is_rejected():
    log = SqliteAuditLog(":memory:")
    with pytest.raises(SpanValidationError):
        log.ingest_span({})
    assert log.read_all() == []


def test_wrong_schema_span_without_genai_attrs_is_rejected():
    log = SqliteAuditLog(":memory:")
    # Looks like telemetry but carries no gen_ai.* signal -> wrong schema.
    with pytest.raises(SpanValidationError):
        log.ingest_span({"http.method": "POST", "duration_ms": 5})
    assert log.read_all() == []


def test_valid_genai_span_is_accepted():
    log = SqliteAuditLog(":memory:")
    rec = log.ingest_span({"gen_ai.request.model": "gpt-4o"}, trace_id="t")
    assert rec.kind == "span"
    assert log.verify_chain().intact is True
