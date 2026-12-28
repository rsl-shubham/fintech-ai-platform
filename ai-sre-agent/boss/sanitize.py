"""
Cleans live evidence before Boss sends it to an LLM.

The Investigator reads real logs, database rows and container output. Before that data
goes into a prompt (on the Gemini free tier, Google may use prompts to improve its
products), we:
  1. mask card numbers (PAN): 13-19 digits that pass the Luhn check, the same rule as
     payment-service's PciScanner
  2. remove passwords and API keys, for example from a connection error
  3. limit the size: long texts are cut, and long lists keep only their first items
"""

from __future__ import annotations

import re
from typing import Any, Iterable

PAN_MASK = "<PAN_REDACTED>"
SECRET_MASK = "***"
MAX_TEXT_CHARS = 1000      # one log line, stack trace or error message
MAX_LIST_ITEMS = 20        # for example log lines per service

# Same pattern as PciScanner.java: 13-19 digits, optionally separated by spaces or hyphens,
# not inside a longer number, a hex string or a UUID
PAN_CANDIDATE = re.compile(r"(?<![0-9a-fA-F-])(?:\d[ -]?){12,18}\d(?![0-9a-fA-F-])")


def passes_luhn(digits: str) -> bool:
    """The checksum every real card number passes."""
    total = 0
    for position, char in enumerate(reversed(digits)):
        digit = int(char)
        if position % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


# Unix times in milliseconds, microseconds or nanoseconds (13, 16 or 19 digits, today starting with 1),
# such as Loki's timestamp_ns. About 1 in 10 of them passes the Luhn check by chance, but they are
# not card numbers: card numbers start with 2-6 (Mastercard, Amex, Visa, Discover...).
UNIX_TIME = re.compile(r"1\d{12}|1\d{15}|1\d{18}")


def mask_card_numbers(text: str) -> str:
    def replace(match: re.Match) -> str:
        raw = match.group()
        digits = raw.replace(" ", "").replace("-", "")
        if raw == digits and UNIX_TIME.fullmatch(digits):
            return raw
        return PAN_MASK if passes_luhn(digits) else raw

    return PAN_CANDIDATE.sub(replace, text)


def clean_text(text: str, secrets: Iterable[str] = ()) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, SECRET_MASK)
    text = mask_card_numbers(text)
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + f"... [cut, {len(text) - MAX_TEXT_CHARS} more characters]"
    return text


def clean_evidence(value: Any, secrets: Iterable[str] = ()) -> Any:
    """Clean every text inside dicts and lists. Numbers and other values stay as they are."""
    secrets = [s for s in secrets if s]
    if isinstance(value, str):
        return clean_text(value, secrets)
    if isinstance(value, dict):
        return {key: clean_evidence(item, secrets) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        items = [clean_evidence(item, secrets) for item in value[:MAX_LIST_ITEMS]]
        if len(value) > MAX_LIST_ITEMS:
            items.append(f"[{len(value) - MAX_LIST_ITEMS} more items left out]")
        return items
    return value
