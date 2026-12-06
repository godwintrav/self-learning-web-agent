import re

from near_zero_agent.models.field_semantics import (
    PRIVACY_NOTICE_KEY,
    is_current_location,
    is_privacy_notice_ack,
)
from near_zero_agent.models.page import FormField
from near_zero_agent.models.workflow import FieldMapping

# Drafts are reserved for factual experience questions. Preferences and
# attestations require a direct profile value.
_CURRENCY = re.compile(r"\b(?:CAD|PLN|USD|EUR|GBP|AUD|NZD|CHF|INR|JPY|NGN)\b")
_DOMAIN_FACTORS = re.compile(r"\b(banking|finance|avaloq)\b", re.IGNORECASE)
_EXPERIENCE = re.compile(
    r"\b(experience|background|skills|projects?|accomplishments?|achievements?)\b", re.IGNORECASE
)
_NARRATIVE = re.compile(r"\b(describe|summari[sz]e|tell us|share|give an example)\b", re.IGNORECASE)
_EXPLICIT = re.compile(
    r"\b(eligibility|authori[sz](?:ed|ation)|sponsor(?:ship)?|salary|compensation|"
    r"consent|acknowledg\w*|certify|attest\w*|agree|years|how many|willing|available)\b",
    re.IGNORECASE,
)


def can_draft(field: FormField) -> bool:
    label = field.label or ""
    return bool(
        field.input_type in {"textarea", "text"}
        and _EXPERIENCE.search(label)
        and _NARRATIVE.search(label)
        and not _EXPLICIT.search(label)
    )


def draft_answer(field: FormField, keys: list[str], profile: dict[str, str | bool]) -> str:
    if not can_draft(field) or not 1 <= len(keys) <= 3 or len(set(keys)) != len(keys):
        raise ValueError("This field needs an explicit profile answer.")
    domain = {word.casefold() for word in _DOMAIN_FACTORS.findall(field.label or "")}
    source_terms = set(re.findall(r"[a-z]+", " ".join(keys).casefold()))
    if domain and not domain & source_terms:
        raise ValueError("This question needs experience facts for the named domain.")
    sentences = []
    for key in keys:
        value = profile.get(key)
        if not key.startswith("fact_") or not isinstance(value, str) or not value.strip():
            raise ValueError(f"The profile needs the supplied fact {key}.")
        sentences.append(value.strip())
    return " ".join(sentences)


def allows_direct_answer(field: FormField, key: str) -> bool:
    """Require an explicitly named answer when the page asks for consent."""
    if is_privacy_notice_ack(field) or key == PRIVACY_NOTICE_KEY:
        return key == PRIVACY_NOTICE_KEY and is_privacy_notice_ack(field)
    label = (field.label or "").casefold()
    words = set(re.findall(r"[a-z]+", label))
    currencies = set(_CURRENCY.findall((field.label or "").upper()))
    if (
        currencies
        and "salary" in words
        and "expectations" in words
        and not currencies & set(key.upper().split("_"))
    ):
        return False
    if "referred" in words and "employee" in words and "employee" not in key.split("_"):
        return False
    if {"gender", "identity"} <= words:
        return key == "gender_identity"
    if "sponsorship" in words:
        if "sponsorship" not in key.split("_"):
            return False
        _, separator, jurisdiction = key.partition("_in_")
        if separator and not set(jurisdiction.split("_")) <= words:
            return False
    if {"marked", "sender", "safe"} <= words:
        return key == "marked_recruiting_sender_safe"
    if "consent" not in words:
        return True
    filler = {"i", "do", "you", "your", "to", "the", "for", "a", "an", "my", "this"}
    return words - filler <= set(key.casefold().split("_"))


def profile_mapping(
    index: int, field: FormField, profile: dict[str, str | bool]
) -> FieldMapping | None:
    """Resolve standard questions with explicit profile data and observed options."""
    label = field.label or ""
    words = set(re.findall(r"[a-z]+", label.casefold()))
    if is_current_location(field) and isinstance(profile.get("city"), str):
        key = "city"
    elif (
        {"gender", "identity"} <= words
        and isinstance(profile.get("gender_identity"), str)
        and field.options.count(profile["gender_identity"]) == 1
    ):
        key = "gender_identity"
    elif (
        {"currently", "living", "canada"} <= words
        and ("us" in words or "usa" in words)
        and isinstance(profile.get("country"), str)
        and profile["country"] in field.options
    ):
        key = "country"
    elif (
        ("timezone" in words or {"time", "zone"} <= words)
        and isinstance(profile.get("time_zone"), str)
        and field.input_type == "radio_group"
    ):
        key = "time_zone"
    elif {"salary", "expectations"} <= words and not _CURRENCY.search(label.upper()):
        salary_keys = [
            key
            for key, value in profile.items()
            if key.startswith("annual_gross_salary_expectation_")
            and _CURRENCY.fullmatch(key.rsplit("_", 1)[-1].upper())
            and isinstance(value, str)
            and value.strip()
        ]
        if field.input_type not in {"text", "textarea"} or len(salary_keys) != 1:
            return None
        key = salary_keys[0]
    elif (
        is_privacy_notice_ack(field)
        and profile.get(PRIVACY_NOTICE_KEY) is True
        and field.options == ["Acknowledge"]
    ):
        return FieldMapping(
            field_id=index,
            profile_key=PRIVACY_NOTICE_KEY,
            true_option="Acknowledge",
            false_option=None,
        )
    else:
        return None
    return FieldMapping(field_id=index, profile_key=key, true_option=None, false_option=None)


def direct_answer(field: FormField, key: str, profile: dict[str, str | bool]) -> str | bool:
    value = profile[key]
    currency = key.rsplit("_", 1)[-1].upper()
    if (
        isinstance(value, str)
        and key.startswith("annual_gross_salary_expectation_")
        and _CURRENCY.fullmatch(currency)
        and not _CURRENCY.search((field.label or "").upper())
        and field.input_type in {"text", "textarea"}
    ):
        return f"{value} {currency}"
    return value
