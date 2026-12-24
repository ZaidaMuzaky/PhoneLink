"""Pure-stdlib tests for Phase 3 Plan 1 SMS and Contacts protocol messages and validation."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from phonelink.protocol.framing import ProtocolError, encode_frame
from phonelink.state.models import (
    CONTACTS_SEARCH_LIMIT_MAX,
    CONTACTS_SEARCH_LIMIT_MIN,
    CONTACTS_SEARCH_QUERY_MAX_CHARS,
    MMS_PLACEHOLDER_TEXT,
    PHASE3_PLAN1_MESSAGE_TYPES,
    SMS_BODY_PREVIEW_MAX_CHARS,
    SMS_CHANGED_REASONS,
    SMS_LIST_LIMIT_MAX,
    SMS_LIST_LIMIT_MIN,
    SMS_MAX_SIMS,
    SMS_MESSAGE_DIRECTIONS,
    SMS_MESSAGE_STATUSES,
    SMS_SEND_BODY_MAX_CHARS,
    SMS_SEND_ERRORS,
    SMS_SEND_STATUSES,
    ContactEntry,
    ContactsSearchRequest,
    ContactsSearchResponse,
    SmsChangedNotice,
    SmsMessage,
    SmsMessagesRequest,
    SmsMessagesResponse,
    SmsSendRequest,
    SmsSendResult,
    SmsSimInfo,
    SmsThread,
    SmsThreadsRequest,
    SmsThreadsResponse,
    build_contacts_search_request,
    build_contacts_search_response,
    build_sms_changed,
    build_sms_messages_request,
    build_sms_messages_response,
    build_sms_send_request,
    build_sms_send_result,
    build_sms_threads_request,
    build_sms_threads_response,
    is_valid_sms_cursor,
    parse_contacts_search_request,
    parse_contacts_search_response,
    parse_sms_changed,
    parse_sms_messages_request,
    parse_sms_messages_response,
    parse_sms_send_request,
    parse_sms_send_result,
    parse_sms_threads_request,
    parse_sms_threads_response,
)

ROOT = Path(__file__).resolve().parents[2]


def _expect_protocol_error(fn, label: str) -> None:
    try:
        fn()
    except ProtocolError:
        return
    raise AssertionError(f"Expected ProtocolError for {label}")


def test_phase3_plan1_constants_and_capabilities():
    assert PHASE3_PLAN1_MESSAGE_TYPES == {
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
    assert MMS_PLACEHOLDER_TEXT == "[MMS attachment — view on phone]"
    assert SMS_LIST_LIMIT_MIN == 1
    assert SMS_LIST_LIMIT_MAX == 100
    assert SMS_MAX_SIMS == 8
    assert SMS_SEND_BODY_MAX_CHARS == 2_000
    assert CONTACTS_SEARCH_QUERY_MAX_CHARS == 128
    assert CONTACTS_SEARCH_LIMIT_MIN == 1
    assert CONTACTS_SEARCH_LIMIT_MAX == 50
    assert SMS_BODY_PREVIEW_MAX_CHARS == 512
    assert SMS_MESSAGE_DIRECTIONS == {"incoming", "outgoing"}
    assert SMS_MESSAGE_STATUSES == {"received", "sending", "sent", "delivered", "failed"}
    assert SMS_SEND_STATUSES == {"sent", "delivered", "failed"}
    assert SMS_SEND_ERRORS == {
        "",
        "permission_denied",
        "invalid_address",
        "no_service",
        "radio_off",
        "send_error",
    }
    assert SMS_CHANGED_REASONS == {"sms_received", "sms_store_changed", "permission_changed"}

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
    assert "sms" in default_caps


def test_phase3_plan1_vectors_round_trip_and_key_order():
    vectors = json.loads((ROOT / "shared/test-vectors/control_frames.json").read_text(encoding="utf-8"))
    by_name = {entry["name"]: entry for entry in vectors["valid"]}

    # 1. sms_threads_request
    entry = by_name["sms_threads_request"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["limit", "cursor"]
    treq = parse_sms_threads_request(msg["payload"])
    assert isinstance(treq, SmsThreadsRequest)
    assert treq == SmsThreadsRequest(limit=30, cursor="1733068795000:12")
    rebuilt = build_sms_threads_request(treq.limit, treq.cursor, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["limit", "cursor"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 2. sms_threads_response
    entry = by_name["sms_threads_response"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["permission_granted", "sims", "threads", "next_cursor", "has_more"]
    assert list(msg["payload"]["sims"][0].keys()) == ["sub_id", "display_name", "slot_index", "is_default"]
    assert list(msg["payload"]["threads"][0].keys()) == [
        "thread_id",
        "address",
        "display_name",
        "snippet",
        "timestamp_ms",
        "is_mms",
        "is_group",
        "unread_hint",
        "sub_id",
    ]
    tresp = parse_sms_threads_response(msg["payload"])
    assert isinstance(tresp, SmsThreadsResponse)
    assert len(tresp.sims) == 1
    assert isinstance(tresp.sims[0], SmsSimInfo)
    assert len(tresp.threads) == 2
    assert isinstance(tresp.threads[0], SmsThread)
    assert tresp.threads[0].snippet == "晚餐 7 点见 🍜"
    assert tresp.threads[0].is_group is False
    assert tresp.threads[1].is_mms is True
    assert tresp.threads[1].is_group is True
    assert tresp.threads[1].snippet == MMS_PLACEHOLDER_TEXT
    rebuilt = build_sms_threads_response(
        permission_granted=tresp.permission_granted,
        sims=tresp.sims,
        threads=tresp.threads,
        next_cursor=tresp.next_cursor,
        has_more=tresp.has_more,
        msg_id=msg["id"],
        ts=msg["ts"],
    )
    assert list(rebuilt["payload"].keys()) == ["permission_granted", "sims", "threads", "next_cursor", "has_more"]
    assert list(rebuilt["payload"]["sims"][0].keys()) == ["sub_id", "display_name", "slot_index", "is_default"]
    assert list(rebuilt["payload"]["threads"][0].keys()) == [
        "thread_id",
        "address",
        "display_name",
        "snippet",
        "timestamp_ms",
        "is_mms",
        "is_group",
        "unread_hint",
        "sub_id",
    ]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 3. sms_messages_request
    entry = by_name["sms_messages_request"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["thread_id", "limit", "cursor"]
    mreq = parse_sms_messages_request(msg["payload"])
    assert isinstance(mreq, SmsMessagesRequest)
    assert mreq == SmsMessagesRequest(thread_id="12", limit=50, cursor="1733068795000:101")
    rebuilt = build_sms_messages_request(mreq.thread_id, mreq.limit, mreq.cursor, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["thread_id", "limit", "cursor"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 4. sms_messages_response (canonical 8 wire keys; Python SmsMessage.error is non-wire)
    entry = by_name["sms_messages_response"]
    msg = entry["message"]
    expected_msg_keys = ["msg_id", "thread_id", "direction", "body", "timestamp_ms", "is_mms", "status", "sub_id"]
    assert list(msg["payload"].keys()) == ["permission_granted", "thread_id", "messages", "next_cursor", "has_more"]
    assert list(msg["payload"]["messages"][0].keys()) == expected_msg_keys
    mresp = parse_sms_messages_response({
        **msg["payload"],
        "messages": [{**msg["payload"]["messages"][0], "error": "ignored_wire_error"}],
    })
    assert isinstance(mresp, SmsMessagesResponse)
    assert isinstance(mresp.messages[0], SmsMessage)
    assert mresp.messages[0].body == "晚餐 7 点见 🍜"
    assert mresp.messages[0].error == ""
    msg_with_local_error = SmsMessage(
        msg_id=mresp.messages[0].msg_id,
        thread_id=mresp.messages[0].thread_id,
        direction=mresp.messages[0].direction,
        body=mresp.messages[0].body,
        timestamp_ms=mresp.messages[0].timestamp_ms,
        is_mms=mresp.messages[0].is_mms,
        status=mresp.messages[0].status,
        sub_id=mresp.messages[0].sub_id,
        error="no_service",
    )
    rebuilt = build_sms_messages_response(
        permission_granted=mresp.permission_granted,
        thread_id=mresp.thread_id,
        messages=[msg_with_local_error],
        next_cursor=mresp.next_cursor,
        has_more=mresp.has_more,
        msg_id=msg["id"],
        ts=msg["ts"],
    )
    assert list(rebuilt["payload"]["messages"][0].keys()) == expected_msg_keys
    assert "error" not in rebuilt["payload"]["messages"][0]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 5. sms_send_request
    entry = by_name["sms_send_request"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["request_id", "address", "body", "sub_id"]
    sreq = parse_sms_send_request(msg["payload"])
    assert isinstance(sreq, SmsSendRequest)
    assert sreq.body == "好的，晚餐 7 点见 🍜"
    rebuilt = build_sms_send_request(
        sreq.request_id, sreq.address, sreq.body, sreq.sub_id, msg_id=msg["id"], ts=msg["ts"]
    )
    assert list(rebuilt["payload"].keys()) == ["request_id", "address", "body", "sub_id"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 6. sms_send_result
    entry = by_name["sms_send_result"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["request_id", "status", "error", "msg_id", "thread_id"]
    sres = parse_sms_send_result(msg["payload"])
    assert isinstance(sres, SmsSendResult)
    assert sres == SmsSendResult(request_id="sms-2026-001", status="sent", error="", msg_id="102", thread_id="12")
    rebuilt = build_sms_send_result(
        sres.request_id, sres.status, sres.error, sres.msg_id, sres.thread_id, msg_id=msg["id"], ts=msg["ts"]
    )
    assert list(rebuilt["payload"].keys()) == ["request_id", "status", "error", "msg_id", "thread_id"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 7. contacts_search_request
    entry = by_name["contacts_search_request"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["query", "limit"]
    creq = parse_contacts_search_request(msg["payload"])
    assert isinstance(creq, ContactsSearchRequest)
    assert creq == ContactsSearchRequest(query="Alice", limit=20)
    rebuilt = build_contacts_search_request(creq.query, creq.limit, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["query", "limit"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 8. contacts_search_response
    entry = by_name["contacts_search_response"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["permission_granted", "contacts"]
    assert list(msg["payload"]["contacts"][0].keys()) == ["contact_id", "display_name", "phone_number", "phone_label"]
    cresp = parse_contacts_search_response(msg["payload"])
    assert isinstance(cresp, ContactsSearchResponse)
    assert isinstance(cresp.contacts[0], ContactEntry)
    assert cresp.contacts[0].display_name == "Alice · 小明"
    rebuilt = build_contacts_search_response(
        permission_granted=cresp.permission_granted,
        contacts=cresp.contacts,
        msg_id=msg["id"],
        ts=msg["ts"],
    )
    assert list(rebuilt["payload"].keys()) == ["permission_granted", "contacts"]
    assert list(rebuilt["payload"]["contacts"][0].keys()) == [
        "contact_id",
        "display_name",
        "phone_number",
        "phone_label",
    ]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 9. sms_changed
    entry = by_name["sms_changed"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["reason", "thread_id", "sender", "display_name", "body_preview"]
    changed = parse_sms_changed(msg["payload"])
    assert isinstance(changed, SmsChangedNotice)
    assert changed.body_preview == "晚餐 7 点见 🍜"
    rebuilt = build_sms_changed(
        changed.reason,
        changed.thread_id,
        changed.sender,
        changed.display_name,
        changed.body_preview,
        msg_id=msg["id"],
        ts=msg["ts"],
    )
    assert list(rebuilt["payload"].keys()) == ["reason", "thread_id", "sender", "display_name", "body_preview"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]


def test_is_valid_sms_cursor():
    assert is_valid_sms_cursor("0:0") is True
    assert is_valid_sms_cursor("1733068795000:12") is True
    assert is_valid_sms_cursor("9223372036854775807:9223372036854775807") is True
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
    ):
        assert is_valid_sms_cursor(bad) is False, f"Expected invalid cursor: {bad!r}"


def test_phase3_plan1_validation_bounds_and_rejections():
    # sms_threads_request
    assert parse_sms_threads_request({"limit": 1, "cursor": ""}).limit == 1
    assert parse_sms_threads_request({"limit": 100, "cursor": "0:0"}).limit == 100
    for bad in (
        {"limit": 0, "cursor": ""},
        {"limit": 101, "cursor": ""},
        {"limit": True, "cursor": ""},
        {"limit": 10, "cursor": "-1:2"},
        {"limit": 10, "cursor": "1:2\n"},
        {"limit": 10, "cursor": "١:٢"},
    ):
        _expect_protocol_error(lambda r=bad: parse_sms_threads_request(r), f"sms_threads_request {bad}")

    # sms_threads_response
    good_sim = {"sub_id": -1, "display_name": "Default", "slot_index": -1, "is_default": True}
    good_thread = {
        "thread_id": "1",
        "address": "+15550001111",
        "display_name": "Alice",
        "snippet": "Hi",
        "timestamp_ms": 0,
        "is_mms": False,
        "is_group": False,
        "unread_hint": False,
        "sub_id": -1,
    }
    good_tresp = {
        "permission_granted": True,
        "sims": [good_sim],
        "threads": [good_thread],
        "next_cursor": "",
        "has_more": False,
    }
    assert parse_sms_threads_response(good_tresp).threads[0].is_group is False
    sims_8 = [{**good_sim, "sub_id": i} for i in range(SMS_MAX_SIMS)]
    assert len(parse_sms_threads_response({**good_tresp, "sims": sims_8}).sims) == SMS_MAX_SIMS
    _expect_protocol_error(
        lambda: parse_sms_threads_response({**good_tresp, "sims": sims_8 + [good_sim]}),
        "9 sims",
    )
    threads_100 = [{**good_thread, "thread_id": str(i)} for i in range(1, SMS_LIST_LIMIT_MAX + 1)]
    assert len(parse_sms_threads_response({**good_tresp, "threads": threads_100}).threads) == SMS_LIST_LIMIT_MAX
    _expect_protocol_error(
        lambda: parse_sms_threads_response({**good_tresp, "threads": threads_100 + [{**good_thread, "thread_id": "101"}]}),
        "101 threads",
    )
    _expect_protocol_error(
        lambda: parse_sms_threads_response({**good_tresp, "sims": [{**good_sim, "sub_id": -2}]}),
        "sim sub_id -2",
    )
    _expect_protocol_error(
        lambda: parse_sms_threads_response({**good_tresp, "sims": [{**good_sim, "slot_index": -2}]}),
        "sim slot_index -2",
    )
    _expect_protocol_error(
        lambda: parse_sms_threads_response({**good_tresp, "threads": [{**good_thread, "is_group": "yes"}]}),
        "non-bool is_group",
    )
    _expect_protocol_error(
        lambda: parse_sms_threads_response({**good_tresp, "threads": [{**good_thread, "thread_id": "  "}]}),
        "blank thread_id",
    )
    _expect_protocol_error(
        lambda: parse_sms_threads_response({**good_tresp, "threads": [{**good_thread, "sub_id": -2}]}),
        "thread sub_id -2",
    )
    _expect_protocol_error(
        lambda: parse_sms_threads_response({**good_tresp, "next_cursor": "1:2\n"}),
        "bad next_cursor",
    )

    # sms_messages_request
    assert parse_sms_messages_request({"thread_id": "12", "limit": 1, "cursor": ""}).limit == 1
    assert parse_sms_messages_request({"thread_id": "12", "limit": 100, "cursor": "0:0"}).limit == 100
    for bad in (
        {"thread_id": "  ", "limit": 10, "cursor": ""},
        {"thread_id": "12", "limit": 0, "cursor": ""},
        {"thread_id": "12", "limit": 101, "cursor": ""},
        {"thread_id": "12", "limit": 10, "cursor": "١:٢"},
    ):
        _expect_protocol_error(lambda r=bad: parse_sms_messages_request(r), f"sms_messages_request {bad}")

    # sms_messages_response
    good_msg = {
        "msg_id": "1",
        "thread_id": "12",
        "direction": "incoming",
        "body": "Hello",
        "timestamp_ms": 0,
        "is_mms": False,
        "status": "received",
        "sub_id": -1,
    }
    good_mresp = {
        "permission_granted": True,
        "thread_id": "12",
        "messages": [good_msg],
        "next_cursor": "",
        "has_more": False,
    }
    msgs_100 = [{**good_msg, "msg_id": str(i)} for i in range(1, SMS_LIST_LIMIT_MAX + 1)]
    assert len(parse_sms_messages_response({**good_mresp, "messages": msgs_100}).messages) == SMS_LIST_LIMIT_MAX
    _expect_protocol_error(
        lambda: parse_sms_messages_response({**good_mresp, "messages": msgs_100 + [{**good_msg, "msg_id": "101"}]}),
        "101 messages",
    )
    for bad_m in (
        {**good_msg, "direction": "sideways"},
        {**good_msg, "status": "queued"},
        {**good_msg, "sub_id": -2},
        {**good_msg, "msg_id": ""},
        {**good_msg, "thread_id": " "},
    ):
        _expect_protocol_error(
            lambda bm=bad_m: parse_sms_messages_response({**good_mresp, "messages": [bm]}),
            f"bad message {bad_m}",
        )

    # sms_send_request
    assert build_sms_send_request("req_1", "+15551234567", "a" * SMS_SEND_BODY_MAX_CHARS)["payload"]["sub_id"] == -1
    for bad in (
        {"request_id": "", "address": "+1555", "body": "hi", "sub_id": -1},
        {"request_id": "bad id", "address": "+1555", "body": "hi", "sub_id": -1},
        {"request_id": "a" * 129, "address": "+1555", "body": "hi", "sub_id": -1},
        {"request_id": "req-1", "address": "  ", "body": "hi", "sub_id": -1},
        {"request_id": "req-1", "address": "+1555", "body": "", "sub_id": -1},
        {"request_id": "req-1", "address": "+1555", "body": "x" * (SMS_SEND_BODY_MAX_CHARS + 1), "sub_id": -1},
        {"request_id": "req-1", "address": "+1555", "body": "hi", "sub_id": -2},
    ):
        _expect_protocol_error(lambda r=bad: parse_sms_send_request(r), f"sms_send_request {bad}")
    _expect_protocol_error(
        lambda: build_sms_send_request("req-1", "+1555", "x" * (SMS_SEND_BODY_MAX_CHARS + 1)),
        "build sms_send_request body > 2000",
    )

    # sms_send_result pairing rule
    assert parse_sms_send_result({"request_id": "r1", "status": "delivered", "error": "", "msg_id": "", "thread_id": ""}).status == "delivered"
    assert parse_sms_send_result({"request_id": "r1", "status": "failed", "error": "no_service", "msg_id": "", "thread_id": ""}).error == "no_service"
    for bad in (
        {"request_id": "bad id", "status": "sent", "error": "", "msg_id": "", "thread_id": ""},
        {"request_id": "r1", "status": "sending", "error": "", "msg_id": "", "thread_id": ""},
        {"request_id": "r1", "status": "failed", "error": "", "msg_id": "", "thread_id": ""},
        {"request_id": "r1", "status": "sent", "error": "send_error", "msg_id": "", "thread_id": ""},
        {"request_id": "r1", "status": "delivered", "error": "radio_off", "msg_id": "", "thread_id": ""},
        {"request_id": "r1", "status": "failed", "error": "unknown", "msg_id": "", "thread_id": ""},
    ):
        _expect_protocol_error(lambda r=bad: parse_sms_send_result(r), f"sms_send_result {bad}")

    # contacts_search_request
    assert parse_contacts_search_request({"query": "a" * CONTACTS_SEARCH_QUERY_MAX_CHARS, "limit": 50}).limit == 50
    for bad in (
        {"query": "a" * (CONTACTS_SEARCH_QUERY_MAX_CHARS + 1), "limit": 10},
        {"query": "", "limit": 0},
        {"query": "", "limit": 51},
        {"query": "", "limit": True},
    ):
        _expect_protocol_error(lambda r=bad: parse_contacts_search_request(r), f"contacts_search_request {bad}")

    # contacts_search_response
    good_contact = {"contact_id": "1", "display_name": "Alice", "phone_number": "+1555", "phone_label": "Mobile"}
    contacts_50 = [{**good_contact, "contact_id": str(i)} for i in range(1, CONTACTS_SEARCH_LIMIT_MAX + 1)]
    assert len(parse_contacts_search_response({"permission_granted": True, "contacts": contacts_50}).contacts) == CONTACTS_SEARCH_LIMIT_MAX
    _expect_protocol_error(
        lambda: parse_contacts_search_response({"permission_granted": True, "contacts": contacts_50 + [{**good_contact, "contact_id": "51"}]}),
        "51 contacts",
    )
    _expect_protocol_error(
        lambda: parse_contacts_search_response({"permission_granted": True, "contacts": [{**good_contact, "contact_id": " "}]}),
        "blank contact_id",
    )

    # sms_changed
    assert parse_sms_changed({
        "reason": "permission_changed",
        "thread_id": "",
        "sender": "",
        "display_name": "",
        "body_preview": "x" * SMS_BODY_PREVIEW_MAX_CHARS,
    }).reason == "permission_changed"
    _expect_protocol_error(
        lambda: parse_sms_changed({
            "reason": "deleted",
            "thread_id": "",
            "sender": "",
            "display_name": "",
            "body_preview": "",
        }),
        "bad sms_changed reason",
    )
    _expect_protocol_error(
        lambda: parse_sms_changed({
            "reason": "sms_received",
            "thread_id": "1",
            "sender": "+1555",
            "display_name": "A",
            "body_preview": "x" * (SMS_BODY_PREVIEW_MAX_CHARS + 1),
        }),
        "body_preview > 512",
    )

    # >4,300-digit cursors must return False without raising ValueError from int().
    assert is_valid_sms_cursor("9" * 5000 + ":0") is False
    assert is_valid_sms_cursor("0:" + "9" * 5000) is False
    assert is_valid_sms_cursor("0" * 5000 + "1:2") is True
    assert is_valid_sms_cursor("1:" + "0" * 5000 + "2") is True
    _expect_protocol_error(
        lambda: parse_sms_threads_request({"limit": 10, "cursor": "9" * 5000 + ":1"}),
        "5000-digit cursor",
    )
