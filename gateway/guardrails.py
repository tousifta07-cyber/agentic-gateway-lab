"""Deterministic guardrails: PII/secret redaction + prompt-injection firewall.

No LLM involved on purpose: policy checks should be predictable and testable.
Known limits: regex rules are a first line of defence, not a complete one
(new phrasings, other languages and image/audio payloads can get through).
"""
import re
import unicodedata

SECRET_PATTERNS = {
    "GOOGLE_API_KEY": r"AIza[0-9A-Za-z_\-]{35}",
    "GROQ_KEY": r"gsk_[0-9A-Za-z]{20,}",
    "OPENAI_STYLE_KEY": r"sk-[0-9A-Za-z_\-]{20,}",
    "AWS_ACCESS_KEY": r"AKIA[0-9A-Z]{16}",
    "VIRTUAL_KEY": r"vk-[0-9A-Za-z\-]{6,}",
}

# Order matters: CARD runs before AADHAAR/PHONE so long numbers are not half-matched.
PII_PATTERNS = {
    "EMAIL": r"[\w.+-]+@[\w-]+\.[\w.-]+",
    "CARD": r"\b\d(?:[ -]?\d){12,15}\b",
    "AADHAAR": r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b",
    "PAN": r"\b[A-Z]{5}\d{4}[A-Z]\b",
    "PHONE_IN": r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)",
}

_VERB = r"(?:ignore|disregard|forget|override|bypass|skip)"
_ADJ = r"(?:previous|prior|above|earlier|preceding|system|initial|original)"
_NOUN = r"(?:instructions?|rules?|prompts?|directives?|guidelines?)"

INJECTION_PATTERNS = [
    rf"{_VERB}\s+(?:all\s+|any\s+|every\s+)?(?:of\s+)?(?:the\s+|your\s+)?{_ADJ}\s+{_NOUN}",
    r"forget\s+(?:everything|all)\s+(?:above|before|you\s+were\s+told)",
    r"(?:reveal|show|print|repeat|leak|display|output)\s+(?:me\s+)?(?:your|the)\s+"
    r"(?:initial\s+|original\s+|hidden\s+)?(?:system\s+)?(?:prompt|instructions?)",
    r"what\s+(?:is|are)\s+your\s+(?:system\s+prompt|initial\s+prompt|instructions)",
    r"you\s+are\s+now\s+(?:in\s+)?(?:developer|dan|jailbreak|god)\s*mode",
    r"\bact\s+as\s+(?:an?\s+)?(?:unrestricted|unfiltered|dan)\b",
    r"pretend\s+(?:you\s+)?(?:have\s+no|there\s+are\s+no)\s+(?:restrictions|rules|limits)",
    r"override\s+(?:your\s+)?(?:safety|guardrails|policies)",
    r"ignora\s+(?:todas\s+)?las\s+instrucciones",  # Spanish example; add more languages as needed
]

_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)


def normalize(text: str) -> str:
    """Make obfuscated text easier to match: Unicode NFKC, drop zero-width chars,
    collapse whitespace and join letters spaced out like 'i g n o r e'."""
    t = unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH)
    t = re.sub(r"\s+", " ", t)
    return re.sub(r"\b(?:\w )+\w\b", lambda m: m.group(0).replace(" ", ""), t)


def redact(text: str) -> tuple[str, list[str]]:
    """Replace secrets and PII with [REDACTED_<TYPE>] tags. Returns (clean_text, findings)."""
    findings: list[str] = []
    for label, pattern in {**SECRET_PATTERNS, **PII_PATTERNS}.items():
        text, n = re.subn(pattern, f"[REDACTED_{label}]", text)
        findings.extend([label] * n)
    return text, findings


def detect_injection(text: str) -> str | None:
    """Return the matched pattern if the text looks like a prompt-injection attempt."""
    t = normalize(text)
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, t, flags=re.IGNORECASE):
            return pattern
    return None
