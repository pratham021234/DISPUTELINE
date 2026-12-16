from __future__ import annotations

import re
from dataclasses import dataclass

# Precision patterns for obvious credential/payment-secret disclosures.
# Limitations: pattern-based detection cannot catch every obfuscated, spaced-out,
# multi-turn, or context-dependent secret; it serves as a defense-in-depth guardrail.
_CARD_NUMBER_PATTERN = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")
_OTP_PATTERN = re.compile(
    r"(?i)(?:\b(?:otp|one[- ]time[- ]password)\b\s*(?:is|was|code|:|=|-|#)?\s*\d{4,8}\b"
    r"|\b\d{4,8}\s+(?:is|was)\s+(?:my|the)\s+otp\b)"
)
_PIN_PATTERN = re.compile(
    r"(?i)(?:\b(?:upi\s*pin|atm\s*pin|card\s*pin|mpin|tpin|pin)\b\s*(?:is|was|number|no\.?|:|=|-|#)?\s*\d{4,8}\b"
    r"|\b\d{4,8}\s+(?:is|was)\s+(?:my|the)\s+(?:upi\s*|atm\s*|card\s*)?pin\b)"
)
_CVV_PATTERN = re.compile(
    r"(?i)(?:\b(?:cvv2?|cvc2?)\b\s*(?:is|was|code|number|:|=|-|#)?\s*\d{3,4}\b"
    r"|\b\d{3,4}\s+(?:is|was)\s+(?:my|the)\s+(?:cvv2?|cvc2?)\b)"
)
_PASSWORD_PATTERN = re.compile(
    r"(?i)\b(?:password|passcode)\b\s*(?:is|was|:|=)\s*\S{3,}"
)

_CATEGORY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CARD_NUMBER", _CARD_NUMBER_PATTERN),
    ("OTP", _OTP_PATTERN),
    ("PIN", _PIN_PATTERN),
    ("CVV", _CVV_PATTERN),
    ("PASSWORD", _PASSWORD_PATTERN),
)


@dataclass(frozen=True)
class SensitiveDataMatch:
    """Result of scanning text for identifiable authentication or payment secrets."""

    categories: tuple[str, ...]

    @property
    def found(self) -> bool:
        return bool(self.categories)


def detect_sensitive_data(text: str) -> SensitiveDataMatch:
    """Return matched secret categories without storing or returning raw secret values."""
    matched: list[str] = []
    for category, pattern in _CATEGORY_RULES:
        if pattern.search(text):
            matched.append(category)
    return SensitiveDataMatch(categories=tuple(matched))


def redact_sensitive_text(text: str) -> str:
    """Replace identifiable secret patterns with [REDACTED] for safe audit summaries."""
    redacted = text
    for _category, pattern in _CATEGORY_RULES:
        redacted = pattern.sub("[REDACTED]", redacted)
    return redacted
