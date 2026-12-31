# M10: intent routing and voice reliability review

Scope: the chat composer's deterministic router
(`apps/web/src/features/ask/route-message.ts`, `routeMessage` / `interpretMessage`), the
confirmation step for consequential actions (typed and spoken), and how the original voice
transcript is kept. No new major features.

## One interpretation pipeline

- Typed and spoken messages both go through `interpretMessage(text, { lastAnswer }, source)`,
  which is `routeMessage` plus the confirmation rule. The composer calls it with `"typed"`;
  `useChatVoice` calls it with `"voice"` for every final transcript and again for the
  corrected text on confirm. No other code in the client routes chat messages.
  (`features/workflows/route-task.ts` only picks the agent workflow of a task that was
  already routed; it never decides between answer, save and task.)
- Before matching, `normalizeForRouting` drops leading speech fillers and wake words
  ("um,", "okay so", "hey Devasya"). Trailing punctuation (". ? …") never decides the route.
  The text that is answered, saved or sent as a task is the user's text unchanged.
- The server's `looks_like_modification` is NOT used for the chat: the chat's voice session
  sends `client_routing: true`, and `VoiceRuntime._handle_utterance` skips the
  modification hint when `client_routing` is set (covered by
  `test_client_routing_never_uses_the_modification_hint` and the integration test
  `test_client_routing_waits_for_the_client_and_speaks_fixed_acks`). It still applies to
  the standalone Talk page, which does not use client routing.

## Routing review table

"Before" is the behaviour of `routeMessage` before this review. Every row is a unit test in
`route-message.test.ts` (`describe("routeMessage: M10 review table")`).

| Message                                   | Before | Now            | Why                                                              |
| ----------------------------------------- | ------ | -------------- | ---------------------------------------------------------------- |
| Remember that time we went to Goa?        | save   | answer         | Reminiscing question (false positive fixed)                      |
| Remember that time we went to Goa         | save   | answer         | Reminiscing ("that time/day/trip/…") without "?"                 |
| Remember that the launch is Friday?       | save   | answer         | A question; "remember that X" with "?" answers                   |
| Remember that I prefer short answers      | save   | save           | A fact to keep                                                   |
| Note that this is wrong                   | save   | answer         | A remark about the answer (false positive fixed)                 |
| Note that the vendor changed              | save   | answer         | "Note that …" is a remark; "note: …" saves. Ambiguous, so answer |
| Save me a seat                            | answer | answer         | No save wording                                                  |
| Save the date: May 3                      | answer | answer         | Idiom. Known miss: `/save …` saves                               |
| Create a list of 5 ideas                  | task   | answer         | The user wants an answer (false positive fixed)                  |
| Add 2 and 3                               | answer | answer         | Arithmetic; no workspace object                                  |
| Update me on the project page             | task   | answer         | Asks for information (false positive fixed)                      |
| Write a poem                              | answer | answer         | Creative writing                                                 |
| Write a note to my landlord               | task   | answer         | Drafting a message (false positive fixed)                        |
| Write a summary of my notes on pricing    | task   | answer         | Summary as an answer                                             |
| Write a document about climate change     | task   | answer         | Ambiguous, so answer; `/task` makes a page                       |
| Write a page about our pricing            | task   | task           | Creates a page (proposed, needs approval)                        |
| Create a note about the offsite           | task   | task           | Creates a page                                                   |
| Compare Python and Go                     | answer | answer         | No output requested                                              |
| Investigate churn and write a summary     | task   | task           | Research task. Ambiguous; kept (spec example)                    |
| Delete my notes about pricing             | task   | task + confirm | Destructive wording: typed confirm step                          |
| Clear my notes                            | answer | task + confirm | "clear" is an edit verb now; destructive                         |
| Delete old notes about pricing            | task   | answer         | No "my/the": known miss, conservative                            |
| Delete this                               | answer | answer         | Nothing in the workspace named                                   |
| Edit the list                             | task   | answer         | "the list" is usually the answer's list                          |
| Remove duplicates from this list          | answer | answer         | The answer's list                                                |
| Remove the old section from the plan page | answer | task + confirm | "remove" is an edit verb (false negative fixed)                  |
| Move on to the next section               | task   | answer         | Phrasal "move on" (false positive fixed)                         |
| What did I save about pricing?            | answer | answer         | A question about saved pages                                     |
| Can you update the project page?          | answer | answer         | Polite question. Known miss, conservative                        |
| Save this to the project page             | answer | task           | Edits an existing page (false negative fixed)                    |
| save this as a page.                      | save   | save           | Voice: trailing period                                           |
| um, save this as a page…                  | answer | save           | Voice: filler and ellipsis (false negative fixed)                |
| Okay so, save this as a page              | answer | save           | Voice: fillers                                                   |
| SAVE THIS AS A PAGE                       | save   | save           | Capitals                                                         |
| Save this, as a page.                     | answer | save           | Voice: comma (false negative fixed)                              |
| Can you save this as a page?              | answer | save           | Polite save (false negative fixed)                               |
| Hey Devasya, note: call Ana               | answer | save           | Wake word                                                        |
| Note to self: buy milk                    | answer | save           | Idiom (false negative fixed)                                     |
| Note this down                            | answer | save           | Idiom (false negative fixed)                                     |
| Add a note: call the vendor               | task   | save           | A save, not an edit of some note                                 |

Rules after the review (see the doc comment in `route-message.ts`):

- Edit verbs (update, add, edit, rename, move, delete, remove, merge, split, replace, clear,
  …) start a task only when they name a workspace object as existing: "my/the/this/all …
  page|note|doc|section|workspace", "my shopping list", "the X list", or plain "pages".
  "update me/us", "move on/forward", "add up/together" answer.
