from __future__ import annotations

import json
from typing import Optional

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from boss.llm import invoke_structured_llm
from boss.models import (
    CriticEvaluation,
    DiagnosisDraft,
    IncidentInput,
    InvestigatorResult,
    KnowledgeResult,
)

_CRITIC_SYSTEM_PROMPT = """You are the Boss Agent Critic in an AI SRE triage system.
Review the incident context, Investigator evidence, Knowledge runbook chunks, and the draft diagnosis.
Your job:
1. Check whether key live signals, Knowledge missing_information/warnings, or runbook steps are missing or contradictory.
2. If gaps exist that can be resolved by another pass, set has_gaps=true and propose refined follow_up_investigator_hint and/or follow_up_knowledge_query that differ from the current queries.
3. If the evidence is already sufficient or no better follow-up query would help, set has_gaps=false."""


def evaluate_with_critic(
    llm: BaseChatModel,
    incident: IncidentInput,
    investigator_result: Optional[InvestigatorResult],
    knowledge_result: Optional[KnowledgeResult],
    diagnosis: DiagnosisDraft,
    current_investigator_hint: str,
    current_knowledge_query: str,
) -> CriticEvaluation:
    """Ask the Critic LLM to identify gaps/contradictions and propose refined queries."""
    payload = {
        "incident": incident.model_dump(exclude={"raw_alert"}),
        "current_investigator_hint": current_investigator_hint,
        "current_knowledge_query": current_knowledge_query,
        "investigator_result": investigator_result.model_dump() if investigator_result else None,
        "knowledge_result": knowledge_result.model_dump() if knowledge_result else None,
        "draft_diagnosis": diagnosis.model_dump(),
    }
    messages = [
        SystemMessage(content=_CRITIC_SYSTEM_PROMPT),
        HumanMessage(
            content=(
                "Evaluate this SRE triage round and return CriticEvaluation JSON:\n"
                f"{json.dumps(payload, default=str)}"
            )
        ),
    ]
    return invoke_structured_llm(llm, messages, CriticEvaluation)
