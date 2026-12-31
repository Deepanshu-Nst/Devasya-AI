#!/usr/bin/env bash
# Regenerates the speech fixtures with macOS `say` (REAL synthesized speech) and `afconvert`.
# Output: 16 kHz mono 16-bit PCM WAVs that Chromium's fake microphone plays
# (--use-file-for-fake-audio-capture=<wav>%noloop). Each file is: lead silence + speech(es)
# + tail silence, so the server's endpointing sees silence after every utterance.
#
#   ask-lantern.wav     "When is the lighthouse lantern serviced?"
#   delegate-note.wav   "Add a follow up note to the lighthouse page."
#   save-note.wav       "Remember that the harbor bell is rung at noon." (the committed file was
#                       synthesized with the local Kokoro TTS because `say` was unavailable)
#   barge-in.wav        Q1 (long answer), 7 s gap while the answer is spoken, then Q2
#
# Needs macOS (say, afconvert) and python3. Not run in CI: the WAVs are committed.
set -euo pipefail
cd "$(dirname "$0")"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

speak() { # <name> <text>
  say -v Samantha -r 170 -o "$tmp/$1.aiff" "$2"
  afconvert -f WAVE -d LEI16@16000 -c 1 "$tmp/$1.aiff" "$tmp/$1.wav"
}

speak ask "When is the lighthouse lantern serviced?"
speak note "Add a follow up note to the lighthouse page."
speak q1 "Tell me about the lighthouse lantern servicing schedule."
speak q2 "Stop. When is the harbor bell rung?"
speak save "Remember that the harbor bell is rung at noon."

python3 - "$tmp" <<'PY'
import sys, wave

tmp = sys.argv[1]
RATE = 16000

def pcm(name):
    with wave.open(f"{tmp}/{name}.wav") as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1 and w.getsampwidth() == 2
        return w.readframes(w.getnframes())

def silence(seconds):
    return b"\x00\x00" * int(RATE * seconds)

def write(out, *parts):
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(parts))

write("ask-lantern.wav", silence(1.0), pcm("ask"), silence(2.5))
write("delegate-note.wav", silence(1.0), pcm("note"), silence(2.5))
write("save-note.wav", silence(1.0), pcm("save"), silence(2.5))
write("barge-in.wav", silence(1.0), pcm("q1"), silence(7.0), pcm("q2"), silence(2.5))
PY
ls -l ./*.wav
