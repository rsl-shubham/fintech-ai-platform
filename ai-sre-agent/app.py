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


def _api_get(path: str, params: Optional[dict[str, Any]] = None) -> tuple[Optional[Any], Optional[str]]:
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(f"{BOSS_API_URL}{path}", params=params)
            resp.raise_for_status()
            return resp.json(), None
    except Exception as exc:
        return None, str(exc)


def _api_post(path: str, payload: dict[str, Any]) -> tuple[Optional[Any], Optional[str]]:
    try:
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(f"{BOSS_API_URL}{path}", json=payload)
            resp.raise_for_status()
            return resp.json(), None
    except Exception as exc:
        return None, str(exc)


def _render_knowledge_section(know: dict[str, Any]) -> None:
    st.markdown(f"**Answer found:** `{know.get('answer_found', False)}`")
    if know.get("summary"):
        st.write(know["summary"])
    if know.get("missing_information"):
        st.warning(f"Missing information: {know['missing_information']}")
    for warn in know.get("warnings") or []:
        st.warning(warn)

    steps = know.get("recommended_steps") or []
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
        cits = step.get("citations") or []
        if cits:
            st.caption("Sources: " + "; ".join(f"{c['source']} / {c['section']}" for c in cits))


def main() -> None:
    st.set_page_config(page_title="Fintech AI SRE — Boss Dashboard", layout="wide")
    st.title("Fintech AI SRE — Boss Agent Dashboard")

    with st.sidebar:
        st.header("Boss Server")
        health, health_err = _api_get("/health")
        if health:
            st.success(f"Online ({BOSS_API_URL})")
        else:
            st.error(f"Offline ({BOSS_API_URL}): {health_err}")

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
            created, err = _api_post("/incidents", payload)
            if err:
                st.error(f"Failed to start incident: {err}")
            elif created:
                st.session_state["selected_thread_id"] = created["thread_id"]
                st.rerun()

        st.divider()
        st.subheader("Recent Incidents")
        incidents, list_err = _api_get("/incidents", params={"limit": 20})
        if list_err:
            st.caption(f"Could not load incidents: {list_err}")
        elif not incidents:
            st.caption("No incidents recorded yet.")
        else:
            for item in incidents:
                tid = item["thread_id"]
                inc = item.get("incident") or {}
                label = f"[{item['status']}] {inc.get('alert_name') or 'ad-hoc'} ({inc.get('service') or 'all'})"
                if st.button(label, key=f"sel_{tid}", use_container_width=True):
                    st.session_state["selected_thread_id"] = tid

    thread_id = st.session_state.get("selected_thread_id")
    if not thread_id:
        st.info("Select an incident from the sidebar or start a new investigation.")
        return

    report, err = _api_get(f"/incidents/{thread_id}")
    if err or not report:
        st.error(f"Failed to load incident `{thread_id}`: {err}")
        return

    inc = report.get("incident") or {}
    st.subheader(
        f"Incident `{thread_id}` — {inc.get('alert_name') or 'Ad-Hoc'} "
        f"({inc.get('service') or 'unknown service'})"
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Status", report.get("status", "unknown"))
    c2.metric("Confidence", f"{report.get('confidence_score', 0.0):.2f} ({report.get('confidence_band', 'low')})")
    c3.metric("Routing", report.get("routing_action", ""))
    c4.metric("Critic Rounds", report.get("critic_rounds", 0))

    if report.get("errors"):
        st.error(f"Agent / Persistence Errors: {report['errors']}")

    diag = report.get("diagnosis") or {}
    if diag:
        st.markdown("### Diagnosis & Recommended Plan")
        st.markdown(f"**Root Cause:** {diag.get('root_cause', '')}")
        st.markdown(f"**Summary:** {diag.get('summary', '')}")
        st.markdown(f"**Financial Impact:** {diag.get('financial_impact', 'None detected')}")
        if diag.get("recommended_steps"):
            st.markdown("**Steps:**")
            for idx, step in enumerate(diag["recommended_steps"], start=1):
                st.markdown(f"{idx}. {step}")
        if diag.get("citations"):
            st.caption("Citations: " + " | ".join(diag["citations"]))
        if diag.get("evidence_gaps"):
            st.warning("Evidence gaps: " + "; ".join(diag["evidence_gaps"]))

    col_inv, col_know = st.columns(2)
    with col_inv:
        with st.expander("Investigator Evidence (Live Infra)", expanded=True):
            inv = report.get("investigator_result")
            if not inv:
                st.caption("No investigator data.")
            else:
                st.write(inv.get("summary") or "")
                for finding in inv.get("findings") or []:
                    st.markdown(f"- {finding}")

    with col_know:
        with st.expander("Knowledge Agent Guidance (Runbooks & Docs)", expanded=True):
            know = report.get("knowledge_result")
            if not know:
                st.caption("No knowledge data.")
            else:
                _render_knowledge_section(know)

    if report.get("critic_history"):
        with st.expander("Critic Loop History", expanded=False):
            st.json(report["critic_history"])

    st.divider()
    if report.get("status") == "awaiting_approval":
        st.markdown("### Human-in-the-Loop Approval")
        decided_by = st.text_input("Engineer", value="sre-engineer")
        comment = st.text_area("Comment / Follow-Up Query", placeholder="Approval note or follow-up question...")

        b1, b2, b3 = st.columns(3)
        if b1.button("Approve Fix", type="primary", use_container_width=True):
            _, dec_err = _api_post(
                f"/incidents/{thread_id}/decision",
                {"decision": "approve", "comment": comment, "decided_by": decided_by},
            )
            if dec_err:
                st.error(dec_err)
            else:
                st.rerun()

        if b2.button("Reject", use_container_width=True):
            _, dec_err = _api_post(
                f"/incidents/{thread_id}/decision",
                {"decision": "reject", "comment": comment, "decided_by": decided_by},
            )
            if dec_err:
                st.error(dec_err)
            else:
                st.rerun()

        if b3.button("Ask Follow-Up", use_container_width=True):
            _, dec_err = _api_post(
                f"/incidents/{thread_id}/decision",
                {
                    "decision": "follow_up",
                    "follow_up_query": comment,
                    "comment": comment,
                    "decided_by": decided_by,
                },
            )
            if dec_err:
                st.error(dec_err)
            else:
                st.rerun()
    else:
        dec = report.get("human_decision")
        if dec:
            st.info(
                f"Decision recorded: **{dec.get('decision')}** by `{dec.get('decided_by')}`"
                + (f" — {dec.get('comment')}" if dec.get("comment") else "")
            )


if __name__ == "__main__":
    main()
