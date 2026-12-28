import base64
import hashlib
from datetime import UTC, datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

VERSION = "PITAIYA-SIG-V1"
PROVIDER_AUDIENCE = "ms-provider"

HEADER_TIMESTAMP = "Pitaiya-Timestamp"
HEADER_CERTIFICATE = "Pitaiya-Certificate"
HEADER_SIGNATURE = "Pitaiya-Signature"
HEADER_API_KEY = "Pitaiya-Api-Key"


def canonical_message(
    audience: str, method: str, target: str, body: bytes, timestamp: str
) -> bytes:
    body_digest = hashlib.sha256(body).hexdigest()
    lines = [VERSION, audience, method.upper(), target, timestamp, body_digest]
    return "\n".join(lines).encode("utf-8")


def format_timestamp(timestamp: datetime) -> str:
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def certificate_der(certificate_pem: str) -> bytes:
    cert = x509.load_pem_x509_certificate(certificate_pem.encode("ascii"))
    return cert.public_bytes(serialization.Encoding.DER)


class PitaiyaSigV1Signer:
    def sign(
        self,
        private_key_pem: str,
        certificate_pem: str,
        api_key: str,
        *,
        audience: str,
        method: str,
        target: str,
        body: bytes,
        timestamp: datetime,
    ) -> dict[str, str]:
        loaded = serialization.load_pem_private_key(private_key_pem.encode("ascii"), password=None)
        if not isinstance(loaded, ec.EllipticCurvePrivateKey) or not isinstance(
            loaded.curve, ec.SECP256R1
        ):
            raise ValueError("PITAIYA-SIG-V1 requires an ECDSA P-256 private key")

        stamp = format_timestamp(timestamp)
        canonical = canonical_message(audience, method, target, body, stamp)
        signature = loaded.sign(canonical, ec.ECDSA(hashes.SHA256()))
        cert_b64 = base64.b64encode(certificate_der(certificate_pem)).decode("ascii")

        return {
            HEADER_TIMESTAMP: stamp,
            HEADER_CERTIFICATE: cert_b64,
            HEADER_SIGNATURE: base64.b64encode(signature).decode("ascii"),
            HEADER_API_KEY: api_key,
        }
