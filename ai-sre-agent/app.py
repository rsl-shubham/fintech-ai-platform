from __future__ import annotations

import os
from typing import Any, Optional

import httpx
import streamlit as st

BOSS_API_URL = os.getenv("BOSS_API_URL", "http://localhost:8090").rstrip("/")

ALERT_OPTIONS = (
    "",
    "ServiceDown",
    "HikariPoolExhaustionPending",
    "LedgerImbalanceDetected",
    "ClearingDlqPileup",
    "HighHttp5xxRate",
    "HighJvmHeapUsage",
    "Iso20022RejectionSpike",
    "PciPanViolationDetected",
)
SERVICE_OPTIONS = ("", "payment-service", "ledger-service", "clearing-service")


def _request_json(
    method: str,
    path: str,
    *,
    params: Optional[dict[str, Any]] = None,
    payload: Optional[dict[str, Any]] = None,
) -> tuple[Optional[Any], Optional[str]]:
    """Return the Boss response or an error to display. Investigations can take longer than reads."""
    timeout = 60.0 if method == "POST" else 15.0
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.request(method, f"{BOSS_API_URL}{path}", params=params, json=payload)
            response.raise_for_status()
            return response.json(), None
    except (httpx.HTTPError, ValueError) as error:
        return None, str(error)


def _render_knowledge_section(knowledge: dict[str, Any]) -> None:
    st.markdown(f"**Answer found:** `{knowledge.get('answer_found', False)}`")
    if knowledge.get("summary"):
        st.write(knowledge["summary"])
    if knowledge.get("missing_information"):
        st.warning(f"Missing information: {knowledge['missing_information']}")
    for warn in knowledge.get("warnings") or []:
        st.warning(warn)

    steps = knowledge.get("recommended_steps") or []
    for idx, step in enumerate(steps, start=1):
        badges: list[str] = []
        if step.get("needs_approval"):
            badges.append("NEEDS HUMAN APPROVAL")
        if step.get("command"):
            if step.get("command_verified") is True:
                badges.append("adapted cmd" if step.get("command_adapted") else "verified cmd")
            elif step.get("command_verified") is False:
                badges.append("UNVERIFIED CMD")
        badge_str = f" _({', '.join(badges)})_" if badges else ""
        st.markdown(f"{idx}. {step.get('instruction', '')}{badge_str}")
        if step.get("command"):
            st.code(step["command"], language="bash")
        citations = step.get("citations") or []
        if citations:
            st.caption("Sources: " + "; ".join(f"{c['source']} / {c['section']}" for c in citations))


