"""Citation and confidence parsing, validation and stripping.

The model cites with ``[S1]``, ``[S1, S2]`` or ``[S1][S2]``. Some models (for example
gpt-oss) use CJK brackets such as ``【S1】`` or ``【S1†L3】``; those are normalised to the
``[S1]`` form first, then validated exactly like ASCII markers. Labels that are not in the
supplied evidence are removed from the text and counted. Valid markers stay in the stored
text so the UI can link them.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

Confidence = Literal["high", "medium", "low"]

_MARKER = re.compile(r"\[\s*(S\d{1,4}(?:\s*[,;]\s*S\d{1,4})*)\s*\]")
_LABEL = re.compile(r"S\d{1,4}")
# U+3010/U+3011, U+FF3B/U+FF3D and U+3014/U+3015 brackets, optionally with a trailing
# dagger locator (U+2020 ...), possibly several labels.
_ALT_MARKER = re.compile(
    r"[\u3010\uff3b\u3014]\s*([SW]\d{1,4}(?:\s*[,;\u3001]\s*[SW]\d{1,4})*)\s*"
    r"(?:\u2020[^\u3011\uff3d\u3015\n]{0,40})?[\u3011\uff3d\u3015]"
)
# Web search sources are cited as [W1] (see ``validate_web_citations``).
_WEB_MARKER = re.compile(r"\[\s*(W\d{1,4}(?:\s*[,;]\s*W\d{1,4})*)\s*\]")
_WEB_LABEL = re.compile(r"W\d{1,4}")
_ANY_LABEL = re.compile(r"[SW]\d{1,4}")
_MIXED_MARKER = re.compile(r"\[\s*([SW]\d{1,4}(?:\s*[,;]\s*[SW]\d{1,4})+)\s*\]")


def _split_kinds(labels: list[str]) -> str:
    """``[S1, S2][W1]``: one bracket per kind, so each validator sees only its own labels."""
    pages = [label for label in labels if label.startswith("S")]
    web = [label for label in labels if label.startswith("W")]
    return "".join(f"[{', '.join(group)}]" for group in (pages, web) if group)


def _split_mixed(match: re.Match[str]) -> str:
    labels = _ANY_LABEL.findall(match.group(1))
    if len({label[0] for label in labels}) < 2:
        return match.group(0)
    return _split_kinds(labels)


def normalise_markers(text: str) -> str:
    """Rewrite non-ASCII citation brackets to ``[S1, S2]`` (and ``[W1]``) and split mixed
    ``[S1, W2]`` markers, so the validators handle every form."""
    text = _ALT_MARKER.sub(lambda m: _split_kinds(_ANY_LABEL.findall(m.group(1))), text)
    return _MIXED_MARKER.sub(_split_mixed, text)


_CONFIDENCE_LINE = re.compile(
    r"^[ \t>*_#-]*confidence[ \t*_]*:[ \t*_]*(high|medium|low)[ \t*_.]*$",
    re.IGNORECASE | re.MULTILINE,
)
_SPACE_BEFORE_PUNCT = re.compile(r"[ \t]+([.,;:!?])")
_MULTI_SPACE = re.compile(r"(?<=\S)[ \t]{2,}")


@dataclass(frozen=True, slots=True)
class ValidatedAnswer:
    text: str
    cited: list[str]  # valid labels in order of first appearance
    rejected: int  # invalid label occurrences removed
    confidence: Confidence | None


def parse_confidence(text: str) -> tuple[str, Confidence | None]:
    """Remove ``Confidence: x`` lines; return the text and the last value (or ``None``)."""
    matches = list(_CONFIDENCE_LINE.finditer(text))
    if not matches:
        return text, None
    value = matches[-1].group(1).lower()
    stripped = _CONFIDENCE_LINE.sub("", text)
    assert value in ("high", "medium", "low")  # noqa: S101 - narrowing for mypy
    return stripped, value  # type: ignore[return-value]


def validate_citations(text: str, valid_labels: Collection[str]) -> ValidatedAnswer:
    valid = set(valid_labels)
    cited: list[str] = []
    rejected = 0
    changed = False

    def replace(match: re.Match[str]) -> str:
        nonlocal rejected, changed
        labels = _LABEL.findall(match.group(1))
        keep = [label for label in labels if label in valid]
        rejected += len(labels) - len(keep)
        for label in keep:
            if label not in cited:
                cited.append(label)
        if len(keep) == len(labels):
            return match.group(0)
        changed = True
        return f"[{', '.join(keep)}]" if keep else ""

    body, confidence = parse_confidence(normalise_markers(text))
    body = _MARKER.sub(replace, body)
    if changed:
        body = _SPACE_BEFORE_PUNCT.sub(r"\1", body)
        body = _MULTI_SPACE.sub(" ", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return ValidatedAnswer(body, cited, rejected, confidence)


def strip_citations(text: str) -> str:
    """Remove every ``[S#]`` and ``[W#]`` marker (history, where labels no longer apply)."""
    text = _WEB_MARKER.sub("", _MARKER.sub("", normalise_markers(text)))
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    return _MULTI_SPACE.sub(" ", text).strip()


@dataclass(frozen=True, slots=True)
class ValidatedWebAnswer:
    text: str
    cited: list[str]  # valid web refs in order of first appearance
    rejected: int  # unknown web refs removed


def validate_web_citations(text: str, valid_refs: Collection[str]) -> ValidatedWebAnswer:
    """Keep ``[W#]`` markers that name a supplied web source; remove the others.

    Run before :func:`validate_citations` (which handles ``[S#]`` and the confidence line).
    With no web sources every ``[W#]`` marker is removed.
    """
    valid = set(valid_refs)
    cited: list[str] = []
    rejected = 0
    changed = False

    def replace(match: re.Match[str]) -> str:
        nonlocal rejected, changed
        refs = _WEB_LABEL.findall(match.group(1))
        keep = [ref for ref in refs if ref in valid]
        rejected += len(refs) - len(keep)
        for ref in keep:
            if ref not in cited:
                cited.append(ref)
        if len(keep) == len(refs):
            return match.group(0)
        changed = True
        return f"[{', '.join(keep)}]" if keep else ""

    body = _WEB_MARKER.sub(replace, normalise_markers(text))
    if changed:
        body = _SPACE_BEFORE_PUNCT.sub(r"\1", body)
        body = _MULTI_SPACE.sub(" ", body)
    return ValidatedWebAnswer(body, cited, rejected)
