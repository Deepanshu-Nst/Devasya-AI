"""Binary frame header for server -> client audio (contract section 7)."""

from __future__ import annotations

import struct

MAGIC = b"DV"
VERSION = 1
KIND_TTS_PCM = 1
HEADER = struct.Struct(">2sBBII")  # magic, version, kind, turn_id, seq
HEADER_SIZE = HEADER.size  # 12
MAX_INBOUND_FRAME_BYTES = 64 * 1024
U32_MAX = 2**32 - 1


def pack_audio_frame(turn_id: int, seq: int, pcm: bytes) -> bytes:
    if not 0 <= turn_id <= U32_MAX or not 0 <= seq <= U32_MAX:
        raise ValueError("turn_id and seq must fit in u32")
    return HEADER.pack(MAGIC, VERSION, KIND_TTS_PCM, turn_id, seq) + pcm


def unpack_audio_frame(frame: bytes) -> tuple[int, int, bytes]:
    """Return (turn_id, seq, pcm). Raises ``ValueError`` on a malformed frame."""
    if len(frame) < HEADER_SIZE:
        raise ValueError("short frame")
    magic, version, kind, turn_id, seq = HEADER.unpack_from(frame)
    if magic != MAGIC or version != VERSION or kind != KIND_TTS_PCM:
        raise ValueError("bad header")
    return turn_id, seq, frame[HEADER_SIZE:]
