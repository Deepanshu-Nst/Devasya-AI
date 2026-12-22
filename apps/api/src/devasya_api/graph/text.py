"""Name normalization shared by extraction, resolution, linking and evaluation (pure).

``normalize_name`` is the matching key stored in ``kg_nodes.normalized_name``: Unicode NFKC,
case-folded, honorifics and possessives removed, punctuation turned into spaces, whitespace
collapsed. Organization legal suffixes (Inc., B.V., Ltd, ...) are dropped for organizations
only, so "Lumora Robotics Inc." and "Lumora Robotics" resolve to one entity.
"""

from __future__ import annotations

import re
import unicodedata

MAX_NAME_CHARS = 200
_HONORIFICS = frozenset(
    {"mr", "mrs", "ms", "mx", "miss", "dr", "prof", "professor", "sir", "dame", "madam"}
)
_LEGAL_SUFFIXES = frozenset(
    {"inc", "ltd", "llc", "bv", "b v", "gmbh", "corp", "co", "plc", "ag", "sa", "nv", "srl"}
)
_POSSESSIVE = re.compile(r"(?<=\w)['\u2019]s\b")
_PUNCT = re.compile(r"[^\w\s]+")
_SPACE = re.compile(r"\s+")
_TOKEN = re.compile(r"\w+")


def clean_display(name: str, limit: int = MAX_NAME_CHARS) -> str:
    """Display form: NFKC, single spaces, trimmed punctuation at the ends, length bounded."""
    value = _SPACE.sub(" ", unicodedata.normalize("NFKC", name)).strip(
        " \t.,;:!?-\u2013\u2014\"'()[]"
    )
    return value[:limit].rstrip()


def normalize_name(name: str, entity_type: str | None = None) -> str:
    """Matching key (see module docstring). Empty when nothing alphanumeric remains."""
    value = unicodedata.normalize("NFKC", name).casefold()
    value = _POSSESSIVE.sub("", value)
    value = _PUNCT.sub(" ", value)
    tokens = _SPACE.sub(" ", value).strip().split(" ")
    while len(tokens) > 1 and tokens[0] in _HONORIFICS:
        tokens = tokens[1:]
    if entity_type == "organization":
        while len(tokens) > 1 and tokens[-1] in _LEGAL_SUFFIXES:
            tokens = tokens[:-1]
        if len(tokens) > 2 and " ".join(tokens[-2:]) in _LEGAL_SUFFIXES:
            tokens = tokens[:-2]
    return " ".join(t for t in tokens if t)[:MAX_NAME_CHARS].strip()


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(unicodedata.normalize("NFKC", text).casefold())


def token_set_similarity(a: str, b: str) -> float:
    """Dice coefficient of the word sets (0..1)."""
    left, right = set(tokens(a)), set(tokens(b))
    if not left or not right:
        return 0.0
    return 2 * len(left & right) / (len(left) + len(right))


def trigrams(text: str) -> set[str]:
    """pg_trgm-style trigrams (each word padded with two leading and one trailing space)."""
    out: set[str] = set()
    for word in tokens(text):
        padded = f"  {word} "
        out.update(padded[i : i + 3] for i in range(len(padded) - 2))
    return out


def trigram_similarity(a: str, b: str) -> float:
    """Same definition as ``pg_trgm.similarity`` (shared / union of trigram sets)."""
    left, right = trigrams(a), trigrams(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)
