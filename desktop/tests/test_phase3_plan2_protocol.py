"""Pure-stdlib tests for Phase 3 Plan 2 Phone Calls protocol messages and validation."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from phonelink.protocol.framing import ProtocolError, encode_frame
from phonelink.state.models import (
    CALL_ACTION_REASONS,
    CALL_ACTIONS,
    CALL_DIRECTIONS,
    CALL_DTMF_DIGITS,
    CALL_ID_MAX_CHARS,
    CALL_LOG_LIMIT_MAX,
    CALL_LOG_LIMIT_MIN,
    CALL_LOG_TYPES,
    CALL_NUMBER_MAX_CHARS,
    CALL_STATES,
    CALLS_CHANGED_REASONS,
    PHASE3_PLAN2_MESSAGE_TYPES,
    CallAction,
    CallActionResult,
    CallLogEntry,
    CallLogRequest,
    CallLogResponse,
    CallsChangedNotice,
    CallState,
    build_call_action,
    build_call_action_result,
    build_call_log_request,
    build_call_log_response,
    build_call_state,
    build_calls_changed,
    is_valid_call_cursor,
    parse_call_action,
    parse_call_action_result,
    parse_call_log_request,
    parse_call_log_response,
    parse_call_state,
    parse_calls_changed,
)

ROOT = Path(__file__).resolve().parents[2]


def _expect_protocol_error(fn, label: str) -> None:
    try:
        fn()
    except ProtocolError:
        return
    raise AssertionError(f"Expected ProtocolError for {label}")


def test_phase3_plan2_constants_and_capabilities():
    assert PHASE3_PLAN2_MESSAGE_TYPES == {
        "call_state",
        "call_action",
        "call_action_result",
        "call_log_request",
        "call_log_response",
        "calls_changed",
    }
    assert CALL_STATES == {"idle", "ringing", "dialing", "active"}
    assert CALL_DIRECTIONS == {"", "incoming", "outgoing"}
    assert CALL_ACTIONS == {"answer", "decline", "hangup", "mute", "unmute", "dial", "dtmf"}
    assert CALL_ACTION_REASONS == {"ok", "permission_denied", "no_active_call", "unsupported", "error"}
    assert CALL_LOG_TYPES == {"incoming", "outgoing", "missed", "rejected", "blocked", "voicemail", "unknown"}
    assert CALLS_CHANGED_REASONS == {"call_log_changed", "permission_changed"}
    assert CALL_DTMF_DIGITS == frozenset("0123456789*#")
    assert CALL_ID_MAX_CHARS == 128
    assert CALL_NUMBER_MAX_CHARS == 64
    assert CALL_LOG_LIMIT_MIN == 1
    assert CALL_LOG_LIMIT_MAX == 100

    # Parse DEFAULT_CAPABILITIES via ast so this test stays pure-stdlib (no gi/cryptography import).
    server_src = (ROOT / "desktop/phonelink/net/server.py").read_text(encoding="utf-8")
    tree = ast.parse(server_src)
    default_caps: list[str] | None = None
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "DEFAULT_CAPABILITIES" for t in node.targets)
        ):
            default_caps = ast.literal_eval(node.value)
            break
    assert default_caps is not None
    assert "calls" in default_caps


def test_phase3_plan2_vectors_round_trip_and_key_order():
    vectors = json.loads((ROOT / "shared/test-vectors/control_frames.json").read_text(encoding="utf-8"))
    by_name = {entry["name"]: entry for entry in vectors["valid"]}

    # 1. call_state
    entry = by_name["call_state"]
    msg = entry["message"]
    expected_keys = [
        "state",
        "call_id",
        "number",
        "display_name",
        "direction",
        "started_at_ms",
        "muted",
        "bt_hfp_active",
    ]
    assert list(msg["payload"].keys()) == expected_keys
    cs = parse_call_state(msg["payload"])
    assert isinstance(cs, CallState)
    assert cs.state == "ringing"
    assert cs.display_name == "Alice · 小明"
    assert cs.bt_hfp_active is True
    rebuilt = build_call_state(
        state=cs.state,
        call_id=cs.call_id,
        number=cs.number,
        display_name=cs.display_name,
        direction=cs.direction,
        started_at_ms=cs.started_at_ms,
        muted=cs.muted,
        bt_hfp_active=cs.bt_hfp_active,
        msg_id=msg["id"],
        ts=msg["ts"],
    )
    assert list(rebuilt["payload"].keys()) == expected_keys
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 2. call_action_dial
    entry = by_name["call_action_dial"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["action", "number", "digit", "sub_id"]
    ca = parse_call_action(msg["payload"])
    assert isinstance(ca, CallAction)
    assert ca == CallAction(action="dial", number="+15551234567", digit="", sub_id=1)
    rebuilt = build_call_action(ca.action, number=ca.number, digit=ca.digit, sub_id=ca.sub_id, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["action", "number", "digit", "sub_id"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 3. call_action_dtmf
    entry = by_name["call_action_dtmf"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["action", "number", "digit", "sub_id"]
    ca = parse_call_action(msg["payload"])
    assert isinstance(ca, CallAction)
    assert ca == CallAction(action="dtmf", number="", digit="#", sub_id=-1)
    rebuilt = build_call_action(ca.action, number=ca.number, digit=ca.digit, sub_id=ca.sub_id, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["action", "number", "digit", "sub_id"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 4. call_action_result
    entry = by_name["call_action_result"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["action", "accepted", "reason"]
    car = parse_call_action_result(msg["payload"])
    assert isinstance(car, CallActionResult)
    assert car == CallActionResult(action="dial", accepted=True, reason="ok")
    rebuilt = build_call_action_result(car.action, car.accepted, car.reason, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["action", "accepted", "reason"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 5. call_log_request
    entry = by_name["call_log_request"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["limit", "cursor"]
    clr = parse_call_log_request(msg["payload"])
    assert isinstance(clr, CallLogRequest)
    assert clr == CallLogRequest(limit=40, cursor="1733068700000:201")
    rebuilt = build_call_log_request(clr.limit, clr.cursor, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["limit", "cursor"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 6. call_log_response
    entry = by_name["call_log_response"]
    msg = entry["message"]
    expected_outer = ["permission_granted", "entries", "next_cursor", "has_more"]
    expected_entry = ["entry_id", "number", "display_name", "call_type", "timestamp_ms", "duration_sec", "sub_id"]
    assert list(msg["payload"].keys()) == expected_outer
    assert list(msg["payload"]["entries"][0].keys()) == expected_entry
    clresp = parse_call_log_response(msg["payload"])
    assert isinstance(clresp, CallLogResponse)
    assert len(clresp.entries) == 2
    assert isinstance(clresp.entries[0], CallLogEntry)
    assert clresp.entries[0].call_type == "incoming"
    assert clresp.entries[0].display_name == "Alice · 小明"
    assert clresp.entries[1].call_type == "missed"
    rebuilt = build_call_log_response(
        permission_granted=clresp.permission_granted,
        entries=clresp.entries,
        next_cursor=clresp.next_cursor,
        has_more=clresp.has_more,
        msg_id=msg["id"],
        ts=msg["ts"],
    )
    assert list(rebuilt["payload"].keys()) == expected_outer
    assert list(rebuilt["payload"]["entries"][0].keys()) == expected_entry
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 7. calls_changed
    entry = by_name["calls_changed"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["reason"]
    changed = parse_calls_changed(msg["payload"])
    assert isinstance(changed, CallsChangedNotice)
    assert changed == CallsChangedNotice(reason="call_log_changed")
    rebuilt = build_calls_changed(changed.reason, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["reason"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]


def test_is_valid_call_cursor():
    assert is_valid_call_cursor("0:0") is True
    assert is_valid_call_cursor("1733068700000:201") is True
    assert is_valid_call_cursor("9223372036854775807:9223372036854775807") is True
    assert is_valid_call_cursor("0" * 5000 + "1:2") is True
    assert is_valid_call_cursor("1:" + "0" * 5000 + "2") is True
    for bad in (
        "",
        "-1:2",
        "1:-2",
        "1:",
        ":1",
        "1:2:3",
        "1:2\n",
        " 1:2",
        "1:2 ",
        "a:b",
        "١:٢",
        "9223372036854775808:1",
        "1:9223372036854775808",
        "9" * 5000 + ":0",
        "0:" + "9" * 5000,
    ):
        assert is_valid_call_cursor(bad) is False, f"Expected invalid cursor: {bad!r}"


def test_phase3_plan2_validation_bounds_and_rejections():
    # call_state idle/direction/call_id rules
    idle = CallState.idle()
    assert idle.state == "idle" and idle.call_id == "" and idle.direction == ""
    assert parse_call_state({
        "state": "idle",
        "call_id": "",
        "number": "",
        "display_name": "",
        "direction": "",
        "started_at_ms": 0,
        "muted": False,
        "bt_hfp_active": False,
    }) == idle
    assert parse_call_state({
        "state": "active",
        "call_id": "c" * CALL_ID_MAX_CHARS,
        "number": "",
        "display_name": "Ongoing Call",
        "direction": "",
        "started_at_ms": 123,
        "muted": True,
        "bt_hfp_active": False,
    }).muted is True
    for bad in (
        {"state": "hold", "call_id": "", "number": "", "display_name": "", "direction": "", "started_at_ms": 0, "muted": False, "bt_hfp_active": False},
        {"state": "idle", "call_id": "abc", "number": "", "display_name": "", "direction": "", "started_at_ms": 0, "muted": False, "bt_hfp_active": False},
        {"state": "idle", "call_id": "", "number": "", "display_name": "", "direction": "incoming", "started_at_ms": 0, "muted": False, "bt_hfp_active": False},
        {"state": "ringing", "call_id": "c" * (CALL_ID_MAX_CHARS + 1), "number": "", "display_name": "", "direction": "incoming", "started_at_ms": 0, "muted": False, "bt_hfp_active": False},
        {"state": "ringing", "call_id": "1", "number": "", "display_name": "", "direction": "sideways", "started_at_ms": 0, "muted": False, "bt_hfp_active": False},
        {"state": "ringing", "call_id": "1", "number": "", "display_name": "", "direction": "incoming", "started_at_ms": -1, "muted": False, "bt_hfp_active": False},
        {"state": "ringing", "call_id": "1", "number": "", "display_name": "", "direction": "incoming", "started_at_ms": True, "muted": False, "bt_hfp_active": False},
        {"state": "ringing", "call_id": "1", "number": "", "display_name": "", "direction": "incoming", "started_at_ms": 0, "muted": "no", "bt_hfp_active": False},
        {"state": "ringing", "call_id": "1", "number": "", "display_name": "", "direction": "incoming", "started_at_ms": 0, "muted": False, "bt_hfp_active": 1},
    ):
        _expect_protocol_error(lambda p=bad: parse_call_state(p), f"call_state {bad}")

    # call_action dial/dtmf/other exclusivity
    assert build_call_action("answer")["payload"] == {"action": "answer", "number": "", "digit": "", "sub_id": -1}
    assert build_call_action("dial", number="1" * CALL_NUMBER_MAX_CHARS)["payload"]["sub_id"] == -1
    for digit in "0123456789*#":
        assert parse_call_action({"action": "dtmf", "number": "", "digit": digit, "sub_id": -1}).digit == digit
    for bad in (
        {"action": "hold", "number": "", "digit": "", "sub_id": -1},
        {"action": "dial", "number": "", "digit": "", "sub_id": -1},
        {"action": "dial", "number": "   ", "digit": "", "sub_id": -1},
        {"action": "dial", "number": "1" * (CALL_NUMBER_MAX_CHARS + 1), "digit": "", "sub_id": -1},
        {"action": "dial", "number": "+1555", "digit": "1", "sub_id": -1},
        {"action": "dial", "number": "+1555", "digit": "", "sub_id": -2},
        {"action": "dtmf", "number": "", "digit": "", "sub_id": -1},
        {"action": "dtmf", "number": "", "digit": "12", "sub_id": -1},
        {"action": "dtmf", "number": "", "digit": "A", "sub_id": -1},
        {"action": "dtmf", "number": "+1555", "digit": "1", "sub_id": -1},
        {"action": "answer", "number": "+1555", "digit": "", "sub_id": -1},
        {"action": "hangup", "number": "", "digit": "1", "sub_id": -1},
        {"action": "mute", "number": "", "digit": "", "sub_id": -2},
    ):
        _expect_protocol_error(lambda p=bad: parse_call_action(p), f"call_action {bad}")

    # call_action_result accepted/reason pairing
    assert parse_call_action_result({"action": "hangup", "accepted": True, "reason": "ok"}).reason == "ok"
    for r in ("permission_denied", "no_active_call", "unsupported", "error"):
        assert parse_call_action_result({"action": "hangup", "accepted": False, "reason": r}).reason == r
    for bad in (
        {"action": "hold", "accepted": True, "reason": "ok"},
        {"action": "dial", "accepted": True, "reason": "error"},
        {"action": "dial", "accepted": False, "reason": "ok"},
        {"action": "dial", "accepted": False, "reason": "timeout"},
        {"action": "dial", "accepted": "true", "reason": "ok"},
    ):
        _expect_protocol_error(lambda p=bad: parse_call_action_result(p), f"call_action_result {bad}")

    # call_log_request
    assert parse_call_log_request({"limit": 1, "cursor": ""}).limit == 1
    assert parse_call_log_request({"limit": 100, "cursor": "0:0"}).limit == 100
    for bad in (
        {"limit": 0, "cursor": ""},
        {"limit": 101, "cursor": ""},
        {"limit": True, "cursor": ""},
        {"limit": 10, "cursor": "-1:2"},
        {"limit": 10, "cursor": "1:2\n"},
        {"limit": 10, "cursor": "١:٢"},
        {"limit": 10, "cursor": "9" * 5000 + ":1"},
    ):
        _expect_protocol_error(lambda p=bad: parse_call_log_request(p), f"call_log_request {bad}")

    # call_log_response
    good_entry = {
        "entry_id": "1",
        "number": "+1555",
        "display_name": "Alice",
        "call_type": "incoming",
        "timestamp_ms": 0,
        "duration_sec": 0,
        "sub_id": -1,
    }
    good_resp = {"permission_granted": True, "entries": [good_entry], "next_cursor": "", "has_more": False}
    for ct in CALL_LOG_TYPES:
        assert parse_call_log_response({**good_resp, "entries": [{**good_entry, "call_type": ct}]}).entries[0].call_type == ct
    entries_100 = [{**good_entry, "entry_id": str(i)} for i in range(1, CALL_LOG_LIMIT_MAX + 1)]
    assert len(parse_call_log_response({**good_resp, "entries": entries_100}).entries) == CALL_LOG_LIMIT_MAX
    _expect_protocol_error(
        lambda: parse_call_log_response({**good_resp, "entries": entries_100 + [{**good_entry, "entry_id": "101"}]}),
        "101 call log entries",
    )
    _expect_protocol_error(
        lambda: build_call_log_response(
            permission_granted=True,
            entries=[CallLogEntry(str(i), "", "", "incoming", 0, 0, -1) for i in range(CALL_LOG_LIMIT_MAX + 1)],
            next_cursor="",
            has_more=False,
        ),
        "build 101 call log entries",
    )
    for bad_e in (
        {**good_entry, "entry_id": "  "},
        {**good_entry, "call_type": "conference"},
        {**good_entry, "timestamp_ms": -1},
        {**good_entry, "duration_sec": -1},
        {**good_entry, "sub_id": -2},
    ):
        _expect_protocol_error(
            lambda be=bad_e: parse_call_log_response({**good_resp, "entries": [be]}),
            f"bad call_log entry {bad_e}",
        )
    _expect_protocol_error(
        lambda: parse_call_log_response({**good_resp, "next_cursor": "1:2\n"}),
        "bad next_cursor",
    )

    # calls_changed
    assert parse_calls_changed({"reason": "permission_changed"}).reason == "permission_changed"
    _expect_protocol_error(lambda: parse_calls_changed({"reason": "ringing"}), "bad calls_changed reason")
    _expect_protocol_error(lambda: build_calls_changed("other"), "build bad calls_changed reason")
