from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Sequence

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.graph import END, MessagesState, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel, Field

from investigator import database, docker as docker_tool, loki, prometheus
from investigator.config import InvestigatorConfig, load_investigator_config
from investigator.tools import build_investigator_tools

CORE_SERVICES = ("payment-service", "ledger-service", "clearing-service")

_ALERT_DEFAULT_SERVICE = {
    "LedgerImbalanceDetected": "ledger-service",
    "ClearingDlqPileup": "clearing-service",
    "Iso20022RejectionSpike": "clearing-service",
    "PciPanViolationDetected": "payment-service",
}


class InvestigationReport(BaseModel):
    """Structured read-only evidence returned by the Investigator Agent."""

    agent_name: str = "investigator"
    investigated_at: str
    mode: str = "deterministic"
    alert_name: Optional[str] = None
    service: Optional[str] = None
    query_hint: str = ""
    findings: list[str] = Field(default_factory=list)
    summary: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    logs: dict[str, Any] = Field(default_factory=dict)
    database: dict[str, Any] = Field(default_factory=dict)
    containers: dict[str, Any] = Field(default_factory=dict)
    tool_trace: list[dict[str, Any]] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)


def _infer_service(alert_name: Optional[str], service: Optional[str], query_hint: str) -> Optional[str]:
    """Resolve target service from explicit parameter, alert defaults, or log/hint text."""
    if service and service.strip():
        return service.strip()

    hint_lower = (query_hint or "").lower()
    for svc in CORE_SERVICES:
        if svc in hint_lower:
            return svc

    if alert_name and alert_name in _ALERT_DEFAULT_SERVICE:
        return _ALERT_DEFAULT_SERVICE[alert_name]

    return None


def _safe_call(
    name: str,
    fn: Callable[[], Any],
    errors: dict[str, str],
    default: Any,
) -> Any:
    """Execute a read-only probe, capturing errors without crashing the investigation."""
    try:
        return fn()
    except Exception as exc:
        errors[name] = f"{type(exc).__name__}: {exc}"
        return default


def _collect_metrics(
    target_service: Optional[str],
    cfg: InvestigatorConfig,
    errors: dict[str, str],
) -> dict[str, Any]:
    return _safe_call(
        "prometheus",
        lambda: prometheus.get_service_metrics_snapshot(service=target_service, cfg=cfg),
        errors,
        default={},
    )


def _collect_logs(
    target_service: Optional[str],
    alert_name: Optional[str],
    minutes: int,
    limit: int,
    cfg: InvestigatorConfig,
    errors: dict[str, str],
) -> dict[str, Any]:
    services_to_check = [target_service] if target_service else list(CORE_SERVICES)
    error_logs: dict[str, list[dict[str, Any]]] = {}
    recent_logs: dict[str, list[dict[str, Any]]] = {}

    for svc in services_to_check:
        svc_errors = _safe_call(
            f"loki_errors:{svc}",
            lambda s=svc: loki.get_service_error_logs(s, minutes=minutes, limit=limit, cfg=cfg),
            errors,
            default=[],
        )
        if svc_errors:
            error_logs[svc] = svc_errors

        if alert_name in {"ServiceDown", "HighHttp5xxRate"} or not svc_errors:
            svc_recent = _safe_call(
                f"loki_recent:{svc}",
                lambda s=svc: loki.get_recent_service_logs(s, minutes=minutes, limit=min(limit, 15), cfg=cfg),
                errors,
                default=[],
            )
            if svc_recent:
                recent_logs[svc] = svc_recent

    return {
        "window_minutes": minutes,
        "error_logs": error_logs,
        "recent_logs": recent_logs,
    }


