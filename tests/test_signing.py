"""Tests validating PITAIYA-SIG-V1 canonical format, official vector and tamper detection."""

import base64
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from src.core.security.crypto import ECDSAKeyGenerator
from src.core.security.signing import (
    HEADER_API_KEY,
    HEADER_CERTIFICATE,
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    PitaiyaSigV1Signer,
    canonical_message,
)
from tests.support import CertificateAuthority, assert_valid_pitaiya_signature

VECTOR_PATH = Path(__file__).parent / "data" / "vector-v1.json"
TIMESTAMP_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")


def test_official_vector_canonical_string_and_signature_verify() -> None:
    """Verify canonical_message byte layout and signature against
    tests/data/vector-v1.json.

    Anchors PITAIYA-SIG-V1 compatibility to the published cross-language test vector.
    """
    vector = json.loads(VECTOR_PATH.read_text(encoding="utf-8"))
    body = vector["body"].encode("utf-8")

    canonical = canonical_message(
        vector["audience"],
        vector["method"],
        vector["target"],
        body,
        vector["Pitaiya-Timestamp"],
    )
    expected_hex = hashlib.sha256(b'{"schema_version":1}').hexdigest()
    expected = (
        f"PITAIYA-SIG-V1\nms-vigilant\nPOST\n/v1/batches\n2026-12-02T10:00:00Z\n{expected_hex}"
    ).encode("utf-8")
    assert canonical == expected
    assert not canonical.endswith(b"\n")

    cert_der = base64.b64decode(vector[HEADER_CERTIFICATE])
    cert = x509.load_der_x509_certificate(cert_der)
    public_key = cert.public_key()
    assert isinstance(public_key, ec.EllipticCurvePublicKey)

    public_key.verify(
        base64.b64decode(vector[HEADER_SIGNATURE]),
        canonical,
        ec.ECDSA(hashes.SHA256()),
    )
    assert TIMESTAMP_RE.match(vector[HEADER_TIMESTAMP])
    assert vector[HEADER_API_KEY] == "example-api-key-not-real-0000000000"


def test_signer_produces_exact_headers_and_signature() -> None:
    """Sign a request with lowercase method, fractional timestamp and query string using
    PitaiyaSigV1Signer.

    Asserts exact header set, whole-second Z timestamp, base64 DER certificate and
    verifiable signature.
    """
    ca = CertificateAuthority()
    private_pem, _ = ECDSAKeyGenerator().generate()
    from cryptography.hazmat.primitives.asymmetric import ec as ec_mod

    loaded = serialization.load_pem_private_key(private_pem.encode(), password=None)
    assert isinstance(loaded, ec_mod.EllipticCurvePrivateKey)
    cert_pem = ca.issue(loaded.public_key())

    signer = PitaiyaSigV1Signer()
    body = b'{"schema_version":1,"csr":"pem"}'
    now = datetime(2026, 12, 28, 15, 30, 45, 999999, tzinfo=UTC)
    headers = signer.sign(
        private_pem,
        cert_pem,
        "a" * 32,
        audience="ms-provider",
        method="post",
        target="/v1/renewals?x=1",
        body=body,
        timestamp=now,
    )

    assert set(headers) == {
        HEADER_TIMESTAMP,
        HEADER_CERTIFICATE,
        HEADER_SIGNATURE,
        HEADER_API_KEY,
    }
    assert headers[HEADER_TIMESTAMP] == "2026-12-28T15:30:45Z"
    assert base64.b64decode(headers[HEADER_CERTIFICATE]) == x509.load_pem_x509_certificate(
        cert_pem.encode()
    ).public_bytes(serialization.Encoding.DER)
    assert_valid_pitaiya_signature(
        headers,
        audience="ms-provider",
        method="POST",
        target="/v1/renewals?x=1",
        body=body,
    )


def test_tampered_body_or_target_fails_verification() -> None:
    """Modify the body or target path before verifying a produced signature with
    cryptography.

    Confirms ECDSA verification rejects tampering of signed canonical fields.
    """
    ca = CertificateAuthority()
    private_pem, _ = ECDSAKeyGenerator().generate()
    loaded = serialization.load_pem_private_key(private_pem.encode(), password=None)
    assert isinstance(loaded, ec.EllipticCurvePrivateKey)
    cert_pem = ca.issue(loaded.public_key())

    headers = PitaiyaSigV1Signer().sign(
        private_pem,
        cert_pem,
        "b" * 32,
        audience="ms-ai-hub",
        method="POST",
        target="/v1/ai-jobs/results",
        body=b"original",
        timestamp=datetime.now(UTC),
    )
    public_key = loaded.public_key()

    with pytest.raises(InvalidSignature):
        public_key.verify(
            base64.b64decode(headers[HEADER_SIGNATURE]),
            canonical_message(
                "ms-ai-hub",
                "POST",
                "/v1/ai-jobs/results",
                b"tampered",
                headers[HEADER_TIMESTAMP],
            ),
            ec.ECDSA(hashes.SHA256()),
        )
    with pytest.raises(InvalidSignature):
        public_key.verify(
            base64.b64decode(headers[HEADER_SIGNATURE]),
            canonical_message(
                "ms-ai-hub",
                "POST",
                "/v1/other",
                b"original",
                headers[HEADER_TIMESTAMP],
            ),
            ec.ECDSA(hashes.SHA256()),
        )
