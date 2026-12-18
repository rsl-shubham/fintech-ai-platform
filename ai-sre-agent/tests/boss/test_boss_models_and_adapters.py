from __future__ import annotations

from boss.adapters import (
    InvestigatorPort,
    KnowledgePort,
    alertmanager_to_incidents,
    resolve_service,
)
from boss.models import AlertmanagerAlert, AlertmanagerWebhookPayload
from boss.placeholders import StaticMockInvestigator, StaticMockKnowledge


def test_resolve_service_from_labels_instance_and_alert_defaults() -> None:
    assert resolve_service(labels={"application": "ledger-service"}) == "ledger-service"
    assert resolve_service(alert_name="ServiceDown", labels={"instance": "host.docker.internal:8081"}) == "payment-service"
    assert resolve_service(alert_name="ServiceDown", labels={"instance": "clearing-service:8083"}) == "clearing-service"
    assert resolve_service(alert_name="LedgerImbalanceDetected", labels={}) == "ledger-service"
    assert resolve_service(text_hint="timeout in clearing-service consumer") == "clearing-service"
    assert resolve_service(alert_name="ServiceDown", labels={"instance": "unknown:9999"}) is None


def test_alertmanager_to_incidents_splits_firing_and_resolved() -> None:
    payload = AlertmanagerWebhookPayload(
        status="firing",
        commonLabels={"severity": "critical"},
        alerts=[
            AlertmanagerAlert(
                status="firing",
                fingerprint="fp-oom-1",
                labels={"alertname": "ServiceDown", "instance": "host.docker.internal:8081"},
                annotations={"summary": "Service down", "description": "Cannot scrape 8081"},
            ),
            AlertmanagerAlert(
                status="resolved",
                fingerprint="fp-old-2",
                labels={"alertname": "HighHttp5xxRate", "application": "ledger-service"},
            ),
        ],
    )

    firing, resolved = alertmanager_to_incidents(payload)

    assert len(firing) == 1
    assert len(resolved) == 1
    inc = firing[0]
    assert inc.source == "alertmanager"
    assert inc.alert_name == "ServiceDown"
    assert inc.service == "payment-service"
    assert inc.severity == "critical"
    assert inc.fingerprint == "fp-oom-1"
    assert "Service down" in inc.query_hint


def test_static_mock_placeholders_satisfy_protocols() -> None:
    inv = StaticMockInvestigator()
    know = StaticMockKnowledge()

    assert isinstance(inv, InvestigatorPort)
    assert isinstance(know, KnowledgePort)

    inv_res = inv.investigate(alert_name="HikariPoolExhaustionPending")
    know_res = know.search(query="HikariCP pool exhausted", alert_name="HikariPoolExhaustionPending")

    assert inv_res.service == "payment-service"
    assert len(inv_res.findings) >= 1
    assert know_res.chunks[0].doc_path == "runbooks/db-pool-exhaustion.md"
    assert len(know_res.recommended_steps) >= 1
    assert len(know_res.citations) == 1
