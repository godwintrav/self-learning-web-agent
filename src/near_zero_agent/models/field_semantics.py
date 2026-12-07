import re

from near_zero_agent.models.page import FormField

PRIVACY_NOTICE_KEY = "acknowledge_candidate_privacy_notice"

_CURRENT_LOCATION = re.compile(
    r"^(?:what(?:'s| is) your |where is your )?(?:current location|location \(city\))[?*\s]*$",
    re.IGNORECASE,
)
_PRIVACY_ACK = re.compile(r"\bcandidate privacy notice acknowledg(?:e)?ment\s*\*?$", re.IGNORECASE)


def is_current_location(field: FormField) -> bool:
    return bool(_CURRENT_LOCATION.fullmatch(field.label or ""))


def is_privacy_notice_ack(field: FormField) -> bool:
    label = field.label or ""
    return bool(
        _PRIVACY_ACK.search(label.strip())
        and not re.search(r"\b(consent|marketing|recording|sharing)\b", label, re.IGNORECASE)
    )


def is_terms_agreement(field: FormField) -> bool:
    return field.input_type == "checkbox" and bool(
        re.search(
            r"\b(?:agree|accept)\b.{0,60}\bterms (?:and conditions|of (?:use|service))\b",
            " ".join((field.label or "").casefold().split()),
        )
    )
