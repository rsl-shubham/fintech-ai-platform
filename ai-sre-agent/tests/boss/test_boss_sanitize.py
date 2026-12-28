"""Live evidence is cleaned before Boss sends it to an LLM. No services needed."""

from unittest.mock import patch

from boss.adapters import RealInvestigatorAdapter
from boss.sanitize import MAX_LIST_ITEMS, MAX_TEXT_CHARS, PAN_MASK, clean_evidence, mask_card_numbers, passes_luhn
from investigator.agent import InvestigationReport

VISA_TEST_CARD = "4111111111111111"          # a well-known test number that passes the Luhn check


def test_card_numbers_are_masked_with_or_without_separators():
    assert mask_card_numbers(f"card={VISA_TEST_CARD} ok") == f"card={PAN_MASK} ok"
    assert mask_card_numbers("pan 4111 1111 1111 1111 seen") == f"pan {PAN_MASK} seen"
    assert mask_card_numbers("pan 4111-1111-1111-1111") == f"pan {PAN_MASK}"


def test_numbers_that_are_not_card_numbers_stay():
    assert mask_card_numbers("id 4111111111111112") == "id 4111111111111112"      # fails the Luhn check
    assert mask_card_numbers("amount 10000500 minor") == "amount 10000500 minor"  # too short
    uuid = "0b4f1e2a-4111-1111-1111-111111111111"
    assert mask_card_numbers(uuid) == uuid                                           # part of a UUID


def test_unix_timestamps_stay_even_when_they_pass_the_luhn_check():
    # Unix times in nanoseconds (Loki's timestamp_ns) and milliseconds that pass the Luhn check:
    # the PCI end-to-end test masked two such timestamp_ns values by mistake
    for value in ("1798110799652237001", "1798110799655"):
        assert passes_luhn(value)
        line = f'"timestamp_ns":"{value}"'
        assert mask_card_numbers(line) == line
    # a card number written without separators is still masked
    assert mask_card_numbers("4111111111111111") == PAN_MASK


def test_secrets_are_removed_and_size_is_limited():
    evidence = {
        "errors": {"db": "connection failed for password=pg-secret"},
        "logs": {"payment-service": [{"message": "x" * (MAX_TEXT_CHARS + 50)}] * (MAX_LIST_ITEMS + 5)},
        "metrics": {"heap": 0.94},
    }
    cleaned = clean_evidence(evidence, secrets=["pg-secret", None])

    assert cleaned["errors"]["db"] == "connection failed for password=***"
    lines = cleaned["logs"]["payment-service"]
    assert len(lines) == MAX_LIST_ITEMS + 1 and lines[-1] == "[5 more items left out]"
    assert lines[0]["message"].endswith("[cut, 50 more characters]")
    assert cleaned["metrics"]["heap"] == 0.94


def test_real_investigator_adapter_cleans_the_report():
    report = InvestigationReport(
        investigated_at="2026-12-22T08:00:00+00:00",
        alert_name="PciPanViolationDetected",
        service="payment-service",
        findings=[f"Log line contains {VISA_TEST_CARD}"],
        summary="PAN found",
        logs={"error_logs": {"payment-service": [{"message": f"refund for card {VISA_TEST_CARD}"}]}},
        errors={"db_outbox": "password pg-secret rejected"},
    )
    with patch("investigator.agent.investigate", return_value=report):
        result = RealInvestigatorAdapter(secrets=["pg-secret"]).investigate(alert_name="PciPanViolationDetected")

    text = result.model_dump_json()
    assert VISA_TEST_CARD not in text and "pg-secret" not in text
    assert result.findings == [f"Log line contains {PAN_MASK}"]
