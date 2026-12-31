# Voice interruption (barge-in)

Triggers: server VAD sees speech for `VOICE_BARGE_IN_MIN_SPEECH_MS` while a turn is thinking or
speaking, a client `interrupt`, or a client `cancel`.

Sequence in `VoiceRuntime._interrupt`:

1. mark the turn interrupted and clear `self._turn` (from here every emit for that turn is
   refused; audio and JSON sends re-check this under the send lock),
2. state returns to `listening`,
3. send `turn.interrupted {turn_id, reason: barge_in|client|cancelled}`,
4. record `barge_in.stop_ms` (trigger to step 3),
5. cancel the turn task, which cancels the LLM stream (the Ask pipeline's cancellation path
   marks the assistant message `cancelled` and keeps the partial text) and the TTS task, and wait
   for them.

Guarantees: no audio frame of the old turn id is written after `turn.interrupted`; the client
also drops frames whose turn id is not current and flushes its queue at once. The speech that
caused the barge-in becomes the next utterance (the endpointer replays its pre-roll to ASR), so
the follow-up question is answered as turn N+1.

Delegate runs are durable and are not cancelled by barge-in or by closing the socket; `cancel`
(or "cancel the run") calls the agent port's cancel. Changesets already proposed stay pending.

Measured by `make voice-benchmark` (`barge_in.stop_ms`, detection to `turn.interrupted`) and
asserted `< 500 ms` in `test_voice_realtime.py`.
