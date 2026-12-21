"""Pure H.264 stream gate, decoder selection, and GStreamer VideoPipeline."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from phonelink.protocol.media_framing import (
    MEDIA_FLAG_CONFIG,
    MEDIA_FLAG_KEYFRAME,
    MediaPacket,
)

logger = logging.getLogger(__name__)

_DECODER_PRIORITY = ("vah264dec", "openh264dec", "avdec_h264", "decodebin")


def select_h264_decoder_name(find_factory: Callable[[str], object]) -> str | None:
    """Return the highest-priority available H.264 GStreamer decoder factory name."""
    for name in _DECODER_PRIORITY:
        if bool(find_factory(name)):
            return name
    return None


class H264StreamGate:
    """Gate H.264 Annex-B packets so decoders only see frames starting at config + IDR.

    Pure-Python helper with no ``gi`` dependency.
    """

    def __init__(self) -> None:
        self._sps_pps: bytes | None = None
        self._awaiting_keyframe: bool = True
        self._config_pending_for_idr: bool = False

    def prepare_buffers(self, packet: MediaPacket) -> list[tuple[bytes, int, bool]]:
        """Return ``[(data, pts_us, is_keyframe), ...]`` ready to push to ``appsrc``.

        Pure ``MEDIA_FLAG_CONFIG`` packets are cached and held until an IDR arrives so
        downstream decoders always receive ``[config, idr]`` together after start or reset.
        Packets carrying both ``MEDIA_FLAG_CONFIG`` and ``MEDIA_FLAG_KEYFRAME`` update the
        cache and emit once without duplicating the config bytes.
        """
        is_config = bool(packet.flags & MEDIA_FLAG_CONFIG)
        is_keyframe = bool(packet.flags & MEDIA_FLAG_KEYFRAME)

        if is_config and is_keyframe:
            self._sps_pps = packet.data
            self._awaiting_keyframe = False
            self._config_pending_for_idr = False
            return [(packet.data, packet.pts_us, True)]

        if is_config:
            self._sps_pps = packet.data
            self._config_pending_for_idr = True
            return []

        if is_keyframe:
            if self._sps_pps is None:
                return []
            self._awaiting_keyframe = False
            if self._config_pending_for_idr:
                self._config_pending_for_idr = False
                return [
                    (self._sps_pps, packet.pts_us, False),
                    (packet.data, packet.pts_us, True),
                ]
            return [(packet.data, packet.pts_us, True)]

        if self._awaiting_keyframe or self._sps_pps is None:
            return []
        return [(packet.data, packet.pts_us, False)]

    def reset(self) -> None:
        """Clear cached SPS/PPS and return to waiting for fresh config + IDR."""
        self._sps_pps = None
        self._awaiting_keyframe = True
        self._config_pending_for_idr = False


class VideoPipeline:
    """Thread-safe GStreamer H.264 decode pipeline feeding a GTK4 paintable (or fakesink).

    ``gi`` / ``Gst 1.0`` is imported lazily inside ``start()`` so the module can be
    imported cleanly in headless or pure-stdlib environments.
    """

    def __init__(
        self,
        *,
        use_fakesink: bool = False,
        on_error: Callable[[str], None] | None = None,
        on_need_keyframe: Callable[[], None] | None = None,
    ) -> None:
        self._use_fakesink = use_fakesink
        self._on_error = on_error
        self._on_need_keyframe = on_need_keyframe

        self._lock = threading.Lock()
        self._gate = H264StreamGate()
        self._gst = None
        self._pipeline = None
        self._appsrc = None
        self._sink = None
        self._bus = None
        self._bus_watch_id = None
        self._decoder_name: str | None = None
        self._running = False
        self._fallback_attempted = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def paintable(self):
        with self._lock:
            if self._use_fakesink or self._sink is None:
                return None
            return self._sink.get_property("paintable")

    def _build_pipeline_locked(self, gst_mod, decoder_name: str | None) -> None:
        decoder = decoder_name or select_h264_decoder_name(gst_mod.ElementFactory.find)
        if decoder is None:
            raise RuntimeError("No supported H.264 GStreamer decoder found")

        sink_desc = (
            "fakesink name=sink sync=false"
            if self._use_fakesink
            else "gtk4paintablesink name=sink sync=false"
        )
        description = (
            "appsrc name=src is-live=true format=time do-timestamp=false stream-type=stream "
            f"! h264parse config-interval=-1 ! {decoder} ! videoconvert ! {sink_desc}"
        )
        pipeline = gst_mod.parse_launch(description)
        appsrc = pipeline.get_by_name("src")
        sink = pipeline.get_by_name("sink")
        if appsrc is None or sink is None:
            pipeline.set_state(gst_mod.State.NULL)
            raise RuntimeError("Failed to locate appsrc or sink in GStreamer pipeline")

        caps = gst_mod.Caps.from_string("video/x-h264,stream-format=byte-stream,alignment=au")
        appsrc.set_property("caps", caps)

        bus = pipeline.get_bus()
        watch_id = None
        if bus is not None:
            bus.add_signal_watch()
            watch_id = bus.connect("message::error", self._on_bus_error)

        self._gst = gst_mod
        self._pipeline = pipeline
        self._appsrc = appsrc
        self._sink = sink
        self._bus = bus
        self._bus_watch_id = watch_id
        self._decoder_name = decoder

        ret = pipeline.set_state(gst_mod.State.PLAYING)
        if ret == gst_mod.StateChangeReturn.FAILURE:
            self._teardown_locked()
            raise RuntimeError(f"Failed to start GStreamer pipeline with decoder {decoder}")

        self._running = True

    def _teardown_locked(self) -> None:
        bus = self._bus
        watch_id = self._bus_watch_id
        if bus is not None:
            if watch_id is not None:
                bus.disconnect(watch_id)
            bus.remove_signal_watch()

        pipeline = self._pipeline
        if pipeline is not None and self._gst is not None:
            pipeline.set_state(self._gst.State.NULL)

        self._bus = None
        self._bus_watch_id = None
        self._pipeline = None
        self._appsrc = None
        self._sink = None
        self._decoder_name = None
        self._running = False
        self._gate.reset()

    def _on_bus_error(self, bus, message) -> None:
        err, debug = message.parse_error()
        detail = f"{err.message} ({debug})" if debug else err.message
        need_keyframe = False
        error_to_report: str | None = None

        with self._lock:
            if not self._running or bus is not self._bus:
                return
            gst_mod = self._gst
            can_fallback = (
                gst_mod is not None
                and self._decoder_name == "vah264dec"
                and not self._fallback_attempted
                and bool(gst_mod.ElementFactory.find("openh264dec"))
            )
            if can_fallback:
                logger.warning("Hardware decoder vah264dec failed (%s); falling back to openh264dec", detail)
                self._fallback_attempted = True
                self._teardown_locked()
                try:
                    self._build_pipeline_locked(gst_mod, "openh264dec")
                    need_keyframe = True
                except Exception as exc:  # pragma: no cover - hardware-dependent fallback path
                    error_to_report = str(exc)
            else:
                logger.error("GStreamer VideoPipeline error: %s", detail)
                error_to_report = detail

        if need_keyframe and self._on_need_keyframe is not None:
            self._on_need_keyframe()
        if error_to_report is not None and self._on_error is not None:
            self._on_error(error_to_report)

    def start(self, *, decoder_name: str | None = None) -> None:
        """Initialize GStreamer lazily and start the H.264 decode pipeline."""
        import gi  # type: ignore[import-not-found]

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst  # type: ignore[import-not-found]

        if not Gst.is_initialized():
            Gst.init(None)

        with self._lock:
            if self._running:
                return
            self._fallback_attempted = False
            self._gate.reset()
            self._build_pipeline_locked(Gst, decoder_name)

    def push_packet(self, packet: MediaPacket) -> bool:
        """Gate and push a media packet into ``appsrc``. Safe to call from any thread."""
        with self._lock:
            if not self._running or self._appsrc is None or self._gst is None:
                return False

            buffers = self._gate.prepare_buffers(packet)
            if not buffers:
                return False

            gst_mod = self._gst
            appsrc = self._appsrc
            for data, pts_us, is_keyframe in buffers:
                buf = gst_mod.Buffer.new_wrapped(data)
                buf.pts = int(pts_us) * 1000
                buf.dts = gst_mod.CLOCK_TIME_NONE
                if not is_keyframe:
                    buf.set_flags(gst_mod.BufferFlags.DELTA_UNIT)
                ret = appsrc.emit("push-buffer", buf)
                if ret != gst_mod.FlowReturn.OK:
                    logger.debug("appsrc push-buffer returned %s", ret)
                    return False
            return True

    def reset(self) -> None:
        """Reset stream gating state so decoding resumes on the next config + IDR."""
        with self._lock:
            self._gate.reset()

    def stop(self) -> None:
        """Stop the pipeline, release GStreamer resources, and reset the gate."""
        with self._lock:
            self._teardown_locked()
