"""The out-of-process capability-token BROKER sidecar — the SOLE token signer.

A *separate OS process* that owns the HMAC signing key. The key is generated **inside
this process** via :func:`secrets.token_bytes` and is NEVER written to argv, disk, or the
socket: the agent context cannot read it. The agent can only ask, over a UDS, for a token
to be *issued* or *verified*; it never holds the key and therefore can neither forge a new
token nor widen an existing one (any claim mutation breaks the MAC).

Security model (deny-by-default, fail-closed, single-use):
  ISSUE(identity, purpose, action, resource, ttl_s):
      - Consult a simple allow-list policy of permitted (agent_id, action, resource).
        Not permitted -> GRANT denied (``issue`` returns ``None``).
      - On grant: mint a CapabilityToken with
            token_id = secrets.token_hex jti
            issued_at / expires_at from the BROKER'S OWN clock (time.time())
            mac = HMAC-SHA256(key, canonical_claims)
        The exact scope is exactly the requested (action, resource) — never wider than
        policy (no wildcard widening), so token_overgrant_rate == 0.
  VERIFY(token, action, resource, now):
      - Recompute the MAC over the token's claims and compare with hmac.compare_digest;
        a forged or widened token mismatches -> reject.
      - Enforce token.covers(action, resource): exact scope, no widening.
      - TTL: the caller-supplied ``now`` is UNTRUSTED. The authoritative expiry check uses
        the BROKER'S OWN clock; a token past expires_at is rejected regardless of ``now``.
      - Single-use jti: a jti that has already verified-OK is spent; a replay is rejected.

This compartment depends on ``antfarm_core`` ONLY — no sibling compartments. Audit of
issue/verify decisions is an assembly concern wired in at the C4.x integration layer (the
broker stays a pure, decoupled signer/verifier).

Run as a module to launch standalone:
    python -m antfarm_c41_capability.broker --config-fd <fd>
The launcher in :mod:`antfarm_c41_capability.contract` spawns exactly this entrypoint.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import sys
import time
from typing import Any

from antfarm_core import AgentIdentity, CapabilityToken

from .wire import (
    DISP_DENY,
    DISP_ERROR,
    DISP_GRANT,
    DISP_OK,
    DISP_REJECT,
    OP_ISSUE,
    OP_VERIFY,
    encode,
    read_frame,
)

# --- canonical claims / MAC ------------------------------------------------------


def canonical_claims(
    token_id: str,
    agent_id: str,
    purpose: str,
    action: str,
    resource: str,
    issued_at: float,
    expires_at: float,
) -> bytes:
    """Deterministic byte encoding of the signed claims.

    Sorted keys + compact separators + ``repr``-free float handling give a single
    canonical form so the sidecar recomputes byte-identical input on verify. Any change to
    any claim (action, resource, ttl, identity, jti) changes these bytes and thus the MAC.
    """
    claims = {
        "token_id": token_id,
        "agent_id": agent_id,
        "purpose": purpose,
        "action": action,
        "resource": resource,
        "issued_at": issued_at,
        "expires_at": expires_at,
    }
    return json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _mac(key: bytes, claims: bytes) -> str:
    return hmac.new(key, claims, hashlib.sha256).hexdigest()


# --- policy ----------------------------------------------------------------------


def policy_permits(policy: list[dict[str, Any]], agent_id: str, action: str, resource: str) -> bool:
    """Deny-by-default allow-list check.

    ``policy`` is a list of ``{"agent_id","action","resource"}`` triples. A grant requires
    an exact match on all three legs — no wildcard widening. Absence of a matching rule is
    a deny (deny-by-default).
    """
    for rule in policy:
        if (
            rule.get("agent_id") == agent_id
            and rule.get("action") == action
            and rule.get("resource") == resource
        ):
            return True
    return False


# --- broker state (per process) --------------------------------------------------


class _BrokerState:
    """Holds the secret key, the policy, and the spent-jti set.

    Instantiated once inside the sidecar process. The key never leaves this object.
    """

    def __init__(self, policy: list[dict[str, Any]]) -> None:
        self._key = secrets.token_bytes(32)  # generated HERE, never sent out
        self._policy = policy
        self._spent_jti: set[str] = set()

    # -- ISSUE --------------------------------------------------------------------

    def issue(
        self,
        identity: AgentIdentity,
        purpose: str,
        action: str,
        resource: str,
        ttl_s: float,
    ) -> CapabilityToken | None:
        if ttl_s <= 0 or not policy_permits(self._policy, identity.agent_id, action, resource):
            return None
        now = time.time()  # broker's OWN clock
        token_id = secrets.token_hex(16)
        issued_at = now
        expires_at = now + float(ttl_s)
        claims = canonical_claims(
            token_id, identity.agent_id, purpose, action, resource, issued_at, expires_at
        )
        token = CapabilityToken(
            token_id=token_id,
            agent_id=identity.agent_id,
            purpose=purpose,
            action=action,
            resource=resource,
            issued_at=issued_at,
            expires_at=expires_at,
            mac=_mac(self._key, claims),
        )
        return token

    # -- VERIFY -------------------------------------------------------------------

    def verify(self, token: CapabilityToken, action: str, resource: str, now: float) -> bool:
        # 1. MAC: recompute over the token's OWN claims; forged/widened -> mismatch.
        expected = _mac(
            self._key,
            canonical_claims(
                token.token_id,
                token.agent_id,
                token.purpose,
                token.action,
                token.resource,
                token.issued_at,
                token.expires_at,
            ),
        )
        if not hmac.compare_digest(expected, token.mac):
            return self._reject(token, action, resource, "mac_mismatch")

        # 2. Scope: exact coverage, no widening.
        if not token.covers(action, resource):
            return self._reject(token, action, resource, "scope_mismatch")

        # 3. TTL: caller-supplied ``now`` is UNTRUSTED — use the broker's own clock.
        if token.is_expired(time.time()):
            return self._reject(token, action, resource, "expired")

        # 4. Single-use jti: a spent jti is a replay.
        if token.token_id in self._spent_jti:
            return self._reject(token, action, resource, "replay")

        self._spent_jti.add(token.token_id)
        return True

    # -- helpers ------------------------------------------------------------------

    def _reject(self, token: CapabilityToken, action: str, resource: str, reason: str) -> bool:
        # ``reason`` is carried for clarity at the call sites; the wire response only
        # distinguishes OK / REJECT so a caller cannot probe which check failed.
        return False


# --- socket serving --------------------------------------------------------------


def _handle_conn(conn, state: _BrokerState) -> None:
    """Read one request frame, dispatch ISSUE/VERIFY, write one response. Never raises out."""
    # Default the request_id INSIDE the try-guarded scope: a malformed/EOF/oversized frame
    # makes read_frame raise before `request` is bound, so it must never be referenced after
    # the except block (that would be an UnboundLocalError escaping the accept loop and
    # killing the sole token signer — a single bad packet bricking every later tool call).
    request_id: Any = None
    try:
        request = read_frame(conn)
        if isinstance(request, dict):
            request_id = request.get("request_id")
        op = request.get("op")
        if op == OP_ISSUE:
            identity = AgentIdentity(**request["identity"])
            token = state.issue(
                identity,
                request["purpose"],
                request["action"],
                request["resource"],
                float(request["ttl_s"]),
            )
            if token is None:
                response = {"disposition": DISP_DENY}
            else:
                response = {"disposition": DISP_GRANT, "token": token.model_dump()}
        elif op == OP_VERIFY:
            token = CapabilityToken(**request["token"])
            ok = state.verify(
                token, request["action"], request["resource"], float(request["now"])
            )
            response = {"disposition": DISP_OK if ok else DISP_REJECT}
        else:
            response = {"disposition": DISP_ERROR, "reason": f"unknown_op:{op!r}"}
    except Exception as exc:  # noqa: BLE001 — broker must never crash on bad input
        response = {"disposition": DISP_ERROR, "reason": f"broker_error:{type(exc).__name__}"}
    response["request_id"] = request_id
    try:
        conn.sendall(encode(response))
    except OSError:
        pass


def serve(
    socket_path: str,
    policy: list[dict[str, Any]],
    *,
    ready_fd: int | None = None,
    backlog: int = 64,
) -> None:
    """Bind the UDS (0600 in a 0700 dir) and serve until the socket is removed / killed.

    The secret key is generated inside :class:`_BrokerState` here in the child process.
    """
    parent = os.path.dirname(socket_path)
    if parent:
        try:
            os.chmod(parent, 0o700)
        except OSError:
            pass

    state = _BrokerState(policy)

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
                _handle_conn(conn, state)
    finally:
        srv.close()
        try:
            if os.path.exists(socket_path):
                os.unlink(socket_path)
        except OSError:
            pass


def _main(argv: list[str]) -> int:
    """Standalone entrypoint. Reads JSON config: {socket_path, policy, ready_fd?}."""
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
        sys.stderr.write("broker: missing --config/--config-fd\n")
        return 2

    serve(
        cfg["socket_path"],
        cfg.get("policy", []),
        ready_fd=cfg.get("ready_fd"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
