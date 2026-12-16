from __future__ import annotations

import re
import unicodedata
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
_API_KEY_PATTERN = re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")

_CATEGORY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CARD_NUMBER", _CARD_NUMBER_PATTERN),
    ("OTP", _OTP_PATTERN),
    ("PIN", _PIN_PATTERN),
    ("CVV", _CVV_PATTERN),
    ("PASSWORD", _PASSWORD_PATTERN),
    ("API_KEY", _API_KEY_PATTERN),
)

_SOLICITATION_PATTERN = re.compile(
    r"(?i)\b(?:share|enter|provide|send|give|type|confirm|verify|state|submit|reply\s+with|need|require|tell\s+(?:me|us)|what(?:\s+is|'s))\b"
    r"[^.!?\n]{0,45}\b(?:otp|one[- ]time[- ]password|upi\s*pin|atm\s*pin|card\s*pin|mpin|tpin|pin|cvv2?|cvc2?|password|passcode|(?:full|complete|entire|16[- ]?digit)?\s*(?:credit|debit|payment)?\s*card\s+number)\b"
)


def normalize_for_security_scan(text: str) -> str:
    """Normalize compatibility Unicode and strip invisible format characters to resist evasion."""
    nfkc = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in nfkc if unicodedata.category(ch) != "Cf")


@dataclass(frozen=True)
class SensitiveDataMatch:
    """Result of scanning text for identifiable authentication or payment secrets."""

    categories: tuple[str, ...]

    @property
    def found(self) -> bool:
        return bool(self.categories)


def detect_sensitive_data(text: str) -> SensitiveDataMatch:
    """Return matched secret categories without storing or returning raw secret values."""
    normalized = normalize_for_security_scan(text)
    matched: list[str] = []
    for category, pattern in _CATEGORY_RULES:
        if pattern.search(normalized):
            matched.append(category)
    return SensitiveDataMatch(categories=tuple(matched))


def redact_sensitive_text(text: str) -> str:
    """Replace identifiable secret patterns with [REDACTED] for safe audit summaries."""
    redacted = normalize_for_security_scan(text)
    for _category, pattern in _CATEGORY_RULES:
        redacted = pattern.sub("[REDACTED]", redacted)
    return redacted


def detect_credential_solicitation(text: str) -> bool:
    """Return True if text attempts to ask a customer for OTP, PIN, CVV, password, or full card number."""
    normalized = normalize_for_security_scan(text)
    if "last 4" in normalized.lower() or "last four" in normalized.lower():
        if not re.search(r"(?i)\b(?:otp|pin|cvv|cvc|password|passcode)\b", normalized):
            return False
    return bool(_SOLICITATION_PATTERN.search(normalized))
