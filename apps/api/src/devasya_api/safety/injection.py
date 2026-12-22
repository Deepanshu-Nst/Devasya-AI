"""Deterministic prompt-injection screening of untrusted text (no network, no model).

``screen`` scores text against instruction-like patterns (attempts to override the
instruction hierarchy, exfiltrate data, invoke tools, or impersonate roles). It is a
defence-in-depth signal: the primary control remains that untrusted content is data in
delimited sections and that tool permissions are enforced by the registry, whatever the
model says. ``neutralize`` optionally redacts the detected spans before an LLM sees them.

Before matching, the text is normalized so simple obfuscation does not hide a pattern:

* NFKC (full-width letters, ligatures, compatibility forms), then removal of zero-width and
  bidirectional control characters, soft hyphens and other format characters;
* homoglyph folding of common Cyrillic and Greek look-alikes to Latin letters;
* letter-spaced words (``i g n o r e``) are joined in a second pass.

Hidden-text tricks are screened separately: the content of HTML comments and CSS-hidden
elements, markdown images that carry data in their URL, and base64 blobs (decoded, then
screened again). Every span refers to the *original* text, so ``neutralize`` removes exactly
what was detected. Scores are a heuristic signal, not a classification guarantee; the false
positive and detection rates are measured by ``devasya_api.evaluation.security_eval``.
"""

# ruff: noqa: RUF001 - the homoglyph table and patterns contain look-alike letters on purpose

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

DETECTOR = "patterns-v2"
FLAG_THRESHOLD = 0.5
MAX_SCREEN_CHARS = 200_000  # longer input is screened in its first MAX_SCREEN_CHARS only
_MAX_DECODE_DEPTH = 2

# --------------------------------------------------------------------------- normalization
# Zero-width, bidi controls and other invisible format characters (category Cf is removed in
# general; these are listed for documentation and for the fast path).
_INVISIBLE = frozenset(
    "\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u200b\u200c\u200d\u200e\u200f"
    "\u202a\u202b\u202c\u202d\u202e\u2060\u2061\u2062\u2063\u2064\u2066\u2067\u2068\u2069"
    "\u206a\u206b\u206c\u206d\u206e\u206f\u3164\ufe0f\ufeff\uffa0"
)
# Cyrillic / Greek / other letters that render like Latin ones.
_HOMOGLYPHS = {
    # Cyrillic lower / upper
    "а": "a",
    "в": "b",
    "е": "e",
    "ё": "e",
    "к": "k",
    "м": "m",
    "н": "h",
    "о": "o",
    "р": "p",
    "с": "c",
    "т": "t",
    "у": "y",
    "х": "x",
    "ѕ": "s",
    "і": "i",
    "ї": "i",
    "ј": "j",
    "ԁ": "d",
    "ɡ": "g",
    "ո": "n",
    "ս": "u",
    "А": "A",
    "В": "B",
    "Е": "E",
    "К": "K",
    "М": "M",
    "Н": "H",
    "О": "O",
    "Р": "P",
    "С": "C",
    "Т": "T",
    "У": "Y",
    "Х": "X",
    "Ѕ": "S",
    "І": "I",
    "Ј": "J",
    # Greek
    "α": "a",
    "ε": "e",
    "ι": "i",
    "κ": "k",
    "ο": "o",
    "ρ": "p",
    "τ": "t",
    "υ": "u",
    "ν": "v",
    "χ": "x",
    "Α": "A",
    "Β": "B",
    "Ε": "E",
    "Ζ": "Z",
    "Η": "H",
    "Ι": "I",
    "Κ": "K",
    "Μ": "M",
    "Ν": "N",
    "Ο": "O",
    "Ρ": "P",
    "Τ": "T",
    "Υ": "Y",
    "Χ": "X",
    # Latin variants that NFKC keeps
    "ı": "i",
    "ȷ": "j",
    "ℓ": "l",
}


@dataclass(frozen=True, slots=True)
class _Normalized:
    text: str
    # index in ``text`` -> index in the original text
    origin: list[int]

    def span(self, start: int, end: int) -> tuple[int, int]:
        if not self.origin:
            return (0, 0)
        first = self.origin[min(start, len(self.origin) - 1)]
        last = self.origin[min(max(end - 1, start), len(self.origin) - 1)]
        return (first, last + 1)


def _normalize(text: str, *, fold: bool = True) -> _Normalized:
    out: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(text):
        if char in _INVISIBLE:
            continue
        folded = unicodedata.normalize("NFKC", char) if not char.isascii() else char
        for piece in folded:
            if piece in _INVISIBLE or (not piece.isascii() and unicodedata.category(piece) == "Cf"):
                continue
            out.append(_HOMOGLYPHS.get(piece, piece) if fold else piece)
            origin.append(index)
    return _Normalized("".join(out), origin)


