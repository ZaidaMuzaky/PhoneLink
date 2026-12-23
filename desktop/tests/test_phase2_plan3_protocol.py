"""Pure-stdlib tests for Phase 2 Plan 3 photos gallery protocol messages and validation."""

from __future__ import annotations

import ast
import base64
import json
from pathlib import Path

from phonelink.protocol.framing import ProtocolError, encode_frame
from phonelink.state.models import (
    PHASE2_PLAN3_MESSAGE_TYPES,
    PHOTO_THUMB_DIM_MAX,
    PHOTO_THUMB_DIM_MIN,
    PHOTO_THUMB_ERRORS,
    PHOTO_THUMB_MAX_BYTES,
    PHOTO_THUMB_MAX_IDS,
    PHOTOS_CHANGED_REASONS,
    PHOTOS_LIST_LIMIT_MAX,
    PHOTOS_LIST_LIMIT_MIN,
    PhotoDownloadRequest,
    PhotoItem,
    PhotosChangedNotice,
    PhotosListRequest,
    PhotosListResponse,
    PhotoThumbnailRequest,
    PhotoThumbnailResponse,
    build_photo_download_request,
    build_photo_thumbnail_request,
    build_photo_thumbnail_response,
    build_photos_changed,
    build_photos_list_request,
    build_photos_list_response,
    is_valid_photo_cursor,
    parse_photo_download_request,
    parse_photo_thumbnail_request,
    parse_photo_thumbnail_response,
    parse_photos_changed,
    parse_photos_list_request,
    parse_photos_list_response,
)

ROOT = Path(__file__).resolve().parents[2]


def _expect_protocol_error(fn, label: str) -> None:
    try:
        fn()
    except ProtocolError:
        return
    raise AssertionError(f"Expected ProtocolError for {label}")


def test_phase2_plan3_constants_and_capabilities():
    assert PHASE2_PLAN3_MESSAGE_TYPES == {
        "photos_list_request",
        "photos_list_response",
        "photo_thumbnail_request",
        "photo_thumbnail_response",
        "photo_download_request",
        "photos_changed",
    }
    assert PHOTOS_LIST_LIMIT_MIN == 1
    assert PHOTOS_LIST_LIMIT_MAX == 100
    assert PHOTO_THUMB_MAX_IDS == 20
    assert PHOTO_THUMB_DIM_MIN == 96
    assert PHOTO_THUMB_DIM_MAX == 512
    assert PHOTO_THUMB_MAX_BYTES == 49_152
    assert PHOTO_THUMB_ERRORS == {"", "not_found", "permission_denied", "decode_error"}
    assert PHOTOS_CHANGED_REASONS == {"media_store_changed", "permission_changed"}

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
    assert "photos" in default_caps


