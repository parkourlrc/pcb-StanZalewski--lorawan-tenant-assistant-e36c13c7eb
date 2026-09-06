import re


def normalize_phone(raw: str) -> str:
    """Digits-only phone number, no leading '+', for consistent matching
    between web-form input and Meta's webhook 'from' (wa_id) field."""
    return re.sub(r"\D", "", raw or "")
