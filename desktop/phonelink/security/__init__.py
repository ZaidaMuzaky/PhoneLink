"""Security primitives for PhoneLink desktop."""

from phonelink.security.identity import (
    DeviceIdentity,
    TrustStore,
    cert_pem_to_sha256_hex,
    load_or_create_identity,
)
from phonelink.security.pairing import (
    PairingBundle,
    PairingSession,
    PairingState,
    derive_verification_code,
    list_candidate_lan_ips,
)

__all__ = [
    "DeviceIdentity",
    "PairingBundle",
    "PairingSession",
    "PairingState",
    "TrustStore",
    "cert_pem_to_sha256_hex",
    "derive_verification_code",
    "list_candidate_lan_ips",
    "load_or_create_identity",
]
