from __future__ import annotations

from unittest.mock import MagicMock, patch

from boss.adapters import (
    InvestigatorPort,
    KnowledgePort,
    RealInvestigatorAdapter,
    RealKnowledgeAdapter,
    alertmanager_to_incidents,
    create_default_adapters,
    resolve_service,
)
from boss.config import BossConfig
from boss.models import AlertmanagerAlert, AlertmanagerWebhookPayload
from boss.placeholders import StaticMockInvestigator, StaticMockKnowledge
from investigator.agent import InvestigationReport
from knowledge.agent import Citation, KnowledgeReport, RecommendedStep


def _cfg(use_placeholders: bool = False, investigator_mode: str = "deterministic") -> BossConfig:
    return BossConfig(
        pg_host="localhost",
        pg_port=5433,
        pg_db="fintech",
        pg_user="fintech",
        pg_password="fintech_dev_pass",
        pg_audit_dsn="postgresql://fintech:fintech_dev_pass@localhost:5433/fintech",
        redis_host="localhost",
        redis_port=6379,
        redis_url="redis://localhost:6379/0",
        investigator_mode=investigator_mode,
        use_placeholders=use_placeholders,
    )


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
    assert know_res.answer_found is True
    assert know_res.citations[0].source == "runbooks/db-pool-exhaustion.md"
    assert len(know_res.recommended_steps) >= 1
    assert any(step.needs_approval for step in know_res.recommended_steps)


def test_real_investigator_adapter_delegates_deterministic_and_llm() -> None:
    det_report = InvestigationReport(
        investigated_at="2026-12-21T08:00:00+00:00",
        mode="deterministic",
        alert_name="ServiceDown",
        service="payment-service",
        findings=["OOMKilled exit_code=137"],
        summary="payment-service crashed",
    )
    llm_report = InvestigationReport(
        investigated_at="2026-12-21T08:00:00+00:00",
        mode="llm",
        alert_name="ServiceDown",
        service="payment-service",
        findings=["OOMKilled"],
        summary="LLM verified OOMKilled",
        tool_trace=[{"tool": "check_docker_container", "args": {"service_or_container": "payment-service"}}],
    )

    with patch("investigator.agent.investigate", return_value=det_report) as mock_det:
        res_det = RealInvestigatorAdapter(mode="deterministic").investigate(
            alert_name="ServiceDown", service="payment-service", query_hint="exit 137"
        )
    mock_det.assert_called_once()
    assert res_det.mode == "deterministic"
    assert res_det.findings == ["OOMKilled exit_code=137"]

    with patch("investigator.agent.investigate_with_llm", return_value=llm_report) as mock_llm:
        res_llm = RealInvestigatorAdapter(mode="llm").investigate(
            alert_name="ServiceDown", service="payment-service", query_hint="exit 137"
        )
    mock_llm.assert_called_once()
    assert res_llm.mode == "llm"
    assert len(res_llm.tool_trace) == 1


def test_real_knowledge_adapter_maps_knowledge_report_and_reuses_singleton() -> None:
    fake_agent = MagicMock()
    fake_agent.answer.return_value = KnowledgeReport(
        answered_at="2026-12-21T08:00:00+00:00",
        question="refund returns 503",
        alert_name="HighHttp5xxRate",
        service="payment-service",
        answer_found=True,
        summary="Check ledger-service health.",
        recommended_steps=[
            RecommendedStep(
                instruction="Check ledger-service health endpoint.",
                command="curl -fsS http://localhost:8082/actuator/health",
                command_verified=True,
                command_adapted=True,
                needs_approval=False,
                citations=[Citation(source="runbooks/bad-deploy-error-spike.md", section="Fix")],
            )
        ],
        citations=[Citation(source="runbooks/bad-deploy-error-spike.md", section="Fix")],
        documents_used=["runbooks/bad-deploy-error-spike.md"],
        warnings=[],
    )

    with patch("knowledge.agent.KnowledgeAgent", return_value=fake_agent) as mock_cls:
        adapter = RealKnowledgeAdapter()
        res1 = adapter.search("refund returns 503", alert_name="HighHttp5xxRate", service="payment-service")
        res2 = adapter.search("second query", alert_name="HighHttp5xxRate", service="payment-service")

    mock_cls.assert_called_once()
    assert fake_agent.answer.call_count == 2
    assert res1.answer_found is True
    assert res1.recommended_steps[0].command_adapted is True
    assert res1.citations[0].source == "runbooks/bad-deploy-error-spike.md"
    assert res2.documents_used == ["runbooks/bad-deploy-error-spike.md"]


def test_create_default_adapters_respects_placeholder_flag() -> None:
    real_inv, real_know = create_default_adapters(_cfg(use_placeholders=False))
    mock_inv, mock_know = create_default_adapters(_cfg(use_placeholders=True))

    assert isinstance(real_inv, RealInvestigatorAdapter)
    assert isinstance(real_know, RealKnowledgeAdapter)
    assert isinstance(mock_inv, StaticMockInvestigator)
    assert isinstance(mock_know, StaticMockKnowledge)
