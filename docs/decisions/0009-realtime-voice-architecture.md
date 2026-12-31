# 0009 Real-time voice architecture

Status: accepted (M5)

## Decision

Voice runs inside the API process over one WebSocket per session, with server-side VAD and
streaming ASR/TTS behind provider protocols. Ask turns reuse the M3 pipeline unchanged; Delegate
turns create durable agent runs and follow them from the session.

## Why

- One process and one auth model (ticket from an authenticated POST, tenant RLS for every
  database access) instead of a separate media server.
- Server-side VAD and endpointing give consistent behaviour across browsers and make barge-in
  testable without a client.
- Protocols keep local models (faster-whisper, Kokoro, Silero) and hosted OpenAI-compatible
  APIs interchangeable; fakes exist only as labelled test doubles.

## Choices and trade-offs

- Single-use hashed ticket sent in the first WebSocket message, not a query-string token:
  tokens never appear in URLs or access logs.
- Audio is bounded at every stage (queue of 256 frames, endpointer limits, utterance cap);
  overflow drops frames and reports `audio_overflow` instead of growing memory.
- TTS is paced to real time with a 0.6 s lead so barge-in finds the turn still speaking.
- Attribution of the source page is spoken after the answer (titles are only known at the end of
  the Ask pipeline), trading the "According to X," prefix for first-audio latency.
- `metadata.source="voice"` is written by a follow-up UPDATE, so `ask/` stays unchanged.
- Spoken approval uses a deterministic phrase matcher and a single-use confirmation id bound to
  the presented changeset; ambiguity re-asks.
- Local inference shares a two-thread pool; throughput of concurrent sessions on one machine is
  limited by CPU (not load-tested beyond the integration tests).
- kokoro-onnx depends on espeak-ng (GPL-3.0): local TTS is for development and self-hosted use.

## Consequences

Horizontal scaling needs sticky WebSockets, which a plain load balancer provides. Session slots
and tickets live in Redis, so any API instance can accept a ticket created by another.
