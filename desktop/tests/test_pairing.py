import json
from pathlib import Path

from phonelink.security.identity import TrustStore, load_or_create_identity
from phonelink.security.pairing import (
    PairingBundle,
    PairingSession,
    PairingState,
    derive_verification_code,
    list_candidate_lan_ips,
)

ROOT = Path(__file__).resolve().parents[2]


def test_sas_matches_shared_test_vectors():
    vectors = json.loads((ROOT / "shared/test-vectors/pairing_payload.json").read_text())["sas_vectors"]
    for v in vectors:
        assert derive_verification_code(v["desktop_fp"], v["client_fp"]) == v["expected_code"]


def test_candidate_lan_ips_filters_virtual_and_link_local():
    ifaces = {
        "lo": ["127.0.0.1"],
        "virbr0": ["192.168.122.1"],
        "docker0": ["172.17.0.1"],
        "podman0": ["10.88.0.1"],
        "br-abcd1234": ["172.18.0.1"],
        "veth1234": ["10.0.5.1"],
        "wlp2s0": ["169.254.1.2", "192.168.1.42"],
    }
    assert list_candidate_lan_ips(ifaces) == ["192.168.1.42"]


def test_pairing_locks_after_5_failures_and_expires_after_180s(tmp_path: Path):
    desktop = load_or_create_identity(tmp_path / "d")
    client = load_or_create_identity(tmp_path / "c")
    session = PairingSession()
    assert session.state == PairingState.IDLE

    bundle = session.start(desktop, 54870, "fedora", ["192.168.1.42"], ttl_seconds=180, max_attempts=5, now=1000.0)
    assert isinstance(bundle, PairingBundle)
    assert session.state == PairingState.ACTIVE
    assert bundle.expires_at == 1180.0
    assert len(bundle.manual_code) == 6
    assert bundle.manual_code.isdigit()

    qr_data = json.loads(bundle.qr_json)
    assert list(qr_data.keys()) == ["v", "ips", "port", "token", "cert_sha256", "host"]
    assert qr_data["v"] == 1
    assert qr_data["ips"] == ["192.168.1.42"]
    assert qr_data["port"] == 54870
    assert len(qr_data["token"]) == 32
    assert qr_data["cert_sha256"] == desktop.sha256_hex
    assert qr_data["host"] == "fedora"

    for i in range(5):
        ok, sas = session.begin_manual_pairing(f"c{i}", "000000", client.cert_pem, now=1010.0 + i)
        assert not ok and sas is None
    assert session.state == PairingState.LOCKED

    ok, _ = session.begin_manual_pairing("c6", bundle.manual_code, client.cert_pem, now=1020.0)
    assert not ok

    # Fresh session expires after 180s
    session2 = PairingSession()
    bundle2 = session2.start(desktop, 54870, "fedora", ["192.168.1.42"], ttl_seconds=180, max_attempts=5, now=2000.0)
    ok_exp, _ = session2.begin_manual_pairing("c1", bundle2.manual_code, client.cert_pem, now=2180.0)
    assert not ok_exp
    assert session2.state == PairingState.EXPIRED


def test_manual_pairing_binds_connection_blocks_concurrent_and_is_single_use(tmp_path: Path):
    desktop = load_or_create_identity(tmp_path / "d")
    c1 = load_or_create_identity(tmp_path / "c1")
    c2 = load_or_create_identity(tmp_path / "c2")
    store = TrustStore(tmp_path / "trusted.json")
    session = PairingSession()
    bundle = session.start(desktop, 54870, "fedora", ["192.168.1.42"], now=1000.0)
    assert not session.complete_pairing(store, "conn1", c1.sha256_hex, "Xiaomi 12", desktop_confirmed=True, now=1005.0)

    ok, sas = session.begin_manual_pairing("conn1", bundle.manual_code, c1.cert_pem, now=1006.0)
    assert ok and sas == derive_verification_code(desktop.sha256_hex, c1.sha256_hex)
    assert session.state == PairingState.PENDING_CONFIRM

    ok2, _ = session.begin_manual_pairing("conn2", bundle.manual_code, c2.cert_pem, now=1007.0)
    assert not ok2
    assert not session.complete_pairing(store, "conn2", c2.sha256_hex, "Other", desktop_confirmed=True, now=1007.5)

    assert not session.complete_pairing(store, "conn1", c1.sha256_hex, "Xiaomi 12", desktop_confirmed=False, now=1008.0)
    assert session.complete_pairing(store, "conn1", c1.sha256_hex, "Xiaomi 12", desktop_confirmed=True, now=1009.0)
    assert session.state == PairingState.COMPLETED
    assert store.is_trusted(c1.sha256_hex)
    assert not session.complete_pairing(store, "conn1", c1.sha256_hex, "Xiaomi 12", desktop_confirmed=True, now=1010.0)


