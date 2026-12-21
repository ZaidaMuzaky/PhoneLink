"""Tests for pure H.264 stream gate, decoder selection, and GStreamer VideoPipeline."""

from __future__ import annotations

from phonelink.media import H264StreamGate, VideoPipeline, select_h264_decoder_name
from phonelink.protocol.media_framing import (
    MEDIA_FLAG_CONFIG,
    MEDIA_FLAG_KEYFRAME,
    MediaPacket,
)

SPS_PPS = b"\x00\x00\x00\x01\x67\x42\x00\x1f\x00\x00\x00\x01\x68\xce\x3c\x80"
IDR = b"\x00\x00\x00\x01\x65\x88\x84\x00"
DELTA = b"\x00\x00\x00\x01\x41\x9a\x22\x11"
COMBINED_CONFIG_IDR = SPS_PPS + IDR


def test_h264_stream_gate_drops_delta_until_config_and_idr():
    gate = H264StreamGate()

    # Delta before config or IDR -> dropped
    assert gate.prepare_buffers(MediaPacket(flags=0, pts_us=100, data=DELTA)) == []
    # IDR before config -> dropped
    assert gate.prepare_buffers(MediaPacket(flags=MEDIA_FLAG_KEYFRAME, pts_us=200, data=IDR)) == []
    # Pure config -> cached, nothing emitted until IDR arrives
    assert gate.prepare_buffers(MediaPacket(flags=MEDIA_FLAG_CONFIG, pts_us=300, data=SPS_PPS)) == []
    # Delta after config but before IDR -> still dropped
    assert gate.prepare_buffers(MediaPacket(flags=0, pts_us=400, data=DELTA)) == []

    # First IDR after config -> emits [config, idr]
    assert gate.prepare_buffers(MediaPacket(flags=MEDIA_FLAG_KEYFRAME, pts_us=500, data=IDR)) == [
        (SPS_PPS, 500, False),
        (IDR, 500, True),
    ]
    # Subsequent delta -> emitted cleanly
    assert gate.prepare_buffers(MediaPacket(flags=0, pts_us=600, data=DELTA)) == [
        (DELTA, 600, False),
    ]
    # Subsequent IDR without new config -> emitted without duplicating cached config
    assert gate.prepare_buffers(MediaPacket(flags=MEDIA_FLAG_KEYFRAME, pts_us=700, data=IDR)) == [
        (IDR, 700, True),
    ]


def test_h264_stream_gate_handles_combined_config_and_keyframe_flag():
    gate = H264StreamGate()

    assert gate.prepare_buffers(
        MediaPacket(flags=MEDIA_FLAG_CONFIG | MEDIA_FLAG_KEYFRAME, pts_us=1000, data=COMBINED_CONFIG_IDR)
    ) == [(COMBINED_CONFIG_IDR, 1000, True)]

    assert gate.prepare_buffers(MediaPacket(flags=0, pts_us=1033, data=DELTA)) == [
        (DELTA, 1033, False),
    ]


def test_h264_stream_gate_reset_clears_state_and_requires_new_config_and_idr():
    gate = H264StreamGate()
    assert gate.prepare_buffers(MediaPacket(flags=MEDIA_FLAG_CONFIG, pts_us=100, data=SPS_PPS)) == []
    assert gate.prepare_buffers(MediaPacket(flags=MEDIA_FLAG_KEYFRAME, pts_us=200, data=IDR)) == [
        (SPS_PPS, 200, False),
        (IDR, 200, True),
    ]

    gate.reset()

    # Delta and IDR without fresh config must be dropped after reset
    assert gate.prepare_buffers(MediaPacket(flags=0, pts_us=300, data=DELTA)) == []
    assert gate.prepare_buffers(MediaPacket(flags=MEDIA_FLAG_KEYFRAME, pts_us=400, data=IDR)) == []

    # Fresh config + IDR works again
    new_config = b"\x00\x00\x00\x01\x67\x42\x00\x20"
    assert gate.prepare_buffers(MediaPacket(flags=MEDIA_FLAG_CONFIG, pts_us=500, data=new_config)) == []
    assert gate.prepare_buffers(MediaPacket(flags=MEDIA_FLAG_KEYFRAME, pts_us=600, data=IDR)) == [
        (new_config, 600, False),
        (IDR, 600, True),
    ]


def test_select_h264_decoder_name_priority_order():
    assert select_h264_decoder_name(lambda name: name in {"vah264dec", "openh264dec", "avdec_h264", "decodebin"}) == "vah264dec"
    assert select_h264_decoder_name(lambda name: name in {"openh264dec", "avdec_h264", "decodebin"}) == "openh264dec"
    assert select_h264_decoder_name(lambda name: name in {"avdec_h264", "decodebin"}) == "avdec_h264"
    assert select_h264_decoder_name(lambda name: name == "decodebin") == "decodebin"
    assert select_h264_decoder_name(lambda _name: False) is None


def test_video_pipeline_on_bus_error_ignores_stale_or_stopped_bus():
    errors: list[str] = []
    need_keyframes: list[bool] = []
    pipeline = VideoPipeline(
        use_fakesink=True,
        on_error=errors.append,
        on_need_keyframe=lambda: need_keyframes.append(True),
    )

    class _FakeErr:
        message = "boom"

    class _FakeMessage:
        def parse_error(self):
            return _FakeErr(), "debug"

    current_bus = object()
    stale_bus = object()
    msg = _FakeMessage()

    # Stopped pipeline must ignore bus errors even on matching bus reference
    pipeline._running = False
    pipeline._bus = current_bus
    pipeline._on_bus_error(current_bus, msg)
    assert errors == []
    assert need_keyframes == []

    # Running pipeline must ignore bus errors from a stale/replaced bus
    pipeline._running = True
    pipeline._bus = current_bus
    pipeline._on_bus_error(stale_bus, msg)
    assert errors == []
    assert need_keyframes == []

    # Current bus while running still reports the error
    pipeline._on_bus_error(current_bus, msg)
    assert errors == ["boom (debug)"]
    assert need_keyframes == []


def test_video_pipeline_fakesink_smoke_when_gst_available():
    try:
        import gi  # type: ignore

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst  # type: ignore

        Gst.init(None)
    except Exception:
        return

    pipeline = VideoPipeline(use_fakesink=True)
    assert not pipeline.is_running
    assert pipeline.paintable is None
    pipeline.start()
    try:
        assert pipeline.is_running
        assert pipeline.push_packet(MediaPacket(flags=0, pts_us=0, data=DELTA)) is False
        assert pipeline.push_packet(MediaPacket(flags=MEDIA_FLAG_CONFIG, pts_us=1000, data=SPS_PPS)) is False
        assert pipeline.push_packet(MediaPacket(flags=MEDIA_FLAG_KEYFRAME, pts_us=2000, data=IDR)) is True
        pipeline.reset()
        assert pipeline.push_packet(MediaPacket(flags=0, pts_us=3000, data=DELTA)) is False
    finally:
        pipeline.stop()
    assert not pipeline.is_running
