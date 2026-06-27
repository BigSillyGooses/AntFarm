"""The out-of-process policy-enforcement sidecar.

A *separate OS process* that owns the policy state. It imports ``cedarpy``, loads two
independent Cedar policy sets — an AUTHORIZATION set and an ESCALATION set — plus an
entity store, binds an ``AF_UNIX``/``SOCK_STREAM`` socket inside a ``0700`` directory,
and answers one ActionRequest per connection.

Two-pass evaluation (sound ESCALATE, block-by-default):
  1. Evaluate the ESCALATION policy set. If it yields ``Decision.Allow`` the action
     *matches an escalation rule* -> return ESCALATE (the effect is blocked and routed
     for higher-authority review).
  2. Otherwise evaluate the AUTHORIZATION set:
        Decision.Allow              -> ALLOW
        Decision.Deny | NoDecision  -> DENY   (deny-by-default)

The agent context never reaches this process's memory: it can only send an opaque
ActionRequest over the socket and read back a disposition. Policy text lives and dies
here.

Run as a module to launch standalone:
    python -m antfarm_c11_policy.sidecar --config <path-to-json>
The launcher in :mod:`antfarm_c11_policy.contract` spawns exactly this entrypoint.
"""

from __future__ import annotations

import json
import os
import socket
import sys
from typing import Any

import cedarpy

from .wire import (
    DISP_ALLOW,
    DISP_DENY,
    DISP_ERROR,
    DISP_ESCALATE,
    encode,
    read_frame,
)


def _matched_ids(result: cedarpy.AuthzResult) -> list[str]:
    """Stable matched-policy ids from diagnostics.

    Prefer the human ``@id(...)`` annotation when present, else the raw cedar policy
    id (``policy0`` ...). Deterministic order = the order cedar reports reasons.
    """
    diag = result.diagnostics
    annotations = getattr(diag, "id_annotations_by_reason", {}) or {}
    out: list[str] = []
    for reason in diag.reasons:
        out.append(annotations.get(reason, reason))
    return out


def evaluate(
    cedar_request: dict[str, Any],
    auth_policies: str,
    escalation_policies: str,
    entities: list[dict[str, Any]] | str,
) -> dict[str, Any]:
    """Pure two-pass evaluation. Returns a wire-response dict.

    Separated from the socket loop so it is unit-testable in-process and so the socket
    handler has a single, total ``try`` boundary around it.
    """
    # Pass 1: escalation. A match (Allow) means "this action must be escalated".
    if escalation_policies and escalation_policies.strip():
        esc = cedarpy.is_authorized(cedar_request, escalation_policies, entities)
        if esc.decision == cedarpy.Decision.Allow:
            return {
                "disposition": DISP_ESCALATE,
                "matched_policies": _matched_ids(esc),
                "reason": "escalation_rule_match",
                "errors": list(esc.diagnostics.errors),
            }

    # Pass 2: authorization. Allow -> ALLOW; everything else -> DENY (deny-by-default).
    auth = cedarpy.is_authorized(cedar_request, auth_policies, entities)
    if auth.decision == cedarpy.Decision.Allow:
        return {
            "disposition": DISP_ALLOW,
            "matched_policies": _matched_ids(auth),
            "reason": "permit_rule_match",
            "errors": list(auth.diagnostics.errors),
        }
    return {
        "disposition": DISP_DENY,
        "matched_policies": _matched_ids(auth),
        "reason": "deny_by_default" if not auth.diagnostics.reasons else "explicit_forbid",
        "errors": list(auth.diagnostics.errors),
    }


def serve(
    socket_path: str,
    auth_policies: str,
    escalation_policies: str,
    entities: list[dict[str, Any]] | str,
    *,
    ready_fd: int | None = None,
    backlog: int = 64,
) -> None:
    """Bind the UDS and serve requests until the socket is removed / process killed.

    The parent removes the socket file / kills the process to shut us down; we also
    handle ``KeyboardInterrupt`` for a clean standalone exit. ``ready_fd`` (if given)
    receives a single ``b"1"`` byte once the socket is listening, so the launcher can
    block until the sidecar is reachable without racing.
    """
    # Defence in depth: ensure the containing dir is private even if the launcher's
    # mkdir mode was altered by umask.
    parent = os.path.dirname(socket_path)
    if parent:
        try:
            os.chmod(parent, 0o700)
        except OSError:
            pass

    if os.path.exists(socket_path):
        os.unlink(socket_path)

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        srv.bind(socket_path)
        os.chmod(socket_path, 0o600)
        srv.listen(backlog)

        if ready_fd is not None:
            os.write(ready_fd, b"1")
            os.close(ready_fd)

        while True:
            try:
                conn, _ = srv.accept()
            except (KeyboardInterrupt, OSError):
                break
            with conn:
                _handle_conn(conn, auth_policies, escalation_policies, entities)
    finally:
        srv.close()
        try:
            if os.path.exists(socket_path):
                os.unlink(socket_path)
        except OSError:
            pass


def _handle_conn(conn, auth_policies, escalation_policies, entities) -> None:
    """Read one request frame, evaluate, write one response frame. Never raises out."""
    try:
        request = read_frame(conn)
        cedar_request = request["cedar_request"]
        response = evaluate(cedar_request, auth_policies, escalation_policies, entities)
        response["request_id"] = request.get("request_id")
    except Exception as exc:  # noqa: BLE001 — sidecar must never crash on bad input
        response = {
            "disposition": DISP_ERROR,
            "reason": f"sidecar_error:{type(exc).__name__}",
            "matched_policies": [],
            "errors": [str(exc)],
        }
    try:
        conn.sendall(encode(response))
    except OSError:
        pass


def _main(argv: list[str]) -> int:
    """Standalone entrypoint. Reads a JSON config: {socket_path, auth_policies,
    escalation_policies, entities, ready_fd?}."""
    # --config <path> | --config-fd <fd>
    cfg: dict[str, Any]
    if "--config" in argv:
        path = argv[argv.index("--config") + 1]
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
    elif "--config-fd" in argv:
        fd = int(argv[argv.index("--config-fd") + 1])
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    else:
        sys.stderr.write("sidecar: missing --config/--config-fd\n")
        return 2

    serve(
        cfg["socket_path"],
        cfg["auth_policies"],
        cfg.get("escalation_policies", ""),
        cfg.get("entities", []),
        ready_fd=cfg.get("ready_fd"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
