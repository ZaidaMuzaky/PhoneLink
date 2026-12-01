"""TLS identity management and pinned certificate trust store."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CERT_FILENAME = "cert.pem"
KEY_FILENAME = "key.pem"
CERT_VALIDITY_DAYS = 3650


@dataclass(frozen=True)
class DeviceIdentity:
    """Self-signed ECDSA P-256 device certificate and private key."""

    cert_pem: bytes
    key_pem: bytes
    sha256_hex: str


def cert_pem_to_sha256_hex(cert_pem: bytes) -> str:
    """Return lowercase 64-char SHA-256 hex digest of a PEM-encoded X.509 certificate's DER bytes."""
    cert = x509.load_pem_x509_certificate(cert_pem)
    return cert.fingerprint(hashes.SHA256()).hex().lower()


def _write_atomic(path: Path, data: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def load_or_create_identity(config_dir: Path) -> DeviceIdentity:
    """Load existing ECDSA P-256 identity from `config_dir` or generate and persist a new one."""
    config_dir.mkdir(parents=True, exist_ok=True)
    cert_path = config_dir / CERT_FILENAME
    key_path = config_dir / KEY_FILENAME

    if cert_path.is_file() and key_path.is_file():
        cert_pem = cert_path.read_bytes()
        key_pem = key_path.read_bytes()
        serialization.load_pem_private_key(key_pem, password=None)
        sha256_hex = cert_pem_to_sha256_hex(cert_pem)
        if (key_path.stat().st_mode & 0o777) != 0o600:
            os.chmod(key_path, 0o600)
        return DeviceIdentity(cert_pem=cert_pem, key_pem=key_pem, sha256_hex=sha256_hex)

    private_key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "PhoneLink")])

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=CERT_VALIDITY_DAYS))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH, ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(private_key.public_key()),
            critical=False,
        )
        .sign(private_key, hashes.SHA256())
    )

    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )

    _write_atomic(key_path, key_pem, 0o600)
    _write_atomic(cert_path, cert_pem, 0o644)

    return DeviceIdentity(
        cert_pem=cert_pem,
        key_pem=key_pem,
        sha256_hex=cert_pem_to_sha256_hex(cert_pem),
    )


class TrustStore:
    """JSON-backed pinned client certificate store."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _read_entries(self) -> list[dict]:
        if not self.path.is_file():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        devices = data.get("devices", []) if isinstance(data, dict) else data
        return [dict(entry) for entry in devices]

    def _write_entries(self, entries: list[dict]) -> None:
        payload = json.dumps({"devices": entries}, indent=2, ensure_ascii=False).encode("utf-8")
        _write_atomic(self.path, payload, 0o600)

    def is_trusted(self, sha256_hex: str) -> bool:
        """Return True if a pinned certificate matches `sha256_hex` (case-insensitive)."""
        target = sha256_hex.lower()
        return any(entry["sha256_hex"].lower() == target for entry in self._read_entries())

    def pin(self, device_id: str, name: str, cert_pem: bytes) -> str:
        """Pin a client certificate for `device_id` and return its lowercase SHA-256 hex."""
        sha256_hex = cert_pem_to_sha256_hex(cert_pem)
        cert_str = cert_pem.decode("utf-8").strip() + "\n"
        entries = [
            entry
            for entry in self._read_entries()
            if entry["device_id"] != device_id and entry["sha256_hex"].lower() != sha256_hex
        ]
        entries.append(
            {
                "device_id": device_id,
                "name": name,
                "sha256_hex": sha256_hex,
                "cert_pem": cert_str,
                "paired_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self._write_entries(entries)
        return sha256_hex

    def unpin(self, device_id: str) -> None:
        """Remove `device_id` from the trust store if present."""
        entries = self._read_entries()
        filtered = [entry for entry in entries if entry["device_id"] != device_id]
        if len(filtered) != len(entries):
            self._write_entries(filtered)

    def list_devices(self) -> list[dict]:
        """Return metadata dictionaries for all pinned devices."""
        return self._read_entries()

    def all_pinned_pems(self) -> str:
        """Return concatenated PEM certificates for all pinned devices."""
        pems = [entry["cert_pem"].strip() for entry in self._read_entries() if entry.get("cert_pem")]
        return "\n".join(pems) + ("\n" if pems else "")
