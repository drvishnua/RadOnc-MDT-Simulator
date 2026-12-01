"""PHI & PII Guard for Pre-MDT Intake (INT-00) with strict clinical false-positive guards."""
from __future__ import annotations

import re

_AADHAAR_RE = re.compile(r"\b[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}\b")
_PHONE_LABELED_RE = re.compile(
    r"\b(?:phone|mobile|mob|tel|contact|ph)\s{0,2}[:=]\s{0,2}(?:\+?91[ -]?)?([6-9]\d{9})\b",
    re.IGNORECASE,
)
_PHONE_PLUS91_RE = re.compile(r"(?<!\d)\+91[ -]?([6-9]\d{9})\b")
_PHONE_SPACED_RE = re.compile(r"\b([6-9]\d{4}[ -]\d{5})\b")
_PHONE_BARE_RE = re.compile(r"(?<![.\d-])([6-9]\d{9})(?![.\d-])")
_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]{1,64})@([A-Za-z0-9.-]{1,120}\.[A-Za-z]{2,12})\b")
_MRN_RE = re.compile(
    r"\b(uhid|mrn|cr\s{0,2}no\.?|ip\s{0,2}no\.?|op\s{0,2}no\.?|hospital\s{0,2}id|reg(?:istration)?\s{0,2}no\.?)\s{0,2}[:=#-]\s{0,2}([A-Za-z0-9/_-]{4,24})\b",
    re.IGNORECASE,
)
_PATIENT_NAME_RE = re.compile(
    r"\bpatient\s{1,2}name\s{0,2}[:=]\s{0,2}([A-Za-z][A-Za-z0-9 .'-]{1,60})(?=[,\n;]|$)",
    re.IGNORECASE,
)
_DOB_RE = re.compile(
    r"\b(?:dob|date\s{1,2}of\s{1,2}birth)\s{0,2}[:=]\s{0,2}(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2})\b",
    re.IGNORECASE,
)


def _redact_tail(token: str, keep: int = 4) -> str:
    digits = re.sub(r"\s+", "", token)
    if len(digits) <= keep:
        return "*" * len(digits)
    return ("*" * (len(digits) - keep)) + digits[-keep:]


def detect_phi(text: str) -> list[dict[str, str]]:
    """Detect potential PHI/PII in text while avoiding false positives on clinical numbers."""
    if not text or not text.strip():
        return []

    alerts: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add_alert(category: str, severity: str, preview: str, reason: str) -> None:
        key = (category, preview)
        if key not in seen:
            seen.add(key)
            alerts.append(
                {
                    "category": category,
                    "severity": severity,
                    "match_preview": preview,
                    "reason": reason,
                }
            )

    for m in _AADHAAR_RE.finditer(text):
        raw = re.sub(r"[ -]", "", m.group(0))
        add_alert(
            "aadhaar",
            "high",
            f"XXXX-XXXX-{raw[-4:]}",
            "12-digit Aadhaar-like identifier detected; remove personal IDs from educational cases.",
        )

    for pat in (_PHONE_LABELED_RE, _PHONE_PLUS91_RE, _PHONE_SPACED_RE, _PHONE_BARE_RE):
        for m in pat.finditer(text):
            digits = re.sub(r"[ -]", "", m.group(1))
            add_alert(
                "phone",
                "high",
                _redact_tail(digits, 4),
                "Phone/mobile number detected; strip contact numbers before simulation.",
            )

    for m in _EMAIL_RE.finditer(text):
        local, domain = m.group(1), m.group(2)
        preview = f"{local[0]}***@{domain}"
        add_alert(
            "email",
            "high",
            preview,
            "Email address detected; remove personal contact identifiers.",
        )

    for m in _MRN_RE.finditer(text):
        label, ident = m.group(1).upper(), m.group(2)
        add_alert(
            "medical_record_id",
            "high",
            f"{label}: {_redact_tail(ident, 4)}",
            "Hospital/MRN/UHID identifier detected; replace with synthetic study ID.",
        )

    for _ in _PATIENT_NAME_RE.finditer(text):
        add_alert(
            "patient_name",
            "high",
            "Patient Name: [REDACTED]",
            "Explicit Patient Name header detected; use fictional/de-identified label only.",
        )

    for _ in _DOB_RE.finditer(text):
        add_alert(
            "dob",
            "high",
            "DOB: [REDACTED]",
            "Explicit Date of Birth detected; provide age in years instead of DOB.",
        )

    return alerts
