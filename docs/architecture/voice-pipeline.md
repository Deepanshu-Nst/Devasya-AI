# Voice pipeline (M5)

Wire contract: [m4-m5-integration-contract.md](m4-m5-integration-contract.md) section 7.
Code: `apps/api/src/devasya_api/voice/`, route `api/v1/voice.py`, local models in `ml/src/devasya_ml/speech/`.

```
mic 16 kHz PCM16 --WS binary--> bounded queue (256 frames) --> Endpointer(VAD) --speech only--> StreamingASR
                                                                                   | partials / final
 client <--text JSON-- VoiceRuntime (state machine: idle > listening > thinking > speaking)
 client <--binary "DV" frames-- TTS <-- sentence chunker <-- run_ask(stream=True)  (ASK)
                                                         \-- agent run follower      (DELEGATE)
```

## Session lifecycle

1. `POST /workspaces/{ws}/voice/sessions` checks membership (and conversation ownership), the
   per-minute rate limit (`VOICE_RATE_LIMIT_PER_MINUTE`), then claims a slot in Redis
   (per user `VOICE_MAX_SESSIONS_PER_USER`, global `VOICE_MAX_SESSIONS`; one Lua script, slots
   expire on their own so a crash never leaks one), inserts the `voice_sessions` row and issues a
   ticket: 32 random bytes, only the SHA-256 is stored (`devasya:voice:ticket:<hash>`, TTL
   `VOICE_TICKET_TTL_SECONDS`), redeemed with `GETDEL` so it is single use.
2. `GET /api/v1/voice/ws`: Origin must be in `CORS_ALLOWED_ORIGINS` (a missing Origin is only
   accepted outside production). The first message must be `{"type":"auth","ticket"}` within 5 s.
   Failures send `error{code:"unauthorized"}` and close with 4401.
3. The session ends on `end`, socket close, session/idle timeout, JWT expiry (`exp` is stored in
   the ticket), provider failure that kills the socket, or server shutdown. `shutdown()` is
   idempotent: it cancels the turn, followers and audio task, closes the ASR stream, writes the
   row (`status`, `end_reason`, `turns`, `metrics`), releases the Redis slot and ends the span.
   Shutdown is shielded so it also runs when the socket handler is cancelled.

## Audio in

Frames are PCM16LE mono 16 kHz, at most 64 KiB (20 ms recommended). They enter a queue of 256
frames. When the queue is full the frame is dropped and `error{code:"audio_overflow",
retryable:true}` is sent at most once per second, so memory stays bounded.
`Endpointer` re-chunks to 512-sample windows (32 ms) and applies: speech start after
`VOICE_MIN_SPEECH_MS` (gaps up to 96 ms tolerated), a pre-roll replay so the first syllable is
kept, end after `VOICE_ENDPOINT_SILENCE_MS`, forced end at `VOICE_MAX_UTTERANCE_SECONDS`.
Silence outside an utterance is discarded; ASR only receives pre-roll, speech and at most the
endpoint silence. VAD is Silero (the model bundled with faster-whisper, run statefully per
session) or the energy fallback (RMS against a noise floor that falls fast and rises slowly).

## Turns

One final transcript becomes at most one turn. With `hands_free` the server starts it; otherwise
the client sends `turn.submit` (text may be edited; each utterance id can be submitted once).
The session mode (`ask` or `delegate`) decides the route. An ask-mode utterance that reads as a
modification ("rename ...", "delete ...") gets a spoken suggestion to switch to Delegate and
nothing is run.

- **Ask**: `ask.pipeline.run_ask(..., stream=True)` (retrieval, rerank, grounded generation,
  citation validation, persistence are unchanged). Deltas go to the client as `answer.delta` and
  through `SentenceChunker` to TTS while the LLM still streams. Spoken text drops `[S#]`
  markers and the `Confidence:` line; a closing sentence names the source page once
  ("That came from the page X."). After the pipeline settles, `messages.metadata.source = "voice"`
  is set on both messages (separate UPDATE; `ask/` is untouched).
- **Delegate**: `AgentPort.create_run(source="voice")`, then a session-level follower relays
  `agent.event` (`event_type` + `payload`) and speaks short notices (plan, summary, errors).
  Followers are not tied to a turn, so barge-in never cancels a run; only `cancel`, or saying
  "cancel the run", does. Closing the socket leaves the run running.

## Approval by voice

`approval.waiting` makes the runtime fetch a brief for each changeset and present one at a time:
`changeset.pending {changeset_id, summary, spoken_summary, confirmation_id}` plus a spoken
summary. The next utterance goes to `match_decision` (no LLM): approve needs a strong
affirmative and only approval vocabulary, reject needs a negative word and at most four words,
everything else (mixed signals, extra content) is ambiguous and re-asked. A decision applies
only to the presented changeset; the pending state is cleared before the service call, so a
confirmation is single use. Explicit `approve`/`reject` messages must match both changeset id and
confirmation id (constant-time compare). Anything else is never approved by voice.

## Audio out

Binary header: `"DV"`, u8 version 1, u8 kind 1, u32 BE turn_id, u32 BE seq, then PCM16LE at the
TTS sample rate (24 kHz for Kokoro). Sending is gated at send time on "this is the current,
uninterrupted turn" under the send lock, and paced to real time with a 0.6 s lead, so a barge-in
finds the turn still speaking and the client never buffers more than about 0.6 s.

## Telemetry

Spans `voice.session`, `voice.turn`, `voice.asr`, `voice.tts`; attributes `asr.first_partial_ms`,
`asr.endpoint_ms`, `llm.ttft_ms`, `tts.first_audio_ms`, `barge_in.stop_ms`, `turn.total_ms`
(also stored per turn in `voice_sessions.metrics`). Only ids, counts and durations are recorded;
`test_voice_telemetry.py` asserts that transcripts, answer text and tickets never reach logs or
span attributes. Raw audio is never stored.

## Known limits

- Source attribution is spoken after the answer, because page titles are only known when the
  pipeline finishes (the stream carries markers, not titles).
- Local ASR partials re-decode the growing buffer every `VOICE_PARTIAL_INTERVAL_MS`, single
  flight; long utterances cost more per partial.
- Echo cancellation is the client's job; without it, TTS audio picked up by the mic can trigger
  barge-in.
