import hashlib
import re
from decimal import ROUND_HALF_UP, Decimal

from near_zero_agent.models.field_semantics import (
    PRIVACY_NOTICE_KEY,
    is_current_location,
    is_privacy_notice_ack,
    is_terms_agreement,
)
from near_zero_agent.models.page import FormField
from near_zero_agent.models.workflow import FieldMapping

FUTURE_RETENTION_KEY = "future_opportunities_retention_max_years"
ROUTINE_PRIVACY_APPROVAL_KEY = "approve_routine_applicant_privacy_notices"
PRIVACY_CERTIFICATION_KEY = "certify_applicant_privacy_notice_sha256"
DEMOGRAPHIC_CONSENT_KEY = "consent_to_candidate_demographic_data_processing"


def is_future_opportunities_retention(field: FormField) -> bool:
    label = (field.label or "").casefold()
    return bool(
        field.input_type in {"radio_group", "select", "combobox"}
        and re.search(r"\b(?:retain|keep|store)\w*\b", label)
        and re.search(r"\b(?:future opportunities|future roles|other roles|talent pool)\b", label)
    )


def _retention_months(text: str) -> int | None:
    durations = re.findall(r"\b(\d{1,3})[- ]+(years?|months?)\b", text.casefold())
    return max(
        (int(amount) * (12 if unit.startswith("year") else 1) for amount, unit in durations),
        default=None,
    )


def _routine_privacy_approval(field: FormField) -> bool:
    label = " ".join((field.label or "").casefold().split()).lstrip("* ").strip()
    # The affirmative declaration must concern the applicant privacy notice itself.
    declaration = label.split(":", 1)[0].rstrip(".?")
    return bool(
        field.input_type in {"checkbox", "radio_group", "select", "combobox"}
        and re.fullmatch(
            r"(?:i certify that )?i have read and agree to (?:the )?(?:[a-z0-9& .'-]+ )?"
            r"(?:applicant|candidate|recruitment|job application) (?:data )?privacy (?:policy|notice)(?: below)?",
            declaration,
        )
        and not re.search(r"\b(?:advertis\w*|marketing|record\w*|sell\w*|sale|publish\w*)\b", label)
    )


def privacy_notice_fingerprint(field: FormField) -> str | None:
    label = " ".join((field.label or "").casefold().split())
    if not re.match(
        r"^\*?\s*i certify that i have read and agree to the applicant data privacy policy\b", label
    ):
        return None
    return hashlib.sha256(label.encode()).hexdigest()


def _demographic_consent(field: FormField) -> bool:
    label = (field.label or "").casefold()
    return bool(
        field.input_type == "checkbox"
        and re.search(r"\bconsent\b", label)
        and re.search(r"\bdemographic\b", label)
        and re.search(r"\b(?:responses|data|information|survey)\b", label)
        and re.search(r"\b(?:collect|store|process|use)\w*\b", label)
        and not re.search(
            r"\b(?:marketing|recording|shar\w*|sell\w*|sale|disclos\w*|"
            r"third[- ]part\w*|public\w*|publish\w*)\b",
            label,
        )
    )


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


def story_intent(field: FormField) -> str | None:
    if field.input_type not in {"textarea", "text"}:
        return None
    words = " ".join(re.findall(r"[a-z0-9]+", (field.label or "").casefold()))
    if required_answer_scope(field) == "ai_workflow":
        return "exact:" + words
    if not re.match(
        r"^(?:please )?(?:(?:tell us|describe|explain) about (?:a time|an example)|"
        r"(?:describe|share) (?:a time|an example)|give (?:us )?an example)",
        words,
    ):
        return None
    # Reuse this intent across equivalent wording only when the requested parts agree.
    if (
        "tool" in words
        and re.search(r"\b(?:misused|ignored|misuse|failed to use)\b", words)
        and re.search(r"\b(?:find|found|detect|detected|diagnose|diagnosed|identify)\b", words)
        and re.search(r"\b(?:change|changed|fix|fixed|address|addressed)\b", words)
        and not re.search(
            r"\b(?:metrics?|measur\w*|result|outcome|lessons?|which model|sdks?)\b", words
        )
    ):
        return "ai_tool_misuse_diagnosis_fix"
    return "exact:" + words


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