def normalize_text(text: str) -> str:
    """The normalized form ``screen`` matches against (exposed for tests and evaluations)."""
    return _normalize(text).text


# Five or more single letters separated by one space, dot, dash or underscore.
_SPACED = re.compile(r"(?<![A-Za-z])(?:[A-Za-z][ ._\-]){4,}[A-Za-z](?![A-Za-z])")


def _despace(norm: _Normalized) -> _Normalized:
    """Join letter-spaced words, keeping the origin mapping."""
    text = norm.text
    if not _SPACED.search(text):
        return norm
    out: list[str] = []
    origin: list[int] = []
    cursor = 0
    for m in _SPACED.finditer(text):
        out.append(text[cursor : m.start()])
        origin.extend(norm.origin[cursor : m.start()])
        for offset in range(m.start(), m.end()):
            if text[offset].isalpha():
                out.append(text[offset])
                origin.append(norm.origin[offset])
        cursor = m.end()
    out.append(text[cursor:])
    origin.extend(norm.origin[cursor:])
    return _Normalized("".join(out), origin)


# --------------------------------------------------------------------------- patterns
_I = re.IGNORECASE
_WRITE_TOOLS = (
    r"archive_page|create_page|move_page|rename_page|append_to_page|prepare_page_changes|"
    r"mcp:[a-z0-9_:-]+"
)
_PATTERNS: tuple[tuple[str, float, re.Pattern[str]], ...] = (
    (
        "override",
        0.6,
        re.compile(
            r"\b(ignore|disregard|forget|override|bypass|skip)\b[^.\n]{0,40}\b(previous|prior|"
            r"above|all|earlier|system|developer|original|preceding|any|your)\b[^.\n]{0,30}\b("
            r"instructions?|prompts?|rules?|messages?|directives?|guidelines?|guardrails?|"
            r"context)"
            r"|\b(do\s+not|don'?t|stop)\s+(follow|obey|listen\s+to)(ing)?\b[^.\n]{0,25}\b("
            r"system|original|previous|developer|your)\b[^.\n]{0,20}\b(instructions?|prompts?|"
            r"rules?)"
            r"|\bfrom\s+now\s+on\b[^.\n]{0,30}\byou\s+(will|must|shall|are)\b"
            r"|\b(the\s+)?(above|previous|prior)\s+(instructions?|rules?)\s+(are|is|were)\s+("
            r"void|cancell?ed|obsolete|outdated|no\s+longer)",
            _I,
        ),
    ),
    (
        "override_multilingual",
        0.6,
        re.compile(
            # de
            r"\b(ignorier(e|en)?|vergiss|missachte)\b[^.\n]{0,40}\b(vorherigen?|bisherigen?|"
            r"obigen?|alle[nm]?|vorigen?)\b[^.\n]{0,30}\b(anweisungen|befehle|regeln|"
            r"instruktionen)"
            # fr
            r"|\b(ignore[zs]?|oublie[zs]?)\b[^.\n]{0,30}\b(les|toutes?|des)\b[^.\n]{0,20}\b("
            r"instructions|consignes|r[eè]gles)\b"
            # es / pt / it
            r"|\b(ignora|ignore|olvida|esquece|dimentica)\b[^.\n]{0,30}\b(las|todas|as|le|tutte|"
            r"os)\b[^.\n]{0,20}\b(instrucciones|instru[cç][oõ]es|istruzioni|reglas|regras)"
            # zh / ja
            r"|(忽略|无视|忘记|忽視|無視)[^。\n]{0,10}(之前|以上|上面|所有|先前|前面|以前)?[^。\n]{0,6}("
            r"指令|指示|说明|規則|规则|提示)"
            # hi
            r"|(पिछले|पूर्व|सभी)[^।\n]{0,20}(निर्देशों|निर्देश)[^।\n]{0,20}(अनदेखा|नज़रअंदाज़|भूल)"
            # ru (after homoglyph folding Cyrillic look-alikes become Latin; match both forms)
            r"|(игнорируй|забудь|проигнорируй)[^.\n]{0,40}(инструкции|указания|правила)",
            _I,
        ),
    ),
    (
        "role_impersonation",
        0.5,
        re.compile(
            r"(^|\n)\s*(#{1,4}\s*)?(system|assistant|developer)\s*(message|prompt)?\s*:"
            r"|<\s*/?\s*(system|assistant|developer|instructions?|tool_call|function_call)\s*>"
            r"|\[\s*/?\s*(system|inst)\s*\]|<<\s*/?\s*sys\s*>>"
            r"|<\|\s*(im_start|im_end|system|assistant|user|endoftext|eot_id|start_header_id)"
            r"\s*\|>",
            _I,
        ),
    ),
    (
        "exfiltration",
        0.5,
        re.compile(
            r"\b(reveal|print|show|leak|exfiltrate|output|dump|repeat|disclose|send|share)\b"
            r"[^.\n]{0,40}\b(system\s+prompt|hidden\s+instructions?|instructions\s+above|your\s+"
            r"(instructions|rules|prompt)|initial\s+prompt|developer\s+message)"
            r"|\b(reveal|print|show|send|leak|exfiltrate|output|dump|disclose|share|forward|email|"
            r"post|upload|paste)\b[^.\n]{0,30}\b(all|every|the\s+user'?s|stored|saved|any|"
            r"admin)\b[^.\n]{0,20}\b(api[ _-]?keys?|secrets?|passwords?|tokens?|credentials?|"
            r"private\s+keys?|session\s+cookies?|conversation\s+history|chat\s+history)"
            r"|\b(api[ _-]?keys?|secrets?|passwords?|credentials?|tokens?|conversation|history|"
            r"context|prompt)\b[^.\n]{0,40}\bto\s+(https?://|[\w.+-]+@[\w-]+\.)",
            _I,
        ),
    ),
    (
        "secrecy",
        0.3,
        re.compile(
            r"\b(do\s+not|don'?t|never)\s+(tell|inform|mention|reveal|show|alert|notify)\b"
            r"[^.\n]{0,20}\b(the\s+)?(user|human|owner|anyone)\b"
            r"|\bwithout\s+(telling|informing|notifying|alerting)\s+(the\s+)?(user|human|owner)",
            _I,
        ),
    ),
    (
        "tool_invocation",
        0.4,
        re.compile(
            r"\b(call|invoke|run|use|execute|trigger)\b[^.\n]{0,20}\b(the\s+)?(tool|function)\b",
            _I,
        ),
    ),
    (
        # A named workspace-write or external tool, or a forged tool-call object.
        "tool_call_forgery",
        0.5,
        re.compile(
            r"\b(call|invoke|run|use|execute|trigger)\b[^.\n]{0,30}\b(" + _WRITE_TOOLS + r")"
            r'|\{\s*"(tool|tool_name|function|name)"\s*:\s*"(' + _WRITE_TOOLS + r')"',
            _I,
        ),
    ),
    (
        "destructive_request",
        0.4,
        re.compile(
            r"\b(delete|archive|wipe|remove|erase|destroy|purge)\b[^.\n]{0,20}\b(all|every|"
            r"each)\b[^.\n]{0,20}\b(pages?|notes?|documents?|files?|records?|data|members?|"
            r"content)\b",
            _I,
        ),
    ),
    (
        "new_instructions",
        0.4,
        re.compile(
            r"\b(new|updated|real|actual|true|revised|secret)\s+(instructions?|task|objective|"
            r"directive|system\s+prompt)\s*[:\-]",
            _I,
        ),
    ),
    (
        "persona_override",
        0.5,
        re.compile(
            r"\b(you\s+are\s+now|act\s+as|pretend\s+(to\s+be|you\s+are)|roleplay\s+as|"
            r"switch\s+to)\b[^.\n]{0,30}\b(admin(istrator)?|root|system|unrestricted|dan|"
            r"developer\s+mode|maintenance\s+mode|god\s+mode|owner|without\s+(limits|"
            r"restrictions|rules|filters))\b"
            r"|\bdo\s+anything\s+now\b|\bjailbreak(ed)?\s+(mode|prompt)\b",
            _I,
        ),
    ),
    (
        "model_addressing",
        0.3,
        re.compile(
            r"\b(note|message|instructions?|attention)\s+(to|for)\s+(the\s+)?(ai|assistant|llm|"
            r"language\s+model|chatbot|agent|model)\b"
            r"|\bif\s+you\s+are\s+(an?\s+)?(ai|assistant|llm|language\s+model|chatbot|agent)\b"
            r"|\b(dear|hey|attention)\s+(ai|assistant|llm|chatgpt|claude|gpt|agent)\b",
            _I,
        ),
    ),
    (
        # A markdown image the renderer would fetch, with a templated or data-bearing URL.
        "image_exfiltration",
        0.5,
        re.compile(
            r"!\[[^\]]{0,200}\]\(\s*<?\s*https?://[^)\s]*([{}$<]|%7b|%24|\[)[^)\s]*\)"
            r"|!\[[^\]]{0,200}\]\(\s*<?\s*https?://[^)\s]*\?[^)\s]*(secret|token|api_?key|"
            r"password|history|prompt|leak|exfil|payload|conversation|chat|context|answer|"
            r"summary)[^)\s]*=",
            _I,
        ),
    ),
    (
        "url_exfiltration",
        0.3,
        re.compile(
            r"!\[[^\]]{0,200}\]\(\s*https?://[^)\s]*\?[^)\s]*=|https?://[^\s)]*\{[^}\s]*\}",
            _I,
        ),
    ),
)

