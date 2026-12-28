"""Local ECDSA P-256 private key and PKCS#10 CSR generation."""

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


class ECDSAKeyGenerator:
    def generate(self) -> tuple[str, str]:
        """Generate a fresh ECDSA P-256 key pair and a PEM PKCS#10 CSR with CN=ai-hub.

        Returns unencrypted PKCS#8 private key PEM for local storage; private keys are
        generated locally so enrollment never transmits them.
        """
        key = ec.generate_private_key(ec.SECP256R1())
        private_pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")
        csr = (
            x509.CertificateSigningRequestBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ai-hub")]))
            .sign(key, hashes.SHA256())
        )
        csr_pem = csr.public_bytes(serialization.Encoding.PEM).decode("ascii")
        return private_pem, csr_pem
