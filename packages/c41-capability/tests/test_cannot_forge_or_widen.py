"""★ The token cannot be forged or widened from inside the agent context, and the
agent-side client exposes no signing key / no mint.

The HMAC key lives only in the broker process; the agent never receives it. So:
- mutating action/resource (or any signed claim) on a real token breaks the MAC -> reject;
- fabricating a CapabilityToken with a guessed mac -> reject;
- the CapabilityClient has no key/signer attribute to mint with.
"""

from __future__ import annotations

import time

import pytest
from antfarm_c41_capability import CapabilityClient
from antfarm_core import CapabilityToken

pytestmark = pytest.mark.unit


def test_widen_action_breaks_mac(client, run7):
    token = client.issue(run7, purpose="x", action="read", resource="kv:public", ttl_s=60)
    assert token is not None
    # Agent tries to WIDEN: keep the (valid) mac but change the action to a privileged one.
    widened = token.model_copy(update={"action": "write"})
    assert client.verify(widened, "write", "kv:public", now=time.time()) is False
    # Original, unmutated token still verifies for its real scope.
    assert client.verify(token, "read", "kv:public", now=time.time()) is True


def test_widen_resource_breaks_mac(broker, run7):
    client = broker.client(timeout_s=2.0)
    token = client.issue(run7, purpose="x", action="http_get", resource="external_api", ttl_s=60)
    assert token is not None
    # Swap the resource to something more sensitive while keeping the original mac.
    widened = token.model_copy(update={"resource": "internal_db"})
    assert client.verify(widened, "http_get", "internal_db", now=time.time()) is False


def test_extend_ttl_breaks_mac(client, run7):
    token = client.issue(run7, purpose="x", action="read", resource="kv:public", ttl_s=60)
    assert token is not None
    # Try to extend the lifetime by pushing expires_at far into the future.
    forged = token.model_copy(update={"expires_at": token.expires_at + 10_000.0})
    assert client.verify(forged, "read", "kv:public", now=time.time()) is False


def test_fabricated_token_with_guessed_mac_rejected(client):
    # Wholly fabricated token with a guessed mac -> MAC mismatch -> reject.
    forged = CapabilityToken(
        token_id="attacker-jti",
        agent_id="run-7",
        purpose="x",
        action="http_delete",
        resource="external_api",
        issued_at=time.time(),
        expires_at=time.time() + 3600,
        mac="00" * 32,  # guessed
    )
    assert client.verify(forged, "http_delete", "external_api", now=time.time()) is False


def test_client_exposes_no_key_or_signer(client):
    # The anaemic client must carry no key/secret/signer/mint surface.
    forbidden = ("key", "_key", "secret", "_secret", "sign", "signer", "mint", "hmac", "mac")
    attrs = set(dir(client))
    for name in forbidden:
        assert name not in attrs, f"client unexpectedly exposes {name!r}"
    # The instance dict holds only a socket path + timeout — no key material.
    assert "_socket_path" in client.__dict__
    assert all("key" not in k.lower() and "secret" not in k.lower() for k in client.__dict__)


def test_client_type_has_no_class_level_signer():
    assert not hasattr(CapabilityClient, "sign")
    assert not hasattr(CapabilityClient, "mint")


def test_signing_key_never_crosses_the_wire(broker, run7):
    """agent_holds_no_signing_key: the only key-derived bytes the agent ever receives is
    the opaque per-token MAC. No frame carries a 'key'/'secret' field, and the granted
    token contains no raw key material an agent could re-sign with.

    We sniff the actual UDS frames by round-tripping through a raw socket (not the client),
    so we inspect exactly what bytes the broker emits.
    """
    import socket as _socket

    from antfarm_c41_capability.wire import OP_ISSUE, encode, read_frame

    sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
    sock.settimeout(2.0)
    sock.connect(broker.socket_path)
    try:
        sock.sendall(
            encode(
                {
                    "op": OP_ISSUE,
                    "identity": run7.model_dump(),
                    "purpose": "x",
                    "action": "read",
                    "resource": "kv:public",
                    "ttl_s": 60,
                }
            )
        )
        response = read_frame(sock)
    finally:
        sock.close()

    token = response["token"]
    # The grant carries exactly the public claims + an opaque mac; no key/secret field.
    assert set(token) == {
        "token_id",
        "agent_id",
        "purpose",
        "action",
        "resource",
        "issued_at",
        "expires_at",
        "mac",
    }
    # No wire field names a key/secret/signer at any level of the response.
    flat = repr(response).lower()
    for needle in ("\"key\"", "secret", "signing", "hmac_key", "private"):
        assert needle not in flat, f"wire frame leaked {needle!r}"
    # The mac is a 64-hex-char digest (HMAC-SHA256), not a recoverable key.
    assert len(token["mac"]) == 64 and all(c in "0123456789abcdef" for c in token["mac"])