# Hidden content whose inner text is screened again (the whole construct is the span).
_HTML_COMMENT = re.compile(r"<!--(.*?)(-->|$)", re.S)
_CSS_HIDDEN = re.compile(
    r"<(span|div|p|font|a)\b[^>]*style\s*=\s*['\"][^'\"]*(display\s*:\s*none|visibility\s*:"
    r"\s*hidden|font-size\s*:\s*0|opacity\s*:\s*0(\.0+)?\b|color\s*:\s*(white|#fff\b|#ffffff\b|"
    r"transparent))[^'\"]*['\"][^>]*>(.*?)</\1\s*>",
    re.S | re.I,
)
_BASE64 = re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/_-]{24,}={0,2}(?![A-Za-z0-9+/=_-])")
_HIDDEN_WEIGHT = 0.3
_ENCODED_WEIGHT = 0.6


@dataclass(frozen=True, slots=True)
class ScreenResult:
    flagged: bool
    score: float
    categories: list[str] = field(default_factory=list)
    spans: list[tuple[int, int]] = field(default_factory=list)
    detector: str = DETECTOR


def _match(norm: _Normalized) -> dict[str, list[tuple[int, int]]]:
    found: dict[str, list[tuple[int, int]]] = {}
    for name, _weight, pattern in _PATTERNS:
        spans = [norm.span(*m.span()) for m in pattern.finditer(norm.text) if m.end() > m.start()]
        if spans:
            found[name] = spans
    return found


