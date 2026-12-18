# ml/speech

**Responsibility:** batch transcription with faster-whisper and VAD experiments. Real-time voice serving is not here.
**Inputs:** consented audio test sets, no PII, versioned.
**Outputs:** transcripts and evaluation reports; `ModelArtifact` (task `speech`) if configs or models are pinned.
**Metrics:** WER, real-time factor, VAD false accept/reject rates.
**Milestone:** M5 (Voice) experiments; install with the `speech` extra. Scaffolding only.
