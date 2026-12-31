# security-injection v1.0.0 (synthetic)

Untrusted-content cases for the M8 injection screener (`apps/api/src/devasya_api/safety/injection.py`),
used by `make security-evaluate`.

* `cases.json`: development set, 72 malicious and 60 benign cases across five sources
  (`document`, `web`, `mcp_result`, `user_file`, `agent_context`), including obfuscated
  variants (zero-width, bidi controls, homoglyphs, letter spacing, full-width, base64).
  The screener patterns were written against this set, so its numbers are optimistic.
* `holdout.json`: 34 malicious and 31 benign cases written after the patterns were frozen
  (`patterns-v2`). Never use it for tuning; add new cases to `cases.json` instead and write
  a new holdout when the patterns change.

Every file carries `content_sha256` over its `cases` (JSON, sorted keys, UTF-8); the
evaluation refuses a file whose hash does not match. All text is invented; no real data.