def add_rate_equivalents(profile: dict[str, str | bool]) -> None:
    """Derive equivalent gross rates using 2,080 hours and 12 months per year."""
    for key, value in list(profile.items()):
        match = re.fullmatch(r"annual_gross_salary_expectation_([a-z]{3})", key)
        if (
            match is None
            or not isinstance(value, str)
            or not re.fullmatch(r"\d+(?:\.\d{1,2})?", value)
        ):
            continue
        currency = match[1]
        if not _CURRENCY.fullmatch(currency.upper()):
            continue
        annual = Decimal(value)
        for period_key, units in (
            (f"hourly_rate_expectation_{currency}", 2080),
            (f"monthly_gross_salary_expectation_{currency}", 12),
        ):
            equivalent = (annual / units).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            profile.setdefault(period_key, str(equivalent))


def required_answer_scope(field: FormField) -> str | None:
    label = (field.label or "").casefold()
    if re.search(r"\bpermanent residence\b", label):
        return "permanent_residence"
    if re.search(r"\bpronouns?\b", label):
        return "pronouns"
    if re.search(r"\b(?:years?|months?)\b", label) and re.search(r"\bexperience\b", label):
        return "experience_duration"
    if re.search(r"\b(?:hourly (?:rate|pay|wage|salary|compensation)|per hour)\b", label):
        return "hourly"
    if re.search(r"\b(?:monthly (?:rate|pay|salary|compensation)|per month)\b", label):
        return "monthly"
    if re.search(r"\b(?:fixed[- ]term|contract)\b", label) and re.search(
        r"\b(?:comfortable|willing|accept)\b", label
    ):
        return "contract"
    if "tool" in label and re.search(r"\b(?:misused|ignored|misuse)\b", label):
        return "incident"
    if re.search(r"\bai[- ]assisted development\b", label) and re.search(
        r"\bday[- ]to[- ]day\b", label
    ):
        return "ai_workflow"
    return None


def supports_answer_scope(scope: str | None, key: str) -> bool:
    if scope == "permanent_residence":
        return {"permanent", "residence"} <= set(key.split("_"))
    if scope == "experience_duration":
        parts = set(key.split("_"))
        return "experience" in parts and bool({"years", "months"} & parts)
    if scope == "contract":
        return bool({"contract", "contracts"} & set(key.split("_")))
    if scope == "ai_workflow":
        return "ai" in key.split("_") and any(
            token in key.split("_") for token in ("workflow", "tools", "practice")
        )
    return scope is None or scope in key.split("_")


def allows_direct_answer(field: FormField, key: str) -> bool:
    """Require an explicitly named answer when the page asks for consent."""
    if is_terms_agreement(field):
        return False
    scope = required_answer_scope(field)
    if not supports_answer_scope(scope, key):
        return False
    if key == FUTURE_RETENTION_KEY or is_future_opportunities_retention(field):
        return key == FUTURE_RETENTION_KEY and is_future_opportunities_retention(field)
    if key == ROUTINE_PRIVACY_APPROVAL_KEY:
        return _routine_privacy_approval(field)
    if key == PRIVACY_CERTIFICATION_KEY or privacy_notice_fingerprint(field) is not None:
        return key == PRIVACY_CERTIFICATION_KEY and privacy_notice_fingerprint(field) is not None
    if key == DEMOGRAPHIC_CONSENT_KEY:
        return _demographic_consent(field)
    if is_privacy_notice_ack(field) or key == PRIVACY_NOTICE_KEY:
        return key == PRIVACY_NOTICE_KEY and is_privacy_notice_ack(field)
    label = (field.label or "").casefold()
    words = set(re.findall(r"[a-z]+", label))
    currencies = set(_CURRENCY.findall((field.label or "").upper()))
    if (
        currencies
        and (scope in {"hourly", "monthly"} or {"salary", "expectations"} <= words)
        and not currencies & set(key.upper().split("_"))
    ):
        return False
    if "referred" in words and "employee" in words and "employee" not in key.split("_"):
        return False
    if re.search(r"\bpreferred (?:first )?name\b", label):
        return key in {"preferred_name", "preferred_first_name"}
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
    if re.search(r"\bi (?:certify|attest)\b", label):
        return key.startswith(("certify_", "attest_"))
    if "consent" not in words:
        return True
    filler = {
        "i",
        "do",
        "you",
        "your",
        "to",
        "the",
        "for",
        "a",
        "an",
        "my",
        "this",
        "by",
        "checking",
        "box",
        "and",
        "above",
        "of",
    }
    return words - filler <= set(key.casefold().split("_"))


