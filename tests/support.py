import base64
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from src.core.security.signing import (
    HEADER_CERTIFICATE,
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    canonical_message,
)

MockReply = tuple[int, Any]
RequestHandlerFn = Callable[[str, str, dict[str, str], bytes], MockReply]


@dataclass
class RecordedRequest:
    method: str
    target: str
    headers: dict[str, str]
    body: bytes


class MockServer:
    def __init__(self, handler: RequestHandlerFn) -> None:
        self.requests: list[RecordedRequest] = []
        self.errors: list[Exception] = []
        self._handler = handler
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self._dispatch()

            def do_POST(self) -> None:
                self._dispatch()

            def log_message(self, format: str, *args: object) -> None:
                pass

            def _dispatch(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length else b""
                headers = {k: v for k, v in self.headers.items()}
                outer.requests.append(RecordedRequest(self.command, self.path, headers, body))
                try:
                    status, payload = outer._handler(self.command, self.path, headers, body)
                except Exception as exc:
                    outer.errors.append(exc)
                    status, payload = 500, {"error": str(exc)}

                self.send_response(status)
                if payload is None or status == 204:
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        port = self._server.server_address[1]
        return f"http://127.0.0.1:{port}"

    def __enter__(self) -> "MockServer":
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


class CertificateAuthority:
    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Pitaiya Test Root")])
        now = datetime.now(UTC)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(self.key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=10))
            .not_valid_after(now + timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(self.key, hashes.SHA256())
        )
        self.certificate = cert
        self.pem = cert.public_bytes(serialization.Encoding.PEM).decode("ascii")

    def issue(self, public_key: ec.EllipticCurvePublicKey, common_name: str = "install-1") -> str:
        now = datetime.now(UTC)
        cert = (
            x509.CertificateBuilder()
            .subject_name(
                x509.Name(
                    [
                        x509.NameAttribute(NameOID.COMMON_NAME, common_name),
                        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "acme"),
                    ]
                )
            )
            .issuer_name(self.certificate.subject)
            .public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=7))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(self.key, hashes.SHA256())
        )
        return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def cert_der_from_b64(value: str) -> bytes:
    return base64.b64decode(value, validate=True)


def public_key_from_der(der: bytes) -> ec.EllipticCurvePublicKey:
    key = x509.load_der_x509_certificate(der).public_key()
    assert isinstance(key, ec.EllipticCurvePublicKey)
    return key


def public_key_from_pem(pem: str) -> ec.EllipticCurvePublicKey:
    key = x509.load_pem_x509_certificate(pem.encode("ascii")).public_key()
    assert isinstance(key, ec.EllipticCurvePublicKey)
    return key


def assert_valid_pitaiya_signature(
    headers: dict[str, str],
    *,
    audience: str,
    method: str,
    target: str,
    body: bytes,
) -> None:
    stamp = headers[HEADER_TIMESTAMP]
    parsed = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    assert parsed.tzinfo is None

    canonical = canonical_message(audience, method, target, body, stamp)
    signature = base64.b64decode(headers[HEADER_SIGNATURE], validate=True)
    public_key = public_key_from_der(cert_der_from_b64(headers[HEADER_CERTIFICATE]))
    public_key.verify(signature, canonical, ec.ECDSA(hashes.SHA256()))


def parse_csr(csr_pem: str) -> x509.CertificateSigningRequest:
    return x509.load_pem_x509_csr(csr_pem.encode("ascii"))
