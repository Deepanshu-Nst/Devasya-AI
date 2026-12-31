"""Provider protocols for voice (contract section 7; docs/architecture/speech-providers.md)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

PartialCallback = Callable[[str], Awaitable[None]]


class ProviderError(Exception):
    """A provider failed at runtime. The message never contains audio or transcript text."""

    def __init__(self, code: str = "provider_failed", *, retryable: bool = True) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class ProviderStatus:
    """Availability of a provider on this machine. ``missing`` names extras/files, no secrets."""

    available: bool
    provider: str
    missing: list[str] = field(default_factory=list)
    is_fake: bool = False


class StreamingASR(Protocol):
    """One recognizer per session; one utterance at a time."""

    streaming_partials: bool

    async def start_utterance(self, utterance_id: str, on_partial: PartialCallback) -> None: ...

    async def push(self, pcm: bytes) -> None:
        """Append PCM16LE mono 16 kHz audio of the current utterance."""

    async def finalize(self) -> str:
        """End the utterance and return the final transcript (may be empty)."""

    async def cancel(self) -> None:
        """Abandon the current utterance; no further partials are delivered."""

    async def close(self) -> None: ...


class ASRProvider(Protocol):
    name: str
    model: str
    streaming_partials: bool

    def status(self) -> ProviderStatus: ...

    def create_stream(self) -> StreamingASR: ...

    async def warm(self) -> None: ...


class TTSProvider(Protocol):
    name: str
    sample_rate: int

    def status(self) -> ProviderStatus: ...

    def voices(self) -> list[str]: ...

    def stream(self, text: str, voice: str | None = None) -> AsyncIterator[bytes]:
        """Yield PCM16LE mono chunks at ``sample_rate``. Cancel by cancelling the consumer
        task or closing the iterator; no audio is produced afterwards."""
        ...

    async def warm(self) -> None: ...


class VADStream(Protocol):
    """Per-session speech detector over fixed windows of float32 samples at 16 kHz."""

    window_samples: int

    def probability(self, window: bytes) -> float:
        """Speech probability for exactly ``window_samples`` PCM16LE samples."""
        ...

    def reset(self) -> None: ...


class VADProvider(Protocol):
    name: str

    def status(self) -> ProviderStatus: ...

    def create_stream(self) -> VADStream: ...
