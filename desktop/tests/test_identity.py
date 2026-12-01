from pathlib import Path

from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

from phonelink.security.identity import (
    DeviceIdentity,
    TrustStore,
    cert_pem_to_sha256_hex,
    load_or_create_identity,
)


def test_load_or_create_identity_persists_ecdsa_cert_with_0600_key(tmp_path: Path):
    id1 = load_or_create_identity(tmp_path)
    id2 = load_or_create_identity(tmp_path)
    assert isinstance(id1, DeviceIdentity)
    assert id1.sha256_hex == id2.sha256_hex
    assert len(id1.sha256_hex) == 64
    assert id1.sha256_hex == id1.sha256_hex.lower()
    assert cert_pem_to_sha256_hex(id1.cert_pem) == id1.sha256_hex
    assert (tmp_path / "key.pem").stat().st_mode & 0o777 == 0o600

    cert = x509.load_pem_x509_certificate(id1.cert_pem)
    bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert bc.ca is False
    eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert ExtendedKeyUsageOID.CLIENT_AUTH in eku
    assert ExtendedKeyUsageOID.SERVER_AUTH in eku
    assert (cert.not_valid_after_utc - cert.not_valid_before_utc).days >= 3650


def test_trust_store_pins_pem_and_rejects_unknown(tmp_path: Path):
    client = load_or_create_identity(tmp_path / "client")
    store = TrustStore(tmp_path / "trusted_devices.json")
    assert not store.is_trusted(client.sha256_hex)
    assert store.list_devices() == []
    assert store.all_pinned_pems() == ""

    fp = store.pin(client.sha256_hex, "Xiaomi 12", client.cert_pem)
    assert fp == client.sha256_hex
    assert store.is_trusted(client.sha256_hex)
    assert store.is_trusted(client.sha256_hex.upper())
    assert "BEGIN CERTIFICATE" in store.all_pinned_pems()

    devices = store.list_devices()
    assert len(devices) == 1
    assert set(devices[0].keys()) == {"device_id", "name", "sha256_hex", "cert_pem", "paired_at"}
    assert devices[0]["device_id"] == client.sha256_hex
    assert devices[0]["name"] == "Xiaomi 12"

    # Reload from disk in a fresh instance
    reloaded = TrustStore(tmp_path / "trusted_devices.json")
    assert reloaded.is_trusted(client.sha256_hex)

    reloaded.unpin(client.sha256_hex)
    assert not reloaded.is_trusted(client.sha256_hex)
    assert reloaded.list_devices() == []
    assert reloaded.all_pinned_pems() == ""