def test_qr_pairing_auto_confirms_and_is_single_use(tmp_path: Path):
    desktop = load_or_create_identity(tmp_path / "d")
    c1 = load_or_create_identity(tmp_path / "c1")
    c2 = load_or_create_identity(tmp_path / "c2")
    store = TrustStore(tmp_path / "trusted.json")
    session = PairingSession()
    bundle = session.start(desktop, 54870, "fedora", ["192.168.1.42"], now=1000.0)
    token = json.loads(bundle.qr_json)["token"]

    bad_ok, reason = session.begin_qr_pairing("conn0", "0" * 32, c1.cert_pem, now=1001.0)
    assert not bad_ok
    assert reason

    ok, reason = session.begin_qr_pairing("conn1", token, c1.cert_pem, now=1002.0)
    assert ok
    assert reason == "ok"

    # Concurrent QR attempt blocked
    ok2, _ = session.begin_qr_pairing("conn2", token, c2.cert_pem, now=1003.0)
    assert not ok2

    # Auto-confirms even when desktop_confirmed=False
    assert session.complete_pairing(store, "conn1", c1.sha256_hex, "Xiaomi 12", desktop_confirmed=False, now=1004.0)
    assert session.state == PairingState.COMPLETED
    assert store.is_trusted(c1.sha256_hex)
    assert not session.complete_pairing(store, "conn1", c1.sha256_hex, "Xiaomi 12", desktop_confirmed=True, now=1005.0)


def test_list_candidate_lan_ips_parses_ip_j_addr(monkeypatch):
    sample = [
        {"ifname": "lo", "addr_info": [{"family": "inet", "local": "127.0.0.1"}]},
        {"ifname": "virbr0", "addr_info": [{"family": "inet", "local": "192.168.122.1"}]},
        {
            "ifname": "wlp2s0",
            "addr_info": [
                {"family": "inet6", "local": "fe80::1"},
                {"family": "inet", "local": "169.254.10.20"},
                {"family": "inet", "local": "192.168.1.42"},
                {"family": "inet", "local": "192.168.1.42"},
            ],
        },
    ]

    class FakeProc:
        stdout = json.dumps(sample)

    monkeypatch.setattr("phonelink.security.pairing.subprocess.run", lambda *a, **kw: FakeProc())
    assert list_candidate_lan_ips() == ["192.168.1.42"]


def test_pending_confirm_expires_before_complete(tmp_path: Path):
    desktop = load_or_create_identity(tmp_path / "d")
    client = load_or_create_identity(tmp_path / "c")
    store = TrustStore(tmp_path / "trusted.json")
    session = PairingSession()
    bundle = session.start(desktop, 54870, "fedora", ["192.168.1.42"], ttl_seconds=180, now=1000.0)
    ok, _ = session.begin_manual_pairing("conn1", bundle.manual_code, client.cert_pem, now=1100.0)
    assert ok
    assert not session.complete_pairing(store, "conn1", client.sha256_hex, "Xiaomi 12", desktop_confirmed=True, now=1180.0)
    assert session.state == PairingState.EXPIRED
    assert not store.is_trusted(client.sha256_hex)


def test_non_ascii_credential_returns_false_and_increments_attempts(tmp_path: Path):
    desktop = load_or_create_identity(tmp_path / "d")
    client = load_or_create_identity(tmp_path / "c")
    session = PairingSession()
    session.start(desktop, 54870, "fedora", ["192.168.1.42"], max_attempts=5, now=1000.0)

    ok_qr, reason_qr = session.begin_qr_pairing("conn1", "tökén-🔥", client.cert_pem, now=1001.0)
    assert not ok_qr
    assert reason_qr == "invalid_token"
    assert session.attempts == 1

    ok_manual, sas = session.begin_manual_pairing("conn2", "١٢٣٤٥٦", client.cert_pem, now=1002.0)
    assert not ok_manual
    assert sas is None
    assert session.attempts == 2


def test_complete_pairing_rejects_mismatched_device_id_without_pinning(tmp_path: Path):
    desktop = load_or_create_identity(tmp_path / "d")
    c1 = load_or_create_identity(tmp_path / "c1")
    c2 = load_or_create_identity(tmp_path / "c2")
    store = TrustStore(tmp_path / "trusted.json")
    session = PairingSession()
    bundle = session.start(desktop, 54870, "fedora", ["192.168.1.42"], now=1000.0)

    ok, _ = session.begin_manual_pairing("conn1", bundle.manual_code, c1.cert_pem, now=1001.0)
    assert ok

    # Mismatched device_id must fail without pinning or consuming the session
    assert not session.complete_pairing(store, "conn1", c2.sha256_hex, "Spoofed", desktop_confirmed=True, now=1002.0)
    assert not store.is_trusted(c1.sha256_hex)
    assert not store.is_trusted(c2.sha256_hex)
    assert store.list_devices() == []
    assert session.state == PairingState.PENDING_CONFIRM

    # Uppercase matching fingerprint succeeds and pins canonical lowercase device_id
    assert session.complete_pairing(store, "conn1", c1.sha256_hex.upper(), "Xiaomi 12", desktop_confirmed=True, now=1003.0)
    assert store.is_trusted(c1.sha256_hex)
    assert store.list_devices()[0]["device_id"] == c1.sha256_hex