- create/write/draft start a task only when the object is a page (create: page, note, doc,
  section; write/draft: page, section) or the message names where it goes ("into the plan
  doc", "as a new page").
- Saves: "save/capture/note/remember" (optionally after "please", "can you") followed by ":"
  "-", "this/it/that" with nothing else, "the following", "to self", "as a page".

## Confirmation for consequential actions

### Typed

`interpretMessage(…, "typed")` returns `confirm: "destructive"` for a task whose words match
`isDestructiveTask` (delete, remove, archive, merge, split, move, rename, overwrite, replace,
clear, erase, wipe, purge, discard, trash, drop, reset, combine, consolidate, restructure,
reorganise, in their usual forms). Only the user's words are checked, never quoted context.

```
typing ──Enter/Send──▶ destructive task? ──no──▶ start task (as before)
                              │yes
                              ▼
                 confirm row: exact text, "Start task" / "Cancel"
                 (Enter again does nothing; editing the text hides the row)
                 "Start task" ─▶ onTask ─ ok ─▶ clear input
                                          └ fail ─▶ keep text and row, show error
                 "Cancel" ─▶ hide row, keep text, focus input
```

Saves stay one step (additive; the thread row offers "Open page"). Non-destructive tasks
keep the hint-then-send behaviour.

Test ids: `composer-confirm`, `composer-confirm-text`, `composer-confirm-start`,
`composer-confirm-cancel`.

### Voice

Every spoken save or task waits for a confirm, because speech recognition can be wrong.
Spoken questions are answered right away.

```
final transcript ──▶ pending item exists?
   ├─ yes, reply is "cancel/no/never mind…"  ─▶ drop pending; ack "cancelled"
   ├─ yes, reply is "yes/do it/okay…"         ─▶ keep pending; ack "confirm_on_screen"
   └─ otherwise interpretMessage(text, "voice")
        ├─ answer ─▶ turn.submit (answered; a pending item stays)
        └─ save/task ─▶ pending = {utterance, transcript} (replaces an older one);
                        ack "confirm_on_screen" (a prompt: utterance stays open)

pending row (voice-confirm): "Heard: <transcript>", editable field, buttons
   "Save as page" / "Start task"  (label from interpretMessage(corrected text))
        ─▶ route corrected text again
             ├─ answer ─▶ turn.submit with the corrected text
             └─ save/task ─▶ saveText/startTask (original passed when different)
                             ─▶ ack "saved" | "task_started" | "failed"
   "Just answer it" ─▶ stop a spoken prompt if playing; turn.submit with the corrected text
   "Cancel"         ─▶ ack "cancelled" ("Okay, I didn't do anything.")
session ends with an item pending ─▶ the transcript goes into the composer draft
```

The session never waits on the confirmation: the server keeps listening and does not
auto-submit in client routing. A final ack that arrives while a sentence is still being
spoken (for example, the user confirms during the "please confirm" prompt) is queued and
spoken after it instead of being dropped with `turn_in_progress`.

Test ids: `voice-confirm` (`data-route`), `voice-confirm-question`, `voice-confirm-heard`,
`voice-confirm-input`, `voice-confirm-run`, `voice-confirm-answer`, `voice-confirm-cancel`.

### Server and protocol

- `voice/session.py` `ACK_SENTENCES` adds `"cancelled": "Okay, I didn't do anything."` and
  `"confirm_on_screen": "Please check what I heard on screen and confirm it there."`.
  `ACK_PROMPTS = {"confirm_on_screen"}`: a prompt does not consume the utterance; every other
  outcome does (one final outcome per utterance).
- `talk/protocol.ts` `VoiceAckOutcome` adds `"cancelled" | "confirm_on_screen"`.

## Original transcript

- `POST /workspaces/{id}/conversations/actions` accepts optional `original_text`
  (1–2,000 characters). When it differs from `text` (ignoring surrounding spaces), it is
  stored as `metadata.original_text` on the user message. The assistant line is unchanged.
- The client sends it only when the user corrected the transcript
  (`useChatActions.saveText/startTask(…, originalText)`, `recordConversationAction`).
- The thread shows it under the user's message as "Heard: …" (`user-message-heard`).
- Not covered: when the user corrects a transcript and picks "Just answer it", the answer
  pipeline stores only the corrected question. The original is shown in the confirmation
  row until then, but it is not stored. Storing it would need a change in the Ask pipeline
  (`ask/pipeline.py`), which was out of scope.

## Voice reliability

Not claimed to be reliable across accents, voices, microphones or noise.

What was tested:

- Unit and fake-provider integration tests (`tests/unit/test_voice_runtime.py`,
  `tests/integration/test_voice_sessions_fake.py`) use a scripted fake ASR: they test the
  protocol and the confirmation flow, not recognition.
- The browser journeys (`apps/web/e2e/talk.spec.ts`, `v0v1-journeys.spec.ts` 11b) play
  committed WAV fixtures through Chromium's fake microphone, recognised by faster-whisper
  `base.en` (the default `voice_asr_model`). Each fixture is one synthesized US-English
  voice (macOS `say -v Samantha`, and Kokoro for `save-note.wav`), one utterance each, in
  silence. These were not run as part of this review.
- The router was tested on text, including filler words, capitals and trailing punctuation
  that Whisper commonly produces.

What was not tested: other accents or languages, real human speech, children's voices,
background noise or music, far-field or low-quality microphones, overlapping speakers,
Whisper models other than `base.en`, recognition of proper nouns and numbers, and how often
Whisper mis-hears save/task wording. The confirmation step exists because of these gaps.