def _collect_database(
    alert_name: Optional[str],
    cfg: InvestigatorConfig,
    errors: dict[str, str],
) -> dict[str, Any]:
    db_evidence: dict[str, Any] = {}

    if alert_name in {None, "", "HikariPoolExhaustionPending"}:
        db_evidence["connection_activity"] = _safe_call(
            "db_connection_activity",
            lambda: database.get_db_connection_activity(cfg=cfg),
            errors,
            default={},
        )

    if alert_name in {None, "", "LedgerImbalanceDetected"}:
        db_evidence["ledger_balance"] = _safe_call(
            "db_ledger_balance",
            lambda: database.get_ledger_balance_summary(cfg=cfg),
            errors,
            default={},
        )

    if alert_name in {None, "", "ClearingDlqPileup", "Iso20022RejectionSpike"}:
        db_evidence["clearing_dlq"] = _safe_call(
            "db_clearing_dlq",
            lambda: database.get_clearing_dlq_summary(cfg=cfg),
            errors,
            default={},
        )

    if alert_name in {None, "", "ClearingDlqPileup", "PciPanViolationDetected", "HighHttp5xxRate"}:
        db_evidence["outbox_and_payments"] = _safe_call(
            "db_outbox_and_payments",
            lambda: database.get_outbox_and_payment_summary(cfg=cfg),
            errors,
            default={},
        )

    return db_evidence


def _collect_containers(
    target_service: Optional[str],
    alert_name: Optional[str],
    cfg: InvestigatorConfig,
    errors: dict[str, str],
) -> dict[str, Any]:
    if target_service:
        status = _safe_call(
            "docker_status",
            lambda: docker_tool.get_container_status(target_service, cfg=cfg),
            errors,
            default={},
        )
        items = [status] if status else []
    else:
        items = _safe_call(
            "docker_list",
            lambda: docker_tool.list_fintech_containers(cfg=cfg),
            errors,
            default=[],
        )

    container_tail_logs: dict[str, list[str]] = {}
    for item in items:
        svc_name = item.get("service") or item.get("name")
        is_unhealthy_or_stopped = (
            item.get("found", True)
            and (
                not item.get("running", True)
                or item.get("oom_killed")
                or (item.get("exit_code") not in (None, 0))
                or alert_name == "ServiceDown"
            )
        )
        if svc_name and is_unhealthy_or_stopped:
            tail = _safe_call(
                f"docker_logs:{svc_name}",
                lambda s=svc_name: docker_tool.get_recent_container_logs(s, tail=30, cfg=cfg),
                errors,
                default=[],
            )
            if tail:
                container_tail_logs[svc_name] = tail

    return {
        "items": items,
        "crash_tail_logs": container_tail_logs,
    }


_DLQ_REASON_PATTERN = re.compile(r"Routing poison message to \S+ key=(\S*) reason=([^\"\n]+)")


def _dlq_reasons_from_logs(logs: dict[str, Any], limit: int = 3) -> list[str]:
    """
    Read the real DLQ reasons from clearing-service logs. ClearingService logs
    'Routing poison message to clearing.dlq key=... reason=...' before it sends a message to the DLQ.
    """
    reasons: list[str] = []
    for entries in (logs.get("error_logs") or {}).values():
        for entry in entries or []:
            match = _DLQ_REASON_PATTERN.search(str(entry.get("message") or ""))
            if match:
                reason = match.group(2).strip()[:200]
                if reason not in reasons:
                    reasons.append(reason)
    return reasons[:limit]


