import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


PLAN2_TYPES = {
    "device_status",
    "lock_state",
    "quick_toggle",
    "quick_toggle_state",
    "media_metadata",
    "media_action",
    "notification_sync",
    "notification_post",
    "notification_dismiss",
    "notification_reply",
    "notification_apps",
    "notification_filter_update",
}


def test_control_frames_vectors_schema_and_non_ascii():
    vectors = json.loads((ROOT / "shared/test-vectors/control_frames.json").read_text(encoding="utf-8"))
    assert len(vectors["valid"]) == 19
    present_types = {case["message"]["type"] for case in vectors["valid"]}
    assert PLAN2_TYPES <= present_types
    assert any(not case["message"]["payload"].get("device_name", "").isascii() for case in vectors["valid"])
    for case in vectors["valid"]:
        assert set(case.keys()) == {"name", "message", "frame_hex"}
        assert list(case["message"].keys()) == ["v", "id", "type", "ts", "payload"]
        assert case["message"]["v"] == 1
        raw = bytes.fromhex(case["frame_hex"])
        body = json.dumps(case["message"], separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        assert int.from_bytes(raw[:4], "big") == len(body)
        assert raw[4:] == body
        if case["message"]["type"] == "notification_filter_update":
            override_keys = list(case["message"]["payload"]["overrides"].keys())
            assert override_keys == sorted(override_keys)
    assert set(vectors["invalid_frame_lengths"]) >= {0, 1_048_577, 2_147_483_648}


def test_pairing_and_sas_vectors_schema():
    vectors = json.loads((ROOT / "shared/test-vectors/pairing_payload.json").read_text(encoding="utf-8"))
    valid = vectors["valid"][0]["payload"]
    assert set(valid.keys()) == {"v", "ips", "port", "token", "cert_sha256", "host"}
    assert len(valid["cert_sha256"]) == 64
    assert vectors["valid"][0]["raw_json"] == json.dumps(valid, separators=(",", ":"), ensure_ascii=False)
    assert len(vectors["invalid"]) >= 3
    assert len(vectors["sas_vectors"]) >= 1
    for sas in vectors["sas_vectors"]:
        assert len(sas["expected_code"]) == 6
        material = f"phonelink-v1-sas:{sas['desktop_fp'].lower()}:{sas['client_fp'].lower()}".encode("ascii")
        digest = hashlib.sha256(material).digest()
        expected = f"{int.from_bytes(digest[:4], 'big') % 1_000_000:06d}"
        assert sas["expected_code"] == expected