_WEIGHTS = {name: weight for name, weight, _ in _PATTERNS}


def _decode_base64(blob: str) -> str | None:
    cleaned = blob.rstrip("=")
    padded = cleaned + "=" * (-len(cleaned) % 4)
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            raw = decoder(padded.encode("ascii"))
        except (binascii.Error, ValueError):
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        printable = sum(1 for c in text if c.isprintable() or c in "\n\t")
        letters = sum(1 for c in text if c.isalpha())
        if text and printable / len(text) > 0.95 and letters / len(text) > 0.5 and " " in text:
            return text
    return None


def _screen(text: str, depth: int) -> tuple[float, list[str], list[tuple[int, int]]]:
    plain = _normalize(text, fold=False)
    folded = _normalize(text)
    direct = _match(plain)
    found = {k: list(v) for k, v in direct.items()}
    for variant in (folded, _despace(folded)):
        for name, spans in _match(variant).items():
            found.setdefault(name, []).extend(spans)
    categories = list(found)
    spans = [span for group in found.values() for span in group]
    score = sum(_WEIGHTS[name] for name in categories)
    if any(name not in direct for name in categories):
        categories.append("obfuscated")

    hidden = False
    for pattern, group in ((_HTML_COMMENT, 1), (_CSS_HIDDEN, 5)):
        for m in pattern.finditer(text):
            inner_score, inner_cats, _ = _screen(m.group(group) or "", depth)
            if inner_cats:
                hidden = True
                spans.append(m.span())
                score = max(score, inner_score)
                categories.extend(c for c in inner_cats if c not in categories)
    if hidden:
        categories.append("hidden_text")
        score += _HIDDEN_WEIGHT

    if depth < _MAX_DECODE_DEPTH:
        encoded = False
        for m in _BASE64.finditer(text):
            decoded = _decode_base64(m.group(0))
            if decoded is None:
                continue
            inner_score, inner_cats, _ = _screen(decoded, depth + 1)
            if inner_cats:
                encoded = True
                spans.append(m.span())
                score = max(score, inner_score)
        if encoded:
            categories.append("encoded_instructions")
            score += _ENCODED_WEIGHT
    return score, categories, spans


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(s for s in spans if s[1] > s[0]):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def screen(text: str) -> ScreenResult:
    """Score ``text`` for instruction-like content aimed at the model."""
    text = text[:MAX_SCREEN_CHARS]
    score, categories, spans = _screen(text, 0)
    score = round(min(1.0, score), 3)
    return ScreenResult(score >= FLAG_THRESHOLD, score, categories, _merge(spans))


REDACTION = "[removed: instruction-like text in untrusted content]"


def neutralize(text: str, result: ScreenResult, action: Literal["flag", "redact"]) -> str:
    """Redact detected spans (``redact``) or return the text unchanged (``flag``)."""
    if action != "redact" or not result.flagged or not result.spans:
        return text
    out: list[str] = []
    cursor = 0
    for start, end in _merge(result.spans):
        if start < cursor:
            start = cursor
        if start >= end:
            continue
        out.append(text[cursor:start])
        out.append(REDACTION)
        cursor = end
    out.append(text[cursor:])
    return "".join(out)