def _summarize_findings(
    metrics: dict[str, Any],
    logs: dict[str, Any],
    db_evidence: dict[str, Any],
    containers: dict[str, Any],
    errors: dict[str, str],
) -> tuple[list[str], str]:
    """Distill raw tool evidence into concise, human-readable findings."""
    findings: list[str] = []

    firing = metrics.get("firing_alerts") or []
    if firing:
        names = ", ".join(str(a.get("name") or "unknown") for a in firing)
        findings.append(f"Prometheus reports {len(firing)} active alert(s): {names}.")

    raw_metrics = metrics.get("metrics") or {}
    for sample in raw_metrics.get("targets_up") or []:
        if sample.get("value") == 0.0:
            inst = (sample.get("metric") or {}).get("instance", "unknown")
            findings.append(f"Prometheus target {inst} is DOWN (up == 0).")

    for sample in raw_metrics.get("hikari_pending") or []:
        val = sample.get("value")
        if val is not None and val > 0:
            app = (sample.get("metric") or {}).get("application", "unknown")
            findings.append(f"{app} has {int(val)} pending HikariCP DB connection(s).")

    for sample in raw_metrics.get("jvm_heap_ratio") or []:
        val = sample.get("value")
        if val is not None and val >= 0.85:
            app = (sample.get("metric") or {}).get("application", "unknown")
            findings.append(f"{app} JVM heap usage is high ({val * 100:.1f}%).")

    for sample in raw_metrics.get("http_5xx_rate") or []:
        val = sample.get("value")
        if val is not None and val > 0.05:
            app = (sample.get("metric") or {}).get("application", "unknown")
            findings.append(f"{app} HTTP 5xx error rate is {val * 100:.1f}% (> 5%).")

    counter_labels = (
        ("ledger_imbalance_rejected_5m", "Ledger imbalance rejections in last 5m"),
        ("clearing_rejections_5m", "ISO 20022 clearing rejections in last 5m"),
        ("clearing_dlq_routed_5m", "Messages routed to clearing.dlq in last 5m"),
        ("pci_violations_5m", "PCI PAN violations detected in last 5m"),
    )
    for metric_key, description in counter_labels:
        total = sum(
            (s.get("value") or 0.0)
            for s in (raw_metrics.get(metric_key) or [])
            if (s.get("value") or 0.0) > 0
        )
        if total > 0:
            findings.append(f"{description}: {int(total) if total.is_integer() else round(total, 2)}.")

    for item in containers.get("items") or []:
        if item.get("found") is False:
            continue
        name = item.get("name") or item.get("service") or "container"
        if item.get("oom_killed"):
            findings.append(
                f"Container {name} suffered an OOM kill (OOMKilled=true, exit_code={item.get('exit_code')}, "
                f"restarts={item.get('restart_count')})."
            )
        elif item.get("exit_code") == 137:
            # 137 only means the process got SIGKILL. Without OOMKilled=true it was killed by
            # something else, such as docker kill or a stop timeout, so it is not an OOM kill.
            findings.append(
                f"Container {name} was killed with SIGKILL (exit_code=137) but OOMKilled=false, "
                f"so it was not an OOM kill (restarts={item.get('restart_count')})."
            )
        elif not item.get("running", True):
            findings.append(
                f"Container {name} is not running (status={item.get('status')}, "
                f"exit_code={item.get('exit_code')}, restarts={item.get('restart_count')})."
            )

    conn_activity = db_evidence.get("connection_activity") or {}
    active_queries = conn_activity.get("active_queries") or []
    if active_queries:
        findings.append(f"PostgreSQL has {len(active_queries)} active/in-transaction query(s) in pg_stat_activity.")

    ledger_balance = db_evidence.get("ledger_balance") or {}
    if ledger_balance and ledger_balance.get("is_balanced") is False:
        imbalanced = ledger_balance.get("imbalanced_transactions") or []
        findings.append(f"Ledger imbalance detected across {len(imbalanced)} transaction(s) (DEBIT != CREDIT).")

    clearing_dlq = db_evidence.get("clearing_dlq") or {}
    dlq_by_status = clearing_dlq.get("dlq_by_status") or []
    total_dlq = sum(row.get("count", 0) for row in dlq_by_status)
    if total_dlq > 0:
        findings.append(
            f"Clearing DLQ contains {total_dlq} record(s) in clearing.dlq_records. Their error_reason is "
            "always 'Routed to clearing.dlq'; the real reason is in the clearing-service log line "
            "'Routing poison message'."
        )
    dlq_reasons = _dlq_reasons_from_logs(logs)
    if dlq_reasons:
        findings.append("Reasons for DLQ messages in the clearing-service logs: " + "; ".join(dlq_reasons) + ".")
    rejected_batches = clearing_dlq.get("rejected_clearing_batches") or []
    if rejected_batches:
        findings.append(f"Found {len(rejected_batches)} rejected ISO 20022 clearing batch(es).")

    outbox = db_evidence.get("outbox_and_payments") or {}
    pay_pending = (outbox.get("payment_outbox_pending") or {}).get("unpublished_count", 0)
    led_pending = (outbox.get("ledger_outbox_pending") or {}).get("unpublished_count", 0)
    if pay_pending or led_pending:
        findings.append(
            f"Unpublished outbox backlog detected (payment={pay_pending}, ledger={led_pending})."
        )
    pci_violations = outbox.get("recent_pci_violations") or []
    if pci_violations:
        findings.append(f"Found {len(pci_violations)} recent PCI PAN scan violation(s).")

    error_logs = logs.get("error_logs") or {}
    for svc, entries in error_logs.items():
        if entries:
            findings.append(f"Loki returned {len(entries)} error/anomaly log line(s) for {svc}.")

    if errors:
        findings.append(f"Partial probe failures occurred in: {', '.join(sorted(errors.keys()))}.")

    if not findings:
        summary = "No anomalies detected across live metrics, logs, PostgreSQL, or Docker containers."
    else:
        summary = " ".join(findings)

    return findings, summary


