"""LAN IP discovery, SAS verification code derivation, and pairing state machine."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import secrets
import subprocess
import time
from dataclasses import dataclass
from enum import Enum

from phonelink.security.identity import DeviceIdentity, TrustStore, cert_pem_to_sha256_hex

_IGNORED_IFACE_EXACT = {"lo"}
_IGNORED_IFACE_PREFIXES = ("virbr", "docker", "podman", "br-", "veth")


class PairingState(str, Enum):
    """Lifecycle states for a single-use pairing session."""

    IDLE = "IDLE"
    ACTIVE = "ACTIVE"
    PENDING_CONFIRM = "PENDING_CONFIRM"
    COMPLETED = "COMPLETED"
    LOCKED = "LOCKED"
    EXPIRED = "EXPIRED"


@dataclass(frozen=True)
class PairingBundle:
    """Generated QR payload JSON, manual 6-digit code, and session expiration timestamp."""

    qr_json: str
    manual_code: str
    expires_at: float


def _is_virtual_or_loopback_iface(name: str) -> bool:
    return name in _IGNORED_IFACE_EXACT or name.startswith(_IGNORED_IFACE_PREFIXES)


def _read_system_ipv4_interfaces() -> dict[str, list[str]]:
    proc = subprocess.run(
        ["ip", "-j", "addr"],
        capture_output=True,
        text=True,
        check=True,
    )
    ifaces: dict[str, list[str]] = {}
    for item in json.loads(proc.stdout or "[]"):
        ifname = item.get("ifname")
        if not ifname:
            continue
        addrs = [
            addr["local"]
            for addr in item.get("addr_info", [])
            if addr.get("family") == "inet" and isinstance(addr.get("local"), str)
        ]
        ifaces[ifname] = addrs
    return ifaces


def list_candidate_lan_ips(interfaces: dict[str, list[str]] | None = None) -> list[str]:
    """Return candidate IPv4 LAN addresses excluding virtual, loopback, and link-local ranges."""
    iface_map = _read_system_ipv4_interfaces() if interfaces is None else interfaces
    seen: set[str] = set()
    candidates: list[str] = []

    for ifname, addrs in iface_map.items():
        if _is_virtual_or_loopback_iface(ifname):
            continue
        for raw_ip in addrs:
            try:
                parsed = ipaddress.ip_address(raw_ip)
            except ValueError:
                continue
            if not isinstance(parsed, ipaddress.IPv4Address):
                continue
            if parsed.is_loopback or parsed.is_link_local or parsed.is_unspecified or parsed.is_multicast:
                continue
            ip_str = str(parsed)
            if ip_str not in seen:
                seen.add(ip_str)
                candidates.append(ip_str)

    return candidates


def derive_verification_code(desktop_fp_hex: str, client_fp_hex: str) -> str:
    """Derive canonical 6-digit SAS verification code from desktop and client fingerprints."""
    material = f"phonelink-v1-sas:{desktop_fp_hex.lower()}:{client_fp_hex.lower()}".encode("ascii")
    code_int = int.from_bytes(hashlib.sha256(material).digest()[:4], "big") % 1_000_000
    return f"{code_int:06d}"


class PairingSession:
    """Stateful, single-use, rate-limited pairing coordinator."""

    def __init__(self) -> None:
        self.state: PairingState = PairingState.IDLE
        self._desktop_fp: str | None = None
        self._token: str | None = None
        self._manual_code: str | None = None
        self._expires_at: float | None = None
        self._max_attempts: int = 5
        self._attempts: int = 0
        self._pending_conn_id: str | None = None
        self._pending_client_fp: str | None = None
        self._pending_client_cert_pem: bytes | None = None
        self._pending_mode: str | None = None

    @property
    def expires_at(self) -> float | None:
        return self._expires_at

    @property
    def attempts(self) -> int:
        return self._attempts

    @property
    def pending_conn_id(self) -> str | None:
        return self._pending_conn_id

    @property
    def pending_client_fp(self) -> str | None:
        return self._pending_client_fp

    @property
    def pending_mode(self) -> str | None:
        return self._pending_mode

    def _clear_secrets_and_pending(self) -> None:
        self._token = None
        self._manual_code = None
        self._pending_conn_id = None
        self._pending_client_fp = None
        self._pending_client_cert_pem = None
        self._pending_mode = None

    def _refresh_expiry(self, now: float) -> bool:
        if (
            self.state in (PairingState.ACTIVE, PairingState.PENDING_CONFIRM)
            and self._expires_at is not None
            and now >= self._expires_at
        ):
            self.state = PairingState.EXPIRED
            self._clear_secrets_and_pending()
            return True
        return False

    def cancel(self) -> None:
        """Reset session to IDLE and discard credentials."""
        self.state = PairingState.IDLE
        self._desktop_fp = None
        self._expires_at = None
        self._attempts = 0
        self._clear_secrets_and_pending()

    def start(
        self,
        identity: DeviceIdentity,
        port: int,
        host: str,
        ips: list[str],
        ttl_seconds: int = 180,
        max_attempts: int = 5,
        now: float | None = None,
    ) -> PairingBundle:
        """Start a fresh pairing window and return QR JSON, manual code, and expiry."""
        if not ips:
            raise ValueError("ips must be a non-empty list")
        if not (1 <= port <= 65535):
            raise ValueError("port must be in 1..65535")

        start_ts = time.monotonic() if now is None else now
        token = secrets.token_hex(16)
        manual_code = f"{secrets.randbelow(1_000_000):06d}"
        expires_at = start_ts + ttl_seconds

        self.state = PairingState.ACTIVE
        self._desktop_fp = identity.sha256_hex.lower()
        self._token = token
        self._manual_code = manual_code
        self._expires_at = expires_at
        self._max_attempts = max_attempts
        self._attempts = 0
        self._pending_conn_id = None
        self._pending_client_fp = None
        self._pending_client_cert_pem = None
        self._pending_mode = None

        qr_payload = {
            "v": 1,
            "ips": list(ips),
            "port": int(port),
            "token": token,
            "cert_sha256": self._desktop_fp,
            "host": host,
        }
        qr_json = json.dumps(qr_payload, separators=(",", ":"), ensure_ascii=False)
        return PairingBundle(qr_json=qr_json, manual_code=manual_code, expires_at=expires_at)

    def _validate_and_bind(
        self,
        *,
        mode: str,
        conn_id: str,
        presented: str,
        expected: str | None,
        client_cert_pem: bytes,
        now: float | None,
    ) -> tuple[bool, str, str | None]:
        now_ts = time.monotonic() if now is None else now
        if self._refresh_expiry(now_ts):
            return False, "expired", None

        if self.state == PairingState.LOCKED:
            return False, "locked", None
        if self.state == PairingState.EXPIRED:
            return False, "expired", None
        if self.state != PairingState.ACTIVE or expected is None:
            return False, "invalid_state", None

        secret_ok = isinstance(presented, str) and hmac.compare_digest(
            presented.encode("utf-8"),
            expected.encode("utf-8"),
        )
        try:
            client_fp = cert_pem_to_sha256_hex(client_cert_pem)
        except (ValueError, TypeError):
            client_fp = None

        if not secret_ok or client_fp is None:
            self._attempts += 1
            if self._attempts >= self._max_attempts:
                self.state = PairingState.LOCKED
                self._clear_secrets_and_pending()
                return False, "locked", None
            reason = "invalid_cert" if secret_ok else ("invalid_token" if mode == "qr" else "invalid_code")
            return False, reason, None

        self.state = PairingState.PENDING_CONFIRM
        self._pending_conn_id = conn_id
        self._pending_client_fp = client_fp
        self._pending_client_cert_pem = client_cert_pem
        self._pending_mode = mode
        return True, "ok", client_fp

    def begin_qr_pairing(
        self,
        conn_id: str,
        token: str,
        client_cert_pem: bytes,
        now: float | None = None,
    ) -> tuple[bool, str]:
        """Validate QR token and bind the session to `conn_id` for auto-confirmed completion."""
        ok, reason, _ = self._validate_and_bind(
            mode="qr",
            conn_id=conn_id,
            presented=token,
            expected=self._token,
            client_cert_pem=client_cert_pem,
            now=now,
        )
        return ok, reason

    def begin_manual_pairing(
        self,
        conn_id: str,
        code: str,
        client_cert_pem: bytes,
        now: float | None = None,
    ) -> tuple[bool, str | None]:
        """Validate 6-digit manual code, lock to `PENDING_CONFIRM`, and return `(True, sas_code)`."""
        ok, _, client_fp = self._validate_and_bind(
            mode="manual",
            conn_id=conn_id,
            presented=code,
            expected=self._manual_code,
            client_cert_pem=client_cert_pem,
            now=now,
        )
        if not ok or client_fp is None or self._desktop_fp is None:
            return False, None
        return True, derive_verification_code(self._desktop_fp, client_fp)

    def complete_pairing(
        self,
        trust_store: TrustStore,
        conn_id: str,
        device_id: str,
        name: str,
        desktop_confirmed: bool,
        now: float | None = None,
    ) -> bool:
        """Complete an active `PENDING_CONFIRM` pairing and pin the client certificate."""
        now_ts = time.monotonic() if now is None else now
        if self._refresh_expiry(now_ts):
            return False
        if self.state != PairingState.PENDING_CONFIRM:
            return False
        if conn_id != self._pending_conn_id or self._pending_client_cert_pem is None:
            return False
        if not device_id or self._pending_client_fp is None or device_id.lower() != self._pending_client_fp:
            return False
        if self._pending_mode == "manual" and not desktop_confirmed:
            return False

        trust_store.pin(self._pending_client_fp, name, self._pending_client_cert_pem)
        self.state = PairingState.COMPLETED
        self._clear_secrets_and_pending()
        return True
