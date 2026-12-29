"""Detect unmeasured artifact rollout claims in findings and verification plans."""

import re

_METRIC = r"(?:targets?|checks?|artifacts?|duration|runtime|time|speed|throughput)"
_COUNT = r"(?:\d+|one|two|three)"
_FACTOR = r"(?:\d+(?:\.\d+)?\s*(?:%|x|×)|twice|half)"
_CLAIM = re.compile(
    rf"\b(?:only|just|down to|expect|will (?:select|check|regenerate))\s+{_COUNT}\s+{_METRIC}\b|"
    rf"\b(?:will|always)\s+(?:run|trigger|select|check|regenerate)\s+(?:exactly\s+)?{_COUNT}\s+{_METRIC}\b|"
    rf"\b{_COUNT}\s+fewer\s+{_METRIC}\b|"
    rf"\b{_COUNT}\s+{_METRIC}\s+(?:instead of \d+|will be (?:selected|checked|regenerated))\b|"
    rf"\b{_METRIC}\b.*?\bfrom\s+\d+\s+to\s+\d+\b|"
    rf"\b(?:halve|double)s?\s+(?:[\w-]+\s+){{0,4}}{_METRIC}\b|"
    rf"\b(?:reduce|cut)s?\b.*?\b{_METRIC}\b.*?{_FACTOR}|"
    rf"\b{_FACTOR}\s*(?:as fast|faster|speedup|less time|fewer|less|reduction)\b|"
    r"\b(?:will|expect|guarantees?|promises?)\b.*?\b(?:faster|speed[ -]?up|halve|quicker|fewer checks)\b|"
    r"\b(?:speed[ -]?up|faster)\s+(?:of|by)\s+\d+",
    re.I,
)
_NEGATED = re.compile(r"\b(?:not|no|never|without|avoid|cannot)\b|n't\b", re.I)


def promised_outcome(text: str) -> str | None:
    """Return the first affirmative claim, keeping negation local to its clause."""
    for clause in re.split(r"(?<=[.;!?])\s+|\n+|,?\s+(?:but|while|whereas)\s+", text, flags=re.I):
        for claim in _CLAIM.finditer(clause):
            if not _NEGATED.search(clause[:claim.end()]):
                return claim.group()
    return None
