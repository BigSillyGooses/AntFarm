"""Thin, lazily-connecting fan-out to Langfuse (v4.x) via its OTLP ingest endpoint.

Langfuse v4 exposes an OTLP/HTTP collector at ``{LANGFUSE_HOST}/api/public/otel``
(traces at ``.../v1/traces``) authenticated with Basic auth over the public/secret
key pair. This adapter is a *secondary* fan-out: the audit log remains the system of
record; Langfuse is for human-facing trace exploration.

Import-safe by construction: the module imports with NO credentials and NO running
Langfuse. Nothing connects until :meth:`LangfuseExporterAdapter.span_processor` (or
``export``) is invoked. The integration test exercises a real push; offline this
module is only imported and constructed against env, never connected.
"""

from __future__ import annotations

import base64
import os

_DEFAULT_HOST = "https://cloud.langfuse.com"
_OTEL_TRACES_PATH = "/api/public/otel/v1/traces"


class LangfuseConfigError(RuntimeError):
    """Raised when Langfuse credentials/host are required but absent."""


class LangfuseExporterAdapter:
    """Builds an OTLP/HTTP span exporter pointed at Langfuse, lazily.

    Reads ``LANGFUSE_PUBLIC_KEY`` / ``LANGFUSE_SECRET_KEY`` / ``LANGFUSE_HOST`` from
    the environment at *connect* time, not import time. Call
    :meth:`build_exporter` (or :meth:`span_processor`) to actually create the
    network-capable exporter.
    """

    def __init__(
        self,
        public_key: str | None = None,
        secret_key: str | None = None,
        host: str | None = None,
    ):
        # Captured but not validated here; resolution happens lazily so the module
        # and class are safe to import/construct with nothing configured.
        self._public_key = public_key
        self._secret_key = secret_key
        self._host = host

    def _resolve(self) -> tuple[str, str, str]:
        public_key = self._public_key or os.environ.get("LANGFUSE_PUBLIC_KEY")
        secret_key = self._secret_key or os.environ.get("LANGFUSE_SECRET_KEY")
        host = self._host or os.environ.get("LANGFUSE_HOST") or _DEFAULT_HOST
        if not public_key or not secret_key:
            raise LangfuseConfigError(
                "LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are required to connect "
                "to Langfuse (set env or pass to the adapter)."
            )
        return public_key, secret_key, host.rstrip("/")

    def is_configured(self) -> bool:
        """True if credentials are resolvable without raising."""
        try:
            self._resolve()
            return True
        except LangfuseConfigError:
            return False

    def _auth_header(self, public_key: str, secret_key: str) -> str:
        token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
        return f"Basic {token}"

    def endpoint(self) -> str:
        """Resolve the OTLP traces endpoint URL (raises if unconfigured)."""
        _, _, host = self._resolve()
        return f"{host}{_OTEL_TRACES_PATH}"

    def build_exporter(self):
        """Construct a real OTLP/HTTP ``SpanExporter`` for Langfuse (connects lazily).

        Import of the OTLP exporter is deferred to here so the module stays light
        and import-safe offline.
        """
        public_key, secret_key, host = self._resolve()
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        return OTLPSpanExporter(
            endpoint=f"{host}{_OTEL_TRACES_PATH}",
            headers={"Authorization": self._auth_header(public_key, secret_key)},
        )

    def span_processor(self):
        """Return a ``BatchSpanProcessor`` wrapping the Langfuse exporter."""
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        return BatchSpanProcessor(self.build_exporter())
