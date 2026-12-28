#!/usr/bin/env python3
"""Continuous traffic & fault generator for the Fintech AI SRE microservices.

Sends one request (or short lifecycle step) every second across payment-service,
ledger-service, and clearing-service through Nginx (:80), mixing normal successes
and intentional failure cases to populate Loki logs, Prometheus metrics, and DB rows.

Examples:
    python3 scripts/traffic_generator.py
    python3 scripts/traffic_generator.py --interval 1.0 --failure-rate 0.35 --count 30
"""

from __future__ import annotations

import argparse
import json
import random
import signal
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

MERCHANTS = ("zomato", "swiggy", "flipkart-intl")
VALID_IBANS = ("DE89370400440532013000", "GB29NWBK60161331926819")


def _http_json(
    method: str,
    url: str,
    payload: Optional[dict[str, Any]] = None,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, Any]]:
    """Send an HTTP request and return (status_code, parsed_json_or_raw)."""
    request_headers = {"Accept": "application/json"}
    if headers:
        request_headers.update(headers)

    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        request_headers["Content-Type"] = "application/json"

    request = urllib.request.Request(url=url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return response.status, _parse_response_body(raw)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        return err.code, _parse_response_body(raw)
    except urllib.error.URLError as err:
        return 0, {"error": str(err.reason)}


def _parse_response_body(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"data": parsed}
    except ValueError:
        return {"raw": raw[:200]}


def _run_success_action(base_url: str, rng: random.Random) -> tuple[str, int, str]:
    choice = rng.choice(
        [
            "payment_authorize_capture",
            "merchant_and_reconcile",
            "settlement_run",
            "clearing_accept",
            "ledger_balanced_entry",
        ]
    )
    merchant = rng.choice(MERCHANTS)
    correlation_id = f"sim-{uuid.uuid4().hex[:10]}"

    if choice == "payment_authorize_capture":
        amount = rng.choice([5000, 12500, 25000])
        status, body = _http_json(
            "POST",
            f"{base_url}/api/v1/payments/authorize",
            payload={
                "merchantId": merchant,
                "amountMinor": amount,
                "currency": "INR",
                "cardToken": f"tok_visa_{rng.randint(1000, 9999)}",
            },
            headers={
                "Idempotency-Key": f"sim-{uuid.uuid4()}",
                "X-Correlation-Id": correlation_id,
            },
        )
        payment_id = body.get("id")
        if status in (200, 201) and payment_id:
            cap_status, _ = _http_json(
                "POST",
                f"{base_url}/api/v1/payments/{payment_id}/capture",
                headers={"X-Correlation-Id": correlation_id},
            )
            return "payment_auth_capture", cap_status, f"merchant={merchant} id={payment_id}"
        return "payment_authorize", status, str(body.get("error") or body.get("message") or "")

    if choice == "merchant_and_reconcile":
        merchant_status, _ = _http_json("GET", f"{base_url}/api/v1/merchants/{merchant}")
        reconciliation_status, body = _http_json("GET", f"{base_url}/api/v1/ledger/reconcile")
        return (
            "merchant_reconcile",
            reconciliation_status if merchant_status == 200 else merchant_status,
            f"merchant={merchant} balanced={body.get('balanced')}",
        )

    if choice == "settlement_run":
        settle_merchant = rng.choice(("zomato", "swiggy"))
        amount = rng.choice([10000, 15000, 20000])
        status, body = _http_json(
            "POST",
            f"{base_url}/api/v1/settlements/run",
            payload={
                "merchantId": settle_merchant,
                "currency": "INR",
                "settlementWindow": "Tp+1",
                "grossAmountMinor": amount,
                "feeBps": 150,
            },
            headers={"X-Correlation-Id": correlation_id},
        )
        return "settlement_run", status, f"merchant={settle_merchant} batch={body.get('id')}"

    if choice == "clearing_accept":
        amount = rng.choice(["100.00", "250.50", "499.00"])
        status, body = _http_json(
            "POST",
            f"{base_url}/api/v1/clearing/send",
            payload={
                "merchantId": merchant,
                "currency": "INR",
                "debtorName": "Fintech Clearing Hub",
                "debtorIban": rng.choice(VALID_IBANS),
                "declaredControlSum": float(amount),
                "transactions": [
                    {
                        "endToEndId": f"E2E-{uuid.uuid4().hex[:8]}",
                        "amount": float(amount),
                        "creditorIban": rng.choice(VALID_IBANS),
                    }
                ],
            },
            headers={"X-Correlation-Id": correlation_id},
        )
        return "clearing_accept", status, f"msgId={body.get('msgId')} status={body.get('status')}"

    # ledger_balanced_entry
    amount = rng.choice([2500, 7500, 15000])
    tx_id = str(uuid.uuid4())
    status, _ = _http_json(
        "POST",
        f"{base_url}/api/v1/ledger/entries",
        payload={
            "transactionId": tx_id,
            "currency": "INR",
            "description": "Traffic simulator balanced posting",
            "lines": [
                {
                    "accountCode": "CUST-SIM-001",
                    "accountType": "CUSTOMER",
                    "merchantId": merchant,
                    "entryType": "DEBIT",
                    "amountMinor": amount,
                },
                {
                    "accountCode": f"ESCROW-{merchant.upper()}",
                    "accountType": "MERCHANT_ESCROW",
                    "merchantId": merchant,
                    "entryType": "CREDIT",
                    "amountMinor": amount,
                },
            ],
        },
        headers={"X-Correlation-Id": correlation_id},
    )
    return "ledger_balanced_entry", status, f"tx={tx_id[:8]} amount={amount}"


def _run_failure_action(base_url: str, rng: random.Random) -> tuple[str, int, str]:
    choice = rng.choice(
        [
            "payment_raw_pan_400",
            "payment_not_found_404",
            "settlement_unknown_merchant_422",
            "ledger_imbalance_422",
            "clearing_am17_422",
            "clearing_rr05_422",
            "pci_scan_violation",
        ]
    )
    correlation_id = f"err-{uuid.uuid4().hex[:10]}"

    if choice == "payment_raw_pan_400":
        status, body = _http_json(
            "POST",
            f"{base_url}/api/v1/payments/authorize",
            payload={
                "merchantId": "zomato",
                "amountMinor": 1000,
                "currency": "INR",
                "cardToken": "4111111111111111",
            },
            headers={"Idempotency-Key": f"err-{uuid.uuid4()}", "X-Correlation-Id": correlation_id},
        )
        return "fail_raw_pan", status, str(body.get("error") or "")

    if choice == "payment_not_found_404":
        missing_id = str(uuid.uuid4())
        status, body = _http_json("GET", f"{base_url}/api/v1/payments/{missing_id}")
        return "fail_payment_404", status, str(body.get("error") or f"missing={missing_id[:8]}")

    if choice == "settlement_unknown_merchant_422":
        status, body = _http_json(
            "POST",
            f"{base_url}/api/v1/settlements/run",
            payload={
                "merchantId": f"unknown-{uuid.uuid4().hex[:6]}",
                "currency": "INR",
                "settlementWindow": "Tp+1",
                "grossAmountMinor": 5000,
            },
            headers={"X-Correlation-Id": correlation_id},
        )
        return "fail_unknown_merchant", status, str(body.get("error") or "")

    if choice == "ledger_imbalance_422":
        tx_id = str(uuid.uuid4())
        status, body = _http_json(
            "POST",
            f"{base_url}/api/v1/ledger/entries",
            payload={
                "transactionId": tx_id,
                "currency": "INR",
                "description": "Simulated imbalanced entry",
                "lines": [
                    {
                        "accountCode": "CUST-SIM-001",
                        "accountType": "CUSTOMER",
                        "merchantId": "zomato",
                        "entryType": "DEBIT",
                        "amountMinor": 5000,
                    },
                    {
                        "accountCode": "ESCROW-ZOMATO",
                        "accountType": "MERCHANT_ESCROW",
                        "merchantId": "zomato",
                        "entryType": "CREDIT",
                        "amountMinor": 4500,
                    },
                ],
            },
            headers={"X-Correlation-Id": correlation_id},
        )
        return "fail_ledger_imbalance", status, str(body.get("error") or "")

    if choice == "clearing_am17_422":
        status, body = _http_json(
            "POST",
            f"{base_url}/api/v1/clearing/send",
            payload={
                "merchantId": "zomato",
                "currency": "INR",
                "debtorName": "Fintech Clearing Hub",
                "debtorIban": "DE89370400440532013000",
                "declaredControlSum": 999.00,
                "transactions": [
                    {
                        "endToEndId": f"E2E-{uuid.uuid4().hex[:8]}",
                        "amount": 100.00,
                        "creditorIban": "GB29NWBK60161331926819",
                    }
                ],
            },
            headers={"X-Correlation-Id": correlation_id},
        )
        return "fail_clearing_am17", status, f"code={body.get('rejectionCode')}"

    if choice == "clearing_rr05_422":
        status, body = _http_json(
            "POST",
            f"{base_url}/api/v1/clearing/send",
            payload={
                "merchantId": "swiggy",
                "currency": "INR",
                "debtorName": "Fintech Clearing Hub",
                "debtorIban": "INVALID-IBAN",
                "declaredControlSum": 100.00,
                "transactions": [
                    {
                        "endToEndId": f"E2E-{uuid.uuid4().hex[:8]}",
                        "amount": 100.00,
                        "creditorIban": "GB29NWBK60161331926819",
                    }
                ],
            },
            headers={"X-Correlation-Id": correlation_id},
        )
        return "fail_clearing_rr05", status, f"code={body.get('rejectionCode')}"

    # pci_scan_violation
    status, body = _http_json(
        "POST",
        f"{base_url}/api/v1/compliance/pci-scan",
        payload={"source": "traffic-simulator", "content": "pan=4111-1111-1111-1111"},
    )
    return "fail_pci_scan", status, f"findings={body.get('findingsCount')}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate continuous traffic & random failures across fintech services.")
    parser.add_argument("--base-url", default="http://localhost:80", help="Nginx edge base URL (default: http://localhost:80)")
    parser.add_argument("--interval", type=float, default=1.0, help="Seconds between iterations (default: 1.0)")
    parser.add_argument("--failure-rate", type=float, default=0.30, help="Probability of a failure call [0.0..1.0] (default: 0.30)")
    parser.add_argument("--count", type=int, default=0, help="Number of iterations to run (0 = run until Ctrl+C)")
    parser.add_argument("--seed", type=int, default=None, help="Optional random seed for repeatable runs")
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    rng = random.Random(args.seed)
    running = True

    def _stop(_sig: int, _frame: Any) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    stats = {"total": 0, "success": 0, "failure_expected": 0, "network_or_5xx": 0}
    print(f"Starting traffic generator -> {base_url} (interval={args.interval}s, failure_rate={args.failure_rate:.0%})")
    print("Press Ctrl+C to stop.\n", flush=True)

    while running and (args.count == 0 or stats["total"] < args.count):
        tick_start = time.monotonic()
        is_failure = rng.random() < args.failure_rate
        if is_failure:
            action, status, detail = _run_failure_action(base_url, rng)
        else:
            action, status, detail = _run_success_action(base_url, rng)

        elapsed_ms = (time.monotonic() - tick_start) * 1000
        stats["total"] += 1
        if status == 0 or status >= 500:
            stats["network_or_5xx"] += 1
        elif is_failure:
            stats["failure_expected"] += 1
        else:
            stats["success"] += 1

        timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        kind = "FAIL" if is_failure else "OK  "
        print(f"[{timestamp}] {kind} | {action:<22} | HTTP {status:<3} | {elapsed_ms:6.1f}ms | {detail}", flush=True)

        sleep_for = max(0.0, args.interval - (time.monotonic() - tick_start))
        if sleep_for > 0 and running and (args.count == 0 or stats["total"] < args.count):
            time.sleep(sleep_for)

    print(
        f"\nStopped. total={stats['total']} success={stats['success']} "
        f"simulated_failures={stats['failure_expected']} network_or_5xx={stats['network_or_5xx']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
