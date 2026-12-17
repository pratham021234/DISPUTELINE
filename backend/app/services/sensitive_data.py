from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Unicode dash/hyphen variants commonly used to bypass ASCII separator patterns.
_UNICODE_DASHES: dict[int, str] = {
    ord("\u2010"): "-",
    ord("\u2011"): "-",
    ord("\u2012"): "-",
    ord("\u2013"): "-",
    ord("\u2014"): "-",
    ord("\u2015"): "-",
    ord("\u2212"): "-",
    ord("\ufe58"): "-",
    ord("\ufe63"): "-",
    ord("\uff0d"): "-",
}

# Precision patterns for obvious credential/payment-secret disclosures.
# Limitations: pattern-based detection cannot catch every obfuscated, spaced-out,
# multi-turn, or context-dependent secret; it serves as a defense-in-depth guardrail.
_CARD_NUMBER_PATTERN = re.compile(r"(?<!\d)\d(?:[ \-._]?\d){12,18}(?!\d)")
_OTP_PATTERN = re.compile(
    r"(?i)(?:\b(?:o\.?\s*t\.?\s*p\.?|one[- ]time[- ]password)(?!\w)"
    r"(?:\s*(?:code|number|no\.?)(?!\w))?(?:\s*(?:is|was|:|=|->|-|#))*\s*\d(?:[ \-]?\d){3,7}\b"
    r"|\b\d(?:[ \-]?\d){3,7}\s+(?:is|was)\s+(?:my|the)\s+(?:o\.?\s*t\.?\s*p\.?|one[- ]time[- ]password)(?!\w))"
)
_PIN_PATTERN = re.compile(
    r"(?i)(?:\b(?:u\.?\s*p\.?\s*i\.?\s*[- ]?p\.?\s*i\.?\s*n\.?|a\.?\s*t\.?\s*m\.?\s*[- ]?p\.?\s*i\.?\s*n\.?|card\s*[- ]?pin|m[- ]?pin|t[- ]?pin|p\.?\s*i\.?\s*n\.?)(?!\w)"
    r"(?:\s*(?:code|number|no\.?)(?!\w))?(?:\s*(?:is|was|:|=|->|-|#))*\s*\d(?:[ \-]?\d){3,7}\b"
    r"|\b\d(?:[ \-]?\d){3,7}\s+(?:is|was)\s+(?:my|the)\s+(?:upi\s*|atm\s*|card\s*)?(?:p\.?\s*i\.?\s*n\.?|mpin|tpin)(?!\w))"
)
_CVV_PATTERN = re.compile(
    r"(?i)(?:\b(?:c\.?\s*v\.?\s*v\.?\s*2?|c\.?\s*v\.?\s*c\.?\s*2?)(?!\w)"
    r"(?:\s*(?:code|number|no\.?)(?!\w))?(?:\s*(?:is|was|:|=|->|-|#))*\s*\d(?:[ \-]?\d){2,3}\b"
    r"|\b\d(?:[ \-]?\d){2,3}\s+(?:is|was)\s+(?:my|the)\s+(?:c\.?\s*v\.?\s*v\.?\s*2?|c\.?\s*v\.?\s*c\.?\s*2?)(?!\w))"
)
_PASSWORD_PATTERN = re.compile(
    r"(?i)\b(?:pass[- _]?word|pass[- _]?code|pass[- _]?phrase)\b"
    r"(?:\s*(?:is|was|:|=|->|#))+\s*\"?[^\s\"']{3,}\"?"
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
    """Normalize compatibility Unicode, dashes, and invisible format characters to resist evasion."""
    nfkc = unicodedata.normalize("NFKC", text)
    stripped = "".join(ch for ch in nfkc if unicodedata.category(ch) != "Cf")
    return stripped.translate(_UNICODE_DASHES)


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