def main() -> None:
    st.set_page_config(page_title="Fintech AI SRE — Boss Dashboard", layout="wide")
    st.title("Fintech AI SRE — Boss Agent Dashboard")

    with st.sidebar:
        st.header("Boss Server")
        health, health_error = _request_json("GET", "/health")
        if health:
            st.success(f"Online ({BOSS_API_URL})")
        else:
            st.error(f"Offline ({BOSS_API_URL}): {health_error}")

        st.divider()
        st.subheader("New Ad-Hoc Investigation")
        with st.form("new_incident_form"):
            alert_name = st.selectbox("Alert Name (optional)", ALERT_OPTIONS)
            service = st.selectbox("Service (optional)", SERVICE_OPTIONS)
            query_hint = st.text_area(
                "Error Log Snippet / Hint",
                placeholder="Paste error log or describe the symptom...",
                height=100,
            )
            submitted = st.form_submit_button("Investigate")

        if submitted:
            payload = {
                "alert_name": alert_name or None,
                "service": service or None,
                "query_hint": query_hint,
            }
            created, err = _request_json("POST", "/incidents", payload=payload)
            if err:
                st.error(f"Failed to start incident: {err}")
            elif created:
                st.session_state["selected_thread_id"] = created["thread_id"]
                st.rerun()

        st.divider()
        st.subheader("Recent Incidents")
        incidents, list_error = _request_json("GET", "/incidents", params={"limit": 20})
        if list_error:
            st.caption(f"Could not load incidents: {list_error}")
        elif not incidents:
            st.caption("No incidents recorded yet.")
        else:
            for item in incidents:
                incident_id = item["thread_id"]
                incident = item.get("incident") or {}
                label = f"[{item['status']}] {incident.get('alert_name') or 'ad-hoc'} ({incident.get('service') or 'all'})"
                if st.button(label, key=f"sel_{incident_id}", use_container_width=True):
                    st.session_state["selected_thread_id"] = incident_id

    thread_id = st.session_state.get("selected_thread_id")
    if not thread_id:
        st.info("Select an incident from the sidebar or start a new investigation.")
        return

    report, err = _request_json("GET", f"/incidents/{thread_id}")
    if err or not report:
        st.error(f"Failed to load incident `{thread_id}`: {err}")
        return

    incident = report.get("incident") or {}
    st.subheader(
        f"Incident `{thread_id}` — {incident.get('alert_name') or 'Ad-Hoc'} "
        f"({incident.get('service') or 'unknown service'})"
    )

    status_column, confidence_column, routing_column, rounds_column = st.columns(4)
    status_column.metric("Status", report.get("status", "unknown"))
    confidence_column.metric("Confidence", f"{report.get('confidence_score', 0.0):.2f} ({report.get('confidence_band', 'low')})")
    routing_column.metric("Routing", report.get("routing_action", ""))
    rounds_column.metric("Critic Rounds", report.get("critic_rounds", 0))

    if report.get("errors"):
        st.error(f"Agent / Persistence Errors: {report['errors']}")

    diagnosis = report.get("diagnosis") or {}
    if diagnosis:
        st.markdown("### Diagnosis & Recommended Plan")
        st.markdown(f"**Root Cause:** {diagnosis.get('root_cause', '')}")
        st.markdown(f"**Summary:** {diagnosis.get('summary', '')}")
        st.markdown(f"**Financial Impact:** {diagnosis.get('financial_impact', 'None detected')}")
        if diagnosis.get("recommended_steps"):
            st.markdown("**Steps:**")
            for idx, step in enumerate(diagnosis["recommended_steps"], start=1):
                st.markdown(f"{idx}. {step}")
        if diagnosis.get("citations"):
            st.caption("Citations: " + " | ".join(diagnosis["citations"]))
        if diagnosis.get("evidence_gaps"):
            st.warning("Evidence gaps: " + "; ".join(diagnosis["evidence_gaps"]))

    col_inv, col_know = st.columns(2)
    with col_inv:
        with st.expander("Investigator Evidence (Live Infra)", expanded=True):
            investigation = report.get("investigator_result")
            if not investigation:
                st.caption("No investigator data.")
            else:
                st.write(investigation.get("summary") or "")
                for finding in investigation.get("findings") or []:
                    st.markdown(f"- {finding}")

    with col_know:
        with st.expander("Knowledge Agent Guidance (Runbooks & Docs)", expanded=True):
            knowledge = report.get("knowledge_result")
            if not knowledge:
                st.caption("No knowledge data.")
            else:
                _render_knowledge_section(knowledge)

    if report.get("critic_history"):
        with st.expander("Critic Loop History", expanded=False):
            st.json(report["critic_history"])

    st.divider()
    if report.get("status") == "awaiting_approval":
        st.markdown("### Human-in-the-Loop Approval")
        decided_by = st.text_input("Engineer", value="sre-engineer")
        comment = st.text_area("Comment / Follow-Up Query", placeholder="Approval note or follow-up question...")

        approve_column, reject_column, follow_up_column = st.columns(3)
        decision = None
        if approve_column.button("Approve Fix", type="primary", use_container_width=True):
            decision = "approve"
        if reject_column.button("Reject", use_container_width=True):
            decision = "reject"
        if follow_up_column.button("Ask Follow-Up", use_container_width=True):
            decision = "follow_up"

        if decision:
            payload = {"decision": decision, "comment": comment, "decided_by": decided_by}
            if decision == "follow_up":
                payload["follow_up_query"] = comment
            _, decision_error = _request_json("POST", f"/incidents/{thread_id}/decision", payload=payload)
            if decision_error:
                st.error(decision_error)
            else:
                st.rerun()
    else:
        decision = report.get("human_decision")
        if decision:
            st.info(
                f"Decision recorded: **{decision.get('decision')}** by `{decision.get('decided_by')}`"
                + (f" — {decision.get('comment')}" if decision.get("comment") else "")
            )


if __name__ == "__main__":
    main()
