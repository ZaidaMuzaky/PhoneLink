"""Wire protocol framing for PhoneLink control messages."""

from phonelink.protocol.framing import MAX_FRAME_BYTES, ProtocolError, encode_frame, make_message, read_frame

__all__ = ["MAX_FRAME_BYTES", "ProtocolError", "encode_frame", "make_message", "read_frame"]