def investigate(
    alert_name: Optional[str] = None,
    service: Optional[str] = None,
    query_hint: str = "",
    minutes: int = 15,
    log_limit: int = 25,
    cfg: Optional[InvestigatorConfig] = None,
) -> InvestigationReport:
    """Gather read-only live evidence across Prometheus, Loki, PostgreSQL, and Docker."""
    config = cfg or load_investigator_config()
    target_service = _infer_service(alert_name=alert_name, service=service, query_hint=query_hint)
    err_metrics: dict[str, str] = {}
    err_logs: dict[str, str] = {}
    err_db: dict[str, str] = {}
    err_containers: dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=4) as executor:
        fut_metrics = executor.submit(_collect_metrics, target_service, config, err_metrics)
        fut_logs = executor.submit(_collect_logs, target_service, alert_name, minutes, log_limit, config, err_logs)
        fut_db = executor.submit(_collect_database, alert_name, config, err_db)
        fut_containers = executor.submit(_collect_containers, target_service, alert_name, config, err_containers)

        metrics = fut_metrics.result()
        logs = fut_logs.result()
        db_evidence = fut_db.result()
        containers = fut_containers.result()

    errors: dict[str, str] = {}
    for part in (err_metrics, err_logs, err_db, err_containers):
        errors.update(part)

    findings, summary = _summarize_findings(metrics, logs, db_evidence, containers, errors)

    return InvestigationReport(
        investigated_at=datetime.now(timezone.utc).isoformat(),
        alert_name=alert_name,
        service=target_service,
        query_hint=query_hint,
        findings=findings,
        summary=summary,
        metrics=metrics,
        logs=logs,
        database=db_evidence,
        containers=containers,
        errors=errors,
    )


_INVESTIGATOR_SYSTEM_PROMPT = """You are the read-only SRE Investigator Agent for a fintech payment system with three microservices:
- payment-service (port 8081)
- ledger-service (port 8082)
- clearing-service (port 8083)

Your job is to gather live evidence using your @tool functions. Follow these rules strictly:
1. Start with the most relevant checks for the alert or hint, then decide on your own whether to call additional tools for deeper details (for example, follow up HikariCP warnings with check_db_connections, ServiceDown with check_docker_container and check_container_crash_logs, or anomalies with run_readonly_sql / query_prometheus_promql).
2. All tools are strictly read-only. Never invent metrics, SQL results, log lines, or container states that were not returned by a tool.
3. When you have enough evidence, stop calling tools and respond with:
   - A concise summary of what is happening right now
   - Bullet points (starting with "- ") listing each concrete finding with exact numbers/errors observed."""