def test_phase2_plan3_vectors_round_trip_and_key_order():
    vectors = json.loads((ROOT / "shared/test-vectors/control_frames.json").read_text(encoding="utf-8"))
    by_name = {entry["name"]: entry for entry in vectors["valid"]}

    # 1. photos_list_request
    entry = by_name["photos_list_request"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["limit", "cursor"]
    req = parse_photos_list_request(msg["payload"])
    assert isinstance(req, PhotosListRequest)
    assert req == PhotosListRequest(limit=40, cursor="1733068000:42")
    rebuilt = build_photos_list_request(req.limit, req.cursor, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["limit", "cursor"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 2. photos_list_response
    entry = by_name["photos_list_response"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == [
        "permission_granted",
        "partial_access",
        "photos",
        "next_cursor",
        "has_more",
    ]
    assert list(msg["payload"]["photos"][0].keys()) == [
        "photo_id",
        "filename",
        "mime_type",
        "size_bytes",
        "width",
        "height",
        "date_taken_ms",
    ]
    resp = parse_photos_list_response(msg["payload"])
    assert isinstance(resp, PhotosListResponse)
    assert len(resp.photos) == 1
    assert isinstance(resp.photos[0], PhotoItem)
    assert resp.photos[0].filename == "旅行写真 2026.jpg"
    rebuilt = build_photos_list_response(
        permission_granted=resp.permission_granted,
        partial_access=resp.partial_access,
        photos=list(resp.photos),
        next_cursor=resp.next_cursor,
        has_more=resp.has_more,
        msg_id=msg["id"],
        ts=msg["ts"],
    )
    assert list(rebuilt["payload"].keys()) == [
        "permission_granted",
        "partial_access",
        "photos",
        "next_cursor",
        "has_more",
    ]
    assert list(rebuilt["payload"]["photos"][0].keys()) == [
        "photo_id",
        "filename",
        "mime_type",
        "size_bytes",
        "width",
        "height",
        "date_taken_ms",
    ]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 3. photo_thumbnail_request
    entry = by_name["photo_thumbnail_request"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["photo_ids", "max_dim"]
    treq = parse_photo_thumbnail_request(msg["payload"])
    assert isinstance(treq, PhotoThumbnailRequest)
    assert treq == PhotoThumbnailRequest(photo_ids=("42", "41"), max_dim=256)
    rebuilt = build_photo_thumbnail_request(list(treq.photo_ids), treq.max_dim, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["photo_ids", "max_dim"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 4. photo_thumbnail_response
    entry = by_name["photo_thumbnail_response"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["photo_id", "mime_type", "width", "height", "data_b64", "error"]
    tresp = parse_photo_thumbnail_response(msg["payload"])
    assert isinstance(tresp, PhotoThumbnailResponse)
    raw_jpeg = base64.b64decode(tresp.data_b64, validate=True)
    assert raw_jpeg.startswith(b"\xff\xd8\xff")
    rebuilt = build_photo_thumbnail_response(
        photo_id=tresp.photo_id,
        mime_type=tresp.mime_type,
        width=tresp.width,
        height=tresp.height,
        data_b64=tresp.data_b64,
        error=tresp.error,
        msg_id=msg["id"],
        ts=msg["ts"],
    )
    assert list(rebuilt["payload"].keys()) == ["photo_id", "mime_type", "width", "height", "data_b64", "error"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 5. photo_download_request
    entry = by_name["photo_download_request"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["transfer_id", "photo_id"]
    dreq = parse_photo_download_request(msg["payload"])
    assert isinstance(dreq, PhotoDownloadRequest)
    assert dreq == PhotoDownloadRequest(transfer_id="tx-photo-001", photo_id="42")
    rebuilt = build_photo_download_request(dreq.transfer_id, dreq.photo_id, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["transfer_id", "photo_id"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]

    # 6. photos_changed
    entry = by_name["photos_changed"]
    msg = entry["message"]
    assert list(msg["payload"].keys()) == ["reason"]
    changed = parse_photos_changed(msg["payload"])
    assert isinstance(changed, PhotosChangedNotice)
    assert changed == PhotosChangedNotice(reason="media_store_changed")
    rebuilt = build_photos_changed(changed.reason, msg_id=msg["id"], ts=msg["ts"])
    assert list(rebuilt["payload"].keys()) == ["reason"]
    assert encode_frame(rebuilt).hex() == entry["frame_hex"]


def test_is_valid_photo_cursor():
    assert is_valid_photo_cursor("0:0") is True
    assert is_valid_photo_cursor("1733068000:42") is True
    for bad in ("", "-1:5", "1:-5", "1:", ":1", "1:2:3", "1:2\n", " 1:2", "1:2 ", "a:b", "١:٢"):
        assert is_valid_photo_cursor(bad) is False, f"Expected invalid cursor: {bad!r}"


def test_phase2_plan3_validation_bounds_and_rejections():
    # photos_list_request valid boundaries
    assert parse_photos_list_request({"limit": 1, "cursor": ""}).limit == 1
    assert parse_photos_list_request({"limit": 100, "cursor": "0:0"}).limit == 100
    for bad_req in (
        {"limit": 0, "cursor": ""},
        {"limit": -1, "cursor": ""},
        {"limit": 101, "cursor": ""},
        {"limit": True, "cursor": ""},
        {"limit": 10.5, "cursor": ""},
        {"limit": "10", "cursor": ""},
        {"limit": 10, "cursor": "bad"},
        {"limit": 10, "cursor": "1:2\n"},
        {"limit": 10, "cursor": 123},
    ):
        _expect_protocol_error(lambda r=bad_req: parse_photos_list_request(r), f"list req {bad_req}")
    _expect_protocol_error(lambda: build_photos_list_request(0, ""), "build list limit 0")
    _expect_protocol_error(lambda: build_photos_list_request(101, ""), "build list limit 101")
    _expect_protocol_error(lambda: build_photos_list_request(10, "bad"), "build list bad cursor")

    # photos_list_response
    good_item = {
        "photo_id": "1",
        "filename": "a.jpg",
        "mime_type": "image/jpeg",
        "size_bytes": 0,
        "width": 0,
        "height": 0,
        "date_taken_ms": 0,
    }
    good_resp = {
        "permission_granted": True,
        "partial_access": False,
        "photos": [good_item],
        "next_cursor": "",
        "has_more": False,
    }
    assert parse_photos_list_response(good_resp).next_cursor == ""
    photos_100 = [{**good_item, "photo_id": str(i)} for i in range(1, PHOTOS_LIST_LIMIT_MAX + 1)]
    assert len(parse_photos_list_response({**good_resp, "photos": photos_100}).photos) == PHOTOS_LIST_LIMIT_MAX
    photos_101 = photos_100 + [{**good_item, "photo_id": "101"}]
    _expect_protocol_error(
        lambda: parse_photos_list_response({**good_resp, "photos": photos_101}),
        "photos_list_response 101 items",
    )
    _expect_protocol_error(
        lambda: build_photos_list_response(
            permission_granted=True,
            partial_access=False,
            photos=[PhotoItem(**item) for item in photos_101],
            next_cursor="",
            has_more=False,
        ),
        "build photos_list_response 101 items",
    )
    _expect_protocol_error(
        lambda: parse_photos_list_response({**good_resp, "permission_granted": 1}),
        "non-bool permission_granted",
    )
    _expect_protocol_error(
        lambda: parse_photos_list_response({**good_resp, "partial_access": "false"}),
        "non-bool partial_access",
    )
    _expect_protocol_error(
        lambda: parse_photos_list_response({**good_resp, "has_more": 0}),
        "non-bool has_more",
    )
    _expect_protocol_error(
        lambda: parse_photos_list_response({**good_resp, "photos": "nope"}),
        "non-list photos",
    )
    _expect_protocol_error(
        lambda: parse_photos_list_response({**good_resp, "next_cursor": "-1:0"}),
        "invalid next_cursor",
    )
    for field_name in ("size_bytes", "width", "height", "date_taken_ms"):
        _expect_protocol_error(
            lambda f=field_name: parse_photos_list_response({**good_resp, "photos": [{**good_item, f: -1}]}),
            f"negative {field_name}",
        )
        _expect_protocol_error(
            lambda f=field_name: parse_photos_list_response({**good_resp, "photos": [{**good_item, f: True}]}),
            f"bool {field_name}",
        )
    _expect_protocol_error(
        lambda: parse_photos_list_response({**good_resp, "photos": [{**good_item, "photo_id": "   "}]}),
        "blank photo_id",
    )

    # photo_thumbnail_request
    ids_20 = [str(i) for i in range(1, PHOTO_THUMB_MAX_IDS + 1)]
    assert parse_photo_thumbnail_request({"photo_ids": ids_20, "max_dim": 96}).max_dim == 96
    assert parse_photo_thumbnail_request({"photo_ids": ["1"], "max_dim": 512}).max_dim == 512
    for bad_treq in (
        {"photo_ids": [], "max_dim": 256},
        {"photo_ids": ids_20 + ["21"], "max_dim": 256},
        {"photo_ids": ["   "], "max_dim": 256},
        {"photo_ids": [123], "max_dim": 256},
        {"photo_ids": "1", "max_dim": 256},
        {"photo_ids": ["1"], "max_dim": 95},
        {"photo_ids": ["1"], "max_dim": 513},
        {"photo_ids": ["1"], "max_dim": True},
    ):
        _expect_protocol_error(lambda r=bad_treq: parse_photo_thumbnail_request(r), f"thumb req {bad_treq}")
    _expect_protocol_error(lambda: build_photo_thumbnail_request([], 256), "build thumb empty ids")
    _expect_protocol_error(lambda: build_photo_thumbnail_request(ids_20 + ["21"], 256), "build thumb 21 ids")
    _expect_protocol_error(lambda: build_photo_thumbnail_request(["1"], 95), "build thumb dim 95")

    # photo_thumbnail_response
    exact_b64 = base64.b64encode(b"x" * PHOTO_THUMB_MAX_BYTES).decode("ascii")
    over_b64 = base64.b64encode(b"x" * (PHOTO_THUMB_MAX_BYTES + 1)).decode("ascii")
    base_tresp = {
        "photo_id": "42",
        "mime_type": "image/jpeg",
        "width": 256,
        "height": 192,
        "data_b64": exact_b64,
        "error": "",
    }
    assert parse_photo_thumbnail_response(base_tresp).photo_id == "42"
    for err in ("not_found", "permission_denied", "decode_error"):
        assert parse_photo_thumbnail_response({**base_tresp, "mime_type": "", "width": 0, "height": 0, "data_b64": "", "error": err}).error == err
    for label, bad_tresp in (
        ("blank photo_id", {**base_tresp, "photo_id": ""}),
        ("negative width", {**base_tresp, "width": -1}),
        ("negative height", {**base_tresp, "height": -1}),
        ("bool width", {**base_tresp, "width": True}),
        ("over max bytes", {**base_tresp, "data_b64": over_b64}),
        ("over max b64 chars pre-decode", {**base_tresp, "data_b64": "A" * (((PHOTO_THUMB_MAX_BYTES + 2) // 3) * 4 + 4)}),
        ("invalid base64", {**base_tresp, "data_b64": "not!base64"}),
        ("newline base64", {**base_tresp, "data_b64": "YWJj\n"}),
        ("invalid error enum", {**base_tresp, "error": "timeout", "data_b64": ""}),
        ("error with non-empty data", {**base_tresp, "error": "not_found", "data_b64": "YWJj"}),
    ):
        _expect_protocol_error(lambda r=bad_tresp: parse_photo_thumbnail_response(r), f"thumb resp {label}")
    _expect_protocol_error(
        lambda: build_photo_thumbnail_response("42", "image/jpeg", 1, 1, over_b64, ""),
        "build thumb over max bytes",
    )
    _expect_protocol_error(
        lambda: build_photo_thumbnail_response("42", "", 0, 0, "YWJj", "not_found"),
        "build thumb error with non-empty data",
    )

    # photo_download_request
    for bad_dreq in (
        {"transfer_id": "", "photo_id": "42"},
        {"transfer_id": "bad id", "photo_id": "42"},
        {"transfer_id": "a/b", "photo_id": "42"},
        {"transfer_id": "..", "photo_id": "42"},
        {"transfer_id": "a" * 129, "photo_id": "42"},
        {"transfer_id": "tx-1", "photo_id": "  "},
    ):
        _expect_protocol_error(lambda r=bad_dreq: parse_photo_download_request(r), f"dl req {bad_dreq}")
    _expect_protocol_error(lambda: build_photo_download_request("bad id", "42"), "build dl bad transfer_id")
    _expect_protocol_error(lambda: build_photo_download_request("tx-1", ""), "build dl blank photo_id")

    # photos_changed
    assert parse_photos_changed({"reason": "permission_changed"}).reason == "permission_changed"
    _expect_protocol_error(lambda: parse_photos_changed({"reason": "deleted"}), "bad changed reason")
    _expect_protocol_error(lambda: build_photos_changed("other"), "build bad changed reason")
