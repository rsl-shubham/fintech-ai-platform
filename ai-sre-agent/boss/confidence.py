from __future__ import annotations

from typing import Literal, Optional

from boss.config import BossConfig
from boss.models import DiagnosisDraft, InvestigatorResult, KnowledgeResult

ConfidenceBand = Literal["high", "medium", "low"]
RoutingAction = Literal["present_fix", "critic_loop", "escalate_to_human"]


def compute_confidence(
    investigator_result: Optional[InvestigatorResult],
    knowledge_result: Optional[KnowledgeResult],
    diagnosis: Optional[DiagnosisDraft],
    agent_errors: dict[str, str],
    cfg: BossConfig,
) -> tuple[float, ConfidenceBand, RoutingAction]:
    """Compute grounded diagnosis confidence (0.00-1.00) and routing decision."""
    inv_has_findings = bool(investigator_result and investigator_result.findings)
    inv_has_error = bool(agent_errors.get("investigator") or (investigator_result and investigator_result.errors))

    know_has_hits = bool(
        knowledge_result
        and knowledge_result.answer_found
        and (knowledge_result.citations or knowledge_result.recommended_steps)
    )
    know_has_error = bool(agent_errors.get("knowledge") or (knowledge_result and knowledge_result.errors))
    know_has_warnings = bool(knowledge_result and knowledge_result.warnings)
    know_has_missing = bool(knowledge_result and knowledge_result.missing_information.strip())

    evidence_score = 0.0
    if inv_has_findings:
        evidence_score += 0.35
        if investigator_result and investigator_result.summary and not inv_has_error:
            evidence_score += 0.10

    if know_has_hits:
        evidence_score += 0.35
        if knowledge_result and knowledge_result.recommended_steps and not know_has_error and not know_has_warnings:
            evidence_score += 0.10

    has_gaps = bool(diagnosis and diagnosis.evidence_gaps)
    if (
        inv_has_findings
        and know_has_hits
        and not inv_has_error
        and not know_has_error
        and not has_gaps
        and not know_has_missing
    ):
        evidence_score += 0.10

    if inv_has_error:
        evidence_score -= 0.20
    if know_has_error:
        evidence_score -= 0.20
    if know_has_warnings:
        evidence_score -= 0.05
    if know_has_missing:
        evidence_score -= 0.05

    evidence_score = max(0.0, min(1.0, evidence_score))
    llm_conf = diagnosis.llm_confidence if diagnosis is not None else 0.0

    if not inv_has_findings and not know_has_hits:
        score = min(0.45, round(0.55 * evidence_score + 0.45 * llm_conf, 4))
    else:
        score = round(max(0.0, min(1.0, 0.55 * evidence_score + 0.45 * llm_conf)), 4)

    if score >= cfg.high_confidence_threshold:
        return score, "high", "present_fix"
    if score >= cfg.medium_confidence_threshold:
        return score, "medium", "critic_loop"
    return score, "low", "escalate_to_human"