# Groq shut down llama-3.3-70b-versatile on 16 August 2026 and recommends this model instead
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"


def create_investigator_llm(cfg: Optional[InvestigatorConfig] = None) -> BaseChatModel:
    """Create the chat model for Investigator LLM-driven tool selection."""
    config = cfg or load_investigator_config()
    provider = config.llm_provider

    if provider == "groq":
        if not config.groq_api_key:
            raise RuntimeError("GROQ_API_KEY is required when llm_provider='groq'.")
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=config.llm_model or DEFAULT_GROQ_MODEL,
            api_key=config.groq_api_key,
            temperature=0,
        )

    if provider == "openai":
        if not config.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required when llm_provider='openai'.")
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=config.llm_model or "gpt-4o-mini",
            api_key=config.openai_api_key,
            temperature=0,
        )

    if provider == "gemini":
        if not config.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY or GOOGLE_API_KEY is required when llm_provider='gemini'.")
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=config.llm_model or "gemini-3.5-flash-lite",
            google_api_key=config.gemini_api_key,
        )

    raise RuntimeError(
        "No LLM provider configured. Set GROQ_API_KEY, GEMINI_API_KEY, or OPENAI_API_KEY in .env."
    )


def build_investigator_graph(
    llm: BaseChatModel,
    tools: Sequence[BaseTool],
    max_tool_iterations: int = 6,
) -> Any:
    """Build a LangGraph StateGraph where the LLM iteratively decides which @tools to call."""
    llm_with_tools = llm.bind_tools(list(tools))

    def agent_node(state: MessagesState) -> dict[str, Any]:
        tool_rounds = sum(
            1
            for msg in state["messages"]
            if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None)
        )
        if tool_rounds >= max_tool_iterations:
            response = llm.invoke(
                list(state["messages"])
                + [
                    HumanMessage(
                        content=(
                            "Tool-call budget reached. Do not call any more tools; "
                            "summarize only the evidence already collected."
                        )
                    )
                ]
            )
            return {"messages": [response]}

        return {"messages": [llm_with_tools.invoke(state["messages"])]}

    graph = StateGraph(MessagesState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", ToolNode(list(tools)))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    graph.add_edge("tools", "agent")
    return graph.compile()


def _content_to_text(content: Any) -> str:
    """Normalize string or Gemini-style content block lists into plain text."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts).strip()
    return ""


def _parse_tool_content(content: Any) -> Any:
    """Parse JSON tool output string when possible."""
    if isinstance(content, str):
        try:
            return json.loads(content)
        except ValueError:
            return content
    return content


def _extract_llm_findings(text: str) -> list[str]:
    """Extract bulleted findings from the LLM's final response."""
    findings: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith(("- ", "* ")):
            item = line[2:].strip()
            if item:
                findings.append(item)
    return findings


def investigate_with_llm(
    alert_name: Optional[str] = None,
    service: Optional[str] = None,
    query_hint: str = "",
    minutes: int = 15,
    cfg: Optional[InvestigatorConfig] = None,
    llm: Optional[BaseChatModel] = None,
) -> InvestigationReport:
    """Run an LLM-driven investigation using @tool functions so the model decides what to check next."""
    config = cfg or load_investigator_config()
    target_service = _infer_service(alert_name=alert_name, service=service, query_hint=query_hint)
    model = llm or create_investigator_llm(config)
    tools = build_investigator_tools(config)
    graph = build_investigator_graph(
        llm=model,
        tools=tools,
        max_tool_iterations=max(1, config.max_tool_iterations),
    )

    user_prompt = (
        f"Investigate the live fintech environment.\n"
        f"- Alert name: {alert_name or 'None (ad-hoc investigation)'}\n"
        f"- Target service: {target_service or 'Unknown / check all relevant services'}\n"
        f"- Log lookback window: {minutes} minutes\n"
        f"- Hint / log snippet: {query_hint or 'None'}\n"
        "Call tools to gather evidence, and call follow-up tools if you need more details."
    )

    result = graph.invoke(
        {
            "messages": [
                SystemMessage(content=_INVESTIGATOR_SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ]
        }
    )

    messages = result.get("messages", [])
    tool_calls_by_id: dict[str, dict[str, Any]] = {}
    tool_trace: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {}
    logs: dict[str, Any] = {}
    db_evidence: dict[str, Any] = {}
    containers: dict[str, Any] = {}
    errors: dict[str, str] = {}
    final_text = ""

    for msg in messages:
        if isinstance(msg, AIMessage):
            for tc in getattr(msg, "tool_calls", None) or []:
                tc_id = tc.get("id")
                if tc_id:
                    tool_calls_by_id[tc_id] = {
                        "tool": tc.get("name"),
                        "args": tc.get("args", {}),
                    }
            if not getattr(msg, "tool_calls", None):
                extracted = _content_to_text(msg.content)
                if extracted:
                    final_text = extracted
        elif isinstance(msg, ToolMessage):
            meta = tool_calls_by_id.get(msg.tool_call_id, {"tool": msg.name, "args": {}})
            parsed = _parse_tool_content(msg.content)
            tool_name = meta.get("tool") or msg.name or "unknown"
            entry = {
                "tool": tool_name,
                "args": meta.get("args", {}),
                "output": parsed,
            }
            tool_trace.append(entry)

            if isinstance(parsed, dict) and parsed.get("error"):
                errors[tool_name] = str(parsed["error"])
            elif tool_name in {"check_prometheus_metrics", "query_prometheus_promql", "query_prometheus_trend"}:
                metrics.setdefault("tool_results", []).append(entry)
            elif tool_name in {"check_service_error_logs", "check_recent_service_logs"}:
                logs.setdefault("tool_results", []).append(entry)
            elif tool_name in {
                "check_db_connections",
                "check_ledger_balance",
                "check_clearing_dlq",
                "check_outbox_and_payments",
                "run_readonly_sql",
            }:
                db_evidence.setdefault("tool_results", []).append(entry)
            elif tool_name in {"check_docker_container", "check_container_crash_logs"}:
                containers.setdefault("tool_results", []).append(entry)

    findings = _extract_llm_findings(final_text)
    if not findings and final_text:
        findings = [final_text]

    return InvestigationReport(
        investigated_at=datetime.now(timezone.utc).isoformat(),
        mode="llm",
        alert_name=alert_name,
        service=target_service,
        query_hint=query_hint,
        findings=findings,
        summary=final_text or "LLM investigation completed without a text summary.",
        metrics=metrics,
        logs=logs,
        database=db_evidence,
        containers=containers,
        tool_trace=tool_trace,
        errors=errors,
    )


def _main() -> None:
    parser = argparse.ArgumentParser(description="Run the read-only AI SRE Investigator Agent.")
    parser.add_argument("--alert", dest="alert_name", default=None, help="Prometheus alert name (e.g. ServiceDown)")
    parser.add_argument("--service", default=None, help="Target microservice (e.g. payment-service)")
    parser.add_argument("--hint", default="", help="Optional log snippet or hint text")
    parser.add_argument("--minutes", type=int, default=15, help="Log lookback window in minutes")
    parser.add_argument(
        "--llm",
        action="store_true",
        help="Use LLM + @tool LangGraph loop instead of deterministic parallel checks",
    )
    args = parser.parse_args()

    if args.llm:
        report = investigate_with_llm(
            alert_name=args.alert_name,
            service=args.service,
            query_hint=args.hint,
            minutes=args.minutes,
        )
    else:
        report = investigate(
            alert_name=args.alert_name,
            service=args.service,
            query_hint=args.hint,
            minutes=args.minutes,
        )
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    _main()