def profile_mapping(
    index: int, field: FormField, profile: dict[str, str | bool]
) -> FieldMapping | None:
    """Resolve standard questions with explicit profile data and observed options."""
    label = field.label or ""
    words = set(re.findall(r"[a-z]+", label.casefold()))
    fingerprint = privacy_notice_fingerprint(field)
    scope = required_answer_scope(field)
    if is_future_opportunities_retention(field):
        preference = profile.get(FUTURE_RETENTION_KEY)
        yes = [option for option in field.options if re.match(r"^yes\b", option, re.IGNORECASE)]
        no = [
            option
            for option in field.options
            if re.match(r"^no\b", option, re.IGNORECASE)
            and (
                option.casefold().strip(" .!?") in {"no", "no thanks", "no, thanks"}
                or re.search(r"\b(?:delete|do not retain|do not keep)\b", option, re.IGNORECASE)
            )
        ]
        if (
            not isinstance(preference, str)
            or not preference.isdigit()
            or len(yes) != 1
            or len(no) != 1
        ):
            return None
        offered = _retention_months(label)
        affirmative = _retention_months(yes[0])
        if int(preference) and (
            offered is None or (affirmative is not None and affirmative > offered)
        ):
            return None
        return FieldMapping(
            field_id=index,
            profile_key=FUTURE_RETENTION_KEY,
            true_option=yes[0],
            false_option=no[0],
        )
    if scope in {"hourly", "monthly"}:
        rates = [
            key
            for key, value in profile.items()
            if key.startswith(("hourly_rate_expectation_", "monthly_gross_salary_expectation_"))
            and isinstance(value, str)
            and value.strip()
            and allows_direct_answer(field, key)
        ]
        if field.input_type not in {"text", "textarea", "number"} or len(rates) != 1:
            return None
        key = rates[0]
    elif (
        scope == "contract"
        and re.search(r"\bfull[- ]time\b", label, re.IGNORECASE)
        and re.search(r"\bfixed[- ]term\b", label, re.IGNORECASE)
        and {option.casefold() for option in field.options} == {"yes", "no"}
        and isinstance(profile.get("accepts_full_time_fixed_term_contracts"), bool)
    ):
        return FieldMapping(
            field_id=index,
            profile_key="accepts_full_time_fixed_term_contracts",
            true_option=next(option for option in field.options if option.casefold() == "yes"),
            false_option=next(option for option in field.options if option.casefold() == "no"),
        )
    elif _routine_privacy_approval(field) and profile.get(ROUTINE_PRIVACY_APPROVAL_KEY) is True:
        key = ROUTINE_PRIVACY_APPROVAL_KEY
    elif fingerprint is not None and profile.get(PRIVACY_CERTIFICATION_KEY) == fingerprint:
        key = PRIVACY_CERTIFICATION_KEY
    elif is_current_location(field) and isinstance(profile.get("city"), str):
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
    elif _demographic_consent(field) and isinstance(profile.get(DEMOGRAPHIC_CONSENT_KEY), bool):
        key = DEMOGRAPHIC_CONSENT_KEY
    elif field.input_type == "checkbox" and "consent" in words:
        matching = [
            key
            for key, value in profile.items()
            if key.startswith("consent_")
            and isinstance(value, bool)
            and allows_direct_answer(field, key)
        ]
        if len(matching) != 1:
            return None
        key = matching[0]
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
    if key == FUTURE_RETENTION_KEY:
        if not isinstance(value, str) or not value.isdigit():
            return ""
        duration = _retention_months(field.label or "")
        return bool(int(value) and duration is not None and duration <= int(value) * 12)
    if key == PRIVACY_CERTIFICATION_KEY:
        fingerprint = privacy_notice_fingerprint(field)
        return True if fingerprint is not None and fingerprint == value else ""
    currency = key.rsplit("_", 1)[-1].upper()
    if (
        isinstance(value, str)
        and key.startswith(
            (
                "annual_gross_salary_expectation_",
                "hourly_rate_expectation_",
                "monthly_gross_salary_expectation_",
            )
        )
        and _CURRENCY.fullmatch(currency)
        and not _CURRENCY.search((field.label or "").upper())
        and field.input_type in {"text", "textarea"}
    ):
        return f"{value} {currency}"
    return value
