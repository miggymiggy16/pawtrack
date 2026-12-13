import re
from functools import lru_cache

import phonenumbers
from phonenumbers import PhoneNumberFormat, PhoneNumberType


PHONE_COUNTRY_REGIONS = phonenumbers.SUPPORTED_REGIONS
PHONE_INPUT_RE = re.compile(r"^[+0-9().\-\s]+$")


@lru_cache(maxsize=1)
def phone_country_choices():
    return [
        [region, phonenumbers.country_code_for_region(region)]
        for region in sorted(PHONE_COUNTRY_REGIONS)
    ]


def normalize_phone(value, region="PH"):
    value = (value or "").strip()
    region = (region or "PH").upper()
    if not value:
        return ""
    if region not in PHONE_COUNTRY_REGIONS or not PHONE_INPUT_RE.fullmatch(value):
        return None
    try:
        number = phonenumbers.parse(value, region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(number):
        return None
    return phonenumbers.format_number(number, PhoneNumberFormat.E164)


def phone_input_details(value, default_region="PH"):
    default_region = (default_region or "PH").upper()
    if default_region not in PHONE_COUNTRY_REGIONS:
        default_region = "PH"
    value = (value or "").strip()
    if not value:
        return default_region, ""
    try:
        number = phonenumbers.parse(value, default_region)
    except phonenumbers.NumberParseException:
        return default_region, value
    if not phonenumbers.is_valid_number(number):
        return default_region, value
    region = phonenumbers.region_code_for_number(number)
    if region not in PHONE_COUNTRY_REGIONS:
        region = default_region
    formatted = phonenumbers.format_number(number, PhoneNumberFormat.INTERNATIONAL)
    return region, formatted.split(" ", 1)[1]


@lru_cache(maxsize=1)
def phone_examples():
    examples = {}
    for region in PHONE_COUNTRY_REGIONS:
        number = phonenumbers.example_number_for_type(region, PhoneNumberType.MOBILE)
        if number:
            formatted = phonenumbers.format_number(
                number, PhoneNumberFormat.INTERNATIONAL)
            examples[region] = formatted.split(" ", 1)[1]
    return examples
