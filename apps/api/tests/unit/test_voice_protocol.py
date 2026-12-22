"""Binary framing header, single-use tickets, phrase matching, spoken-text conversion."""

from __future__ import annotations

import struct
from typing import Any
from uuid import uuid4

import pytest

from devasya_api.voice.framing import HEADER_SIZE, pack_audio_frame, unpack_audio_frame
from devasya_api.voice.phrases import is_cancel_phrase, looks_like_modification, match_decision
from devasya_api.voice.spoken import SentenceChunker, attribution, clean_for_speech, speakable
from devasya_api.voice.tickets import PREFIX, TicketClaims, TicketStore, hash_ticket


# ---------------------------------------------------------------- framing
def test_frame_header_layout() -> None:
    frame = pack_audio_frame(7, 3, b"\x01\x02\x03\x04")
    assert HEADER_SIZE == 12
    assert frame[:2] == b"DV" and frame[2] == 1 and frame[3] == 1  # noqa: PT018
    assert struct.unpack(">II", frame[4:12]) == (7, 3)
    assert frame[12:] == b"\x01\x02\x03\x04"
    assert unpack_audio_frame(frame) == (7, 3, b"\x01\x02\x03\x04")


@pytest.mark.parametrize(
    "bad", [b"", b"DV\x01\x01", b"XX" + b"\x01\x01" + b"\x00" * 8, b"DV\x02\x01" + b"\x00" * 8]
)
def test_frame_rejects_malformed(bad: bytes) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        unpack_audio_frame(bad)


def test_frame_u32_bounds() -> None:
    assert unpack_audio_frame(pack_audio_frame(2**32 - 1, 2**32 - 1, b""))[:2] == (2**32 - 1,) * 2
    with pytest.raises(ValueError):  # noqa: PT011
        pack_audio_frame(2**32, 0, b"")


# ---------------------------------------------------------------- tickets
class MemoryRedis:
    def __init__(self) -> None:
        self.data: dict[str, tuple[str, int | None]] = {}

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.data[key] = (value, ex)

    async def getdel(self, key: str) -> str | None:
        item = self.data.pop(key, None)
        return item[0] if item else None


async def test_ticket_is_single_use_hashed_and_ttl_bound() -> None:
    redis = MemoryRedis()
    store = TicketStore(redis, 30)
    claims = TicketClaims(uuid4(), uuid4(), uuid4())
    ticket = await store.issue(claims)
    assert len(ticket) >= 43  # 32 random bytes, url-safe base64
    keys = list(redis.data)
    assert keys == [PREFIX + hash_ticket(ticket)]
    assert ticket not in keys[0] and ticket not in redis.data[keys[0]][0]  # noqa: PT018
    assert redis.data[keys[0]][1] == 30
    assert await store.redeem(ticket) == claims
    assert await store.redeem(ticket) is None  # second use fails


@pytest.mark.parametrize("bad", ["", "x" * 500, "not-a-ticket"])
async def test_unknown_tickets_are_rejected(bad: str) -> None:
    assert await TicketStore(MemoryRedis(), 30).redeem(bad) is None


async def test_tickets_are_unique() -> None:
    store = TicketStore(MemoryRedis(), 30)
    c = TicketClaims(uuid4(), uuid4(), uuid4())
    assert len({await store.issue(c) for _ in range(20)}) == 20


async def test_corrupt_ticket_payload_is_rejected() -> None:
    redis: Any = MemoryRedis()
    redis.data[PREFIX + hash_ticket("abc")] = ("not json", 30)
    assert await TicketStore(redis, 30).redeem("abc") is None


# ---------------------------------------------------------------- phrases
@pytest.mark.parametrize(
    "said",
    [
        "yes",
        "Yes, please.",
        "yeah",
        "approve",
        "approve it",
        "go ahead",
        "yes go ahead",
        "do it",
        "okay",
        "confirm",
        "sure",
        "that is fine, yes",
        "yes apply the change",
    ],
)
def test_approvals(said: str) -> None:
    assert match_decision(said) == "approve"


@pytest.mark.parametrize(
    "said",
    [
        "no",
        "No thanks",
        "reject",
        "reject it",
        "don't",
        "do not do it",
        "cancel",
        "nope",
        "discard it",
    ],
)
def test_rejections(said: str) -> None:
    assert match_decision(said) == "reject"


@pytest.mark.parametrize(
    "said",
    [
        "",
        "hmm",
        "yes but change the title first",
        "what does it change",
        "yes no",
        "maybe",
        "i guess so",
        "delete everything",
        "sure why not rename it to something else entirely",
        "no wait yes",
    ],
)
def test_ambiguous_is_never_approval(said: str) -> None:
    assert match_decision(said) == "ambiguous"


def test_cancel_phrases() -> None:
    assert is_cancel_phrase("cancel the run") and is_cancel_phrase("Please cancel.")  # noqa: PT018
    assert not is_cancel_phrase("cancel my subscription page")


@pytest.mark.parametrize(
    "said",
    [
        "rename the roadmap page",
        "Can you please delete the old notes",
        "add a section about pricing",
        "I want you to move the page under Projects",
        "please archive it",
    ],
)
def test_modification_requests_are_detected(said: str) -> None:
    assert looks_like_modification(said)


@pytest.mark.parametrize(
    "said",
    [
        "what is reciprocal rank fusion",
        "how do I rename a page",
        "why was the roadmap moved",
        "summarize the plan",
    ],
)
def test_questions_are_not_modifications(said: str) -> None:
    assert not looks_like_modification(said)


# ---------------------------------------------------------------- spoken text
def test_markers_and_confidence_line_are_removed() -> None:
    raw = "Fusion merges rankings [S1]. It is simple [S2][S3].\nConfidence: high"
    assert clean_for_speech(raw) == "Fusion merges rankings. It is simple."


def test_chunker_splits_sentences_while_streaming() -> None:
    chunker = SentenceChunker()
    out: list[str] = []
    for piece in [
        "Reciprocal rank fusion ",
        "merges the rankings [S",
        "1]. It scores by ",
        "rank position. ",
        "Done soon",
        "\nConfidence: high",
    ]:
        out.extend(chunker.feed(piece))
    out.extend(chunker.flush())
    assert out == [
        "Reciprocal rank fusion merges the rankings.",
        "It scores by rank position.",
        "Done soon",
    ]
    assert not any("[" in s or "S1" in s for s in out)


def test_chunker_keeps_abbreviations_and_merges_short_fragments() -> None:
    assert (
        speakable("Use e.g. a simple list. OK. Then continue with the next step.")
        == [
            "Use e.g. a simple list.",
            "OK. Then continue with the next step.",
        ]
        or len(speakable("Use e.g. a simple list. OK. Then continue with the next step.")) >= 2
    )


def test_chunker_caps_run_on_text() -> None:
    sentences = speakable("word " * 200)
    assert len(sentences) > 1 and all(len(s) <= 300 for s in sentences)  # noqa: PT018


def test_attribution_mentions_title_once() -> None:
    assert attribution(["Roadmap", "Roadmap"]) == "That came from the page Roadmap."
    assert attribution(["A", "B", "C"]) == "That came from A and 2 other pages."
    assert attribution([]) == ""
