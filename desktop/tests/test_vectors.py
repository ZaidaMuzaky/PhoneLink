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


PLAN3_TYPES = {
    "screen_start",
    "screen_stop",
    "screen_config",
    "request_keyframe",
    "input_event",
}


PHASE2_PLAN1_TYPES = {
    "transfer_offer",
    "transfer_accept",
    "transfer_cancel",
    "transfer_complete",
}


PHASE2_PLAN2_TYPES = {
    "clipboard_sync",
}


PHASE2_PLAN3_TYPES = {
    "photos_list_request",
    "photos_list_response",
    "photo_thumbnail_request",
    "photo_thumbnail_response",
    "photo_download_request",
    "photos_changed",
}


PHASE3_PLAN1_TYPES = {
    "sms_threads_request",
    "sms_threads_response",
    "sms_messages_request",
    "sms_messages_response",
    "sms_send_request",
    "sms_send_result",
    "contacts_search_request",
    "contacts_search_response",
    "sms_changed",
}


PHASE3_PLAN2_TYPES = {
    "call_state",
    "call_action",
    "call_action_result",
    "call_log_request",
    "call_log_response",
    "calls_changed",
}


def test_control_frames_vectors_schema_and_non_ascii():
    vectors = json.loads((ROOT / "shared/test-vectors/control_frames.json").read_text(encoding="utf-8"))
    assert len(vectors["valid"]) == 56
    present_types = {case["message"]["type"] for case in vectors["valid"]}
    assert PLAN2_TYPES <= present_types
    assert PLAN3_TYPES <= present_types
    assert PHASE2_PLAN1_TYPES <= present_types
    assert PHASE2_PLAN2_TYPES <= present_types
    assert PHASE2_PLAN3_TYPES <= present_types
    assert PHASE3_PLAN1_TYPES <= present_types
    assert PHASE3_PLAN2_TYPES <= present_types
    assert any(not case["message"]["payload"].get("device_name", "").isascii() for case in vectors["valid"])
    assert any(
        case["message"]["type"] == "input_event"
        and case["message"]["payload"].get("kind") == "text_input"
        and not case["message"]["payload"].get("text", "").isascii()
        for case in vectors["valid"]
    )
    assert any(
        case["message"]["type"] == "transfer_offer"
        and not case["message"]["payload"].get("filename", "").isascii()
        for case in vectors["valid"]
    )
    assert any(
        case["message"]["type"] == "clipboard_sync"
        and case["message"]["payload"].get("content_type") == "text"
        and not case["message"]["payload"].get("text", "").isascii()
        for case in vectors["valid"]
    )
    assert any(
        case["message"]["type"] == "photos_list_response"
        and any(not item.get("filename", "").isascii() for item in case["message"]["payload"].get("photos", []))
        for case in vectors["valid"]
    )
    assert any(
        case["message"]["type"] == "sms_threads_response"
        and any(
            item.get("is_group") is True and item.get("is_mms") is True
            for item in case["message"]["payload"].get("threads", [])
        )
        for case in vectors["valid"]
    )
    assert any(
        case["message"]["type"] == "sms_messages_response"
        and any(not item.get("body", "").isascii() for item in case["message"]["payload"].get("messages", []))
        for case in vectors["valid"]
    )
    assert any(
        case["message"]["type"] == "call_state"
        and case["message"]["payload"].get("bt_hfp_active") is True
        and not case["message"]["payload"].get("display_name", "").isascii()
        for case in vectors["valid"]
    )
    assert any(
        case["message"]["type"] == "call_log_response"
        and any(not item.get("display_name", "").isascii() for item in case["message"]["payload"].get("entries", []))
        for case in vectors["valid"]
    )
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


def test_media_frames_vectors_schema():
    vectors = json.loads((ROOT / "shared/test-vectors/media_frames.json").read_text(encoding="utf-8"))
    assert len(vectors["valid"]) == 3
    names = [case["name"] for case in vectors["valid"]]
    assert names == ["config_sps_pps", "keyframe_idr", "delta_slice"]
    for case in vectors["valid"]:
        assert set(case.keys()) == {"name", "flags", "pts_us", "data_hex", "frame_hex"}
        assert (case["flags"] & ~0x03) == 0
        assert type(case["pts_us"]) is int and case["pts_us"] >= 0
        data = bytes.fromhex(case["data_hex"])
        raw = bytes.fromhex(case["frame_hex"])
        assert len(data) >= 1
        frame_len = int.from_bytes(raw[:4], "big")
        assert frame_len == 9 + len(data)
        assert raw[4] == case["flags"]
        assert int.from_bytes(raw[5:13], "big") == case["pts_us"]
        assert raw[13:] == data
    assert vectors["invalid_frame_lengths"] == [0, 9, 4_194_305, 2_147_483_648]
    assert vectors["invalid_flags"] == [4, 255]


def test_transfer_frames_vectors_schema():
    vectors = json.loads((ROOT / "shared/test-vectors/transfer_frames.json").read_text(encoding="utf-8"))
    assert len(vectors["valid"]) == 3
    names = [case["name"] for case in vectors["valid"]]
    assert names == ["data_chunk", "eof_sha256", "abort_stream"]
    for case in vectors["valid"]:
        assert set(case.keys()) == {"name", "flags", "offset", "data_hex", "frame_hex"}
        assert (case["flags"] & ~0x03) == 0 and case["flags"] != 0x03
        assert type(case["offset"]) is int and case["offset"] >= 0
        data = bytes.fromhex(case["data_hex"])
        raw = bytes.fromhex(case["frame_hex"])
        frame_len = int.from_bytes(raw[:4], "big")
        assert frame_len == 9 + len(data)
        assert raw[4] == case["flags"]
        assert int.from_bytes(raw[5:13], "big") == case["offset"]
        assert raw[13:] == data
    assert vectors["invalid_frame_lengths"] == [0, 8, 1_048_577, 2_147_483_648]
    assert vectors["invalid_flags"] == [3, 4, 255]
    assert vectors["invalid_data_payload_lengths"] == [0]
    assert vectors["invalid_eof_payload_lengths"] == [0, 31, 33]
    assert vectors["invalid_abort_payload_lengths"] == [1]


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
