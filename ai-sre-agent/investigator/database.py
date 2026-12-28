from __future__ import annotations

import re
from typing import Any, Optional, Sequence

import psycopg
from psycopg.rows import dict_row

from investigator.config import InvestigatorConfig, load_investigator_config

_FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|COPY|CALL|DO)\b",
    re.IGNORECASE,
)


class ReadOnlyQueryError(ValueError):
    """Raised when a query is not a single read-only SELECT/WITH statement."""


def validate_readonly_sql(sql: str) -> str:
    """Ensure SQL is a single SELECT/WITH query with no mutating keywords."""
    stripped = sql.strip().rstrip(";").strip()
    if not stripped:
        raise ReadOnlyQueryError("SQL query must not be empty.")
    if ";" in stripped:
        raise ReadOnlyQueryError("Multiple SQL statements are not allowed.")

    first_word = stripped.split(None, 1)[0].upper()
    if first_word not in {"SELECT", "WITH"}:
        raise ReadOnlyQueryError(f"Only SELECT/WITH queries are allowed, got: {first_word}")

    match = _FORBIDDEN_SQL_PATTERN.search(stripped)
    if match:
        raise ReadOnlyQueryError(f"Forbidden SQL keyword detected: {match.group(1).upper()}")

    return stripped


def get_readonly_connection(
    cfg: Optional[InvestigatorConfig] = None,
) -> psycopg.Connection[Any]:
    """Open a read-only PostgreSQL connection using the sre_readonly role."""
    config = cfg or load_investigator_config()
    timeout_ms = max(1000, int(config.request_timeout_seconds * 1000))
    return psycopg.connect(
        config.pg_readonly_dsn,
        connect_timeout=int(max(1, config.request_timeout_seconds)),
        options=f"-c default_transaction_read_only=on -c statement_timeout={timeout_ms}",
        row_factory=dict_row,
        autocommit=True,
    )


def run_readonly_query(
    sql: str,
    params: Optional[Sequence[Any]] = None,
    cfg: Optional[InvestigatorConfig] = None,
) -> list[dict[str, Any]]:
    """Validate and execute a read-only SQL query, returning rows as dictionaries."""
    clean_sql = validate_readonly_sql(sql)
    with get_readonly_connection(cfg) as conn:
        with conn.cursor() as cursor:
            if params:
                cursor.execute(clean_sql, params)
            else:
                cursor.execute(clean_sql)
            return list(cursor.fetchall())


def get_db_connection_activity(
    cfg: Optional[InvestigatorConfig] = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Inspect pg_stat_activity for active/waiting queries (HikariCP pool pressure)."""
    state_counts = run_readonly_query(
        """
        SELECT COALESCE(state, 'unknown') AS state, COUNT(*)::int AS count
        FROM pg_stat_activity
        WHERE datname = current_database()
        GROUP BY state
        ORDER BY count DESC
        """,
        cfg=cfg,
    )
    active_queries = run_readonly_query(
        """
        SELECT
            pid,
            usename,
            application_name,
            state,
            wait_event_type,
            wait_event,
            ROUND(EXTRACT(EPOCH FROM (now() - query_start))::numeric, 2)::float AS duration_seconds,
            LEFT(query, 200) AS query
        FROM pg_stat_activity
        WHERE datname = current_database()
          AND pid <> pg_backend_pid()
          AND state IN ('active', 'idle in transaction', 'idle in transaction (aborted)')
        ORDER BY query_start ASC NULLS LAST
        LIMIT %s
        """,
        params=(limit,),
        cfg=cfg,
    )
    return {
        "state_counts": state_counts,
        "active_queries": active_queries,
    }


def get_ledger_balance_summary(cfg: Optional[InvestigatorConfig] = None) -> dict[str, Any]:
    """Check double-entry totals (DEBIT vs CREDIT) and detect imbalanced transactions."""
    totals = run_readonly_query(
        """
        SELECT
            currency,
            entry_type,
            COALESCE(SUM(amount_minor), 0)::bigint AS total_minor,
            COUNT(*)::int AS entry_count
        FROM ledger.ledger_entries
        GROUP BY currency, entry_type
        ORDER BY currency, entry_type
        """,
        cfg=cfg,
    )
    imbalanced = run_readonly_query(
        """
        SELECT
            transaction_id::text AS transaction_id,
            currency,
            COALESCE(SUM(CASE WHEN entry_type = 'DEBIT' THEN amount_minor ELSE 0 END), 0)::bigint AS debit_minor,
            COALESCE(SUM(CASE WHEN entry_type = 'CREDIT' THEN amount_minor ELSE 0 END), 0)::bigint AS credit_minor
        FROM ledger.ledger_entries
        GROUP BY transaction_id, currency
        HAVING COALESCE(SUM(CASE WHEN entry_type = 'DEBIT' THEN amount_minor ELSE 0 END), 0)
            <> COALESCE(SUM(CASE WHEN entry_type = 'CREDIT' THEN amount_minor ELSE 0 END), 0)
        LIMIT 20
        """,
        cfg=cfg,
    )
    return {
        "totals_by_currency_and_type": totals,
        "imbalanced_transactions": imbalanced,
        "is_balanced": len(imbalanced) == 0,
    }


def get_clearing_dlq_summary(
    cfg: Optional[InvestigatorConfig] = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Inspect clearing.dlq_records and rejected ISO 20022 clearing batches."""
    dlq_by_status = run_readonly_query(
        """
        SELECT
            status,
            COUNT(*)::int AS count,
            MIN(created_at)::text AS oldest_created_at,
            MAX(created_at)::text AS newest_created_at
        FROM clearing.dlq_records
        GROUP BY status
        ORDER BY count DESC
        """,
        cfg=cfg,
    )
    recent_dlq = run_readonly_query(
        """
        SELECT
            id::text AS id,
            topic,
            kafka_partition,
            kafka_offset,
            message_key,
            error_reason,
            status,
            created_at::text AS created_at
        FROM clearing.dlq_records
        ORDER BY created_at DESC
        LIMIT %s
        """,
        params=(limit,),
        cfg=cfg,
    )
    rejected_batches = run_readonly_query(
        """
        SELECT
            id::text AS id,
            msg_id,
            merchant_id,
            currency,
            control_sum::float AS control_sum,
            status,
            rejection_code,
            created_at::text AS created_at
        FROM clearing.clearing_batches
        WHERE rejection_code IS NOT NULL
        ORDER BY created_at DESC
        LIMIT %s
        """,
        params=(limit,),
        cfg=cfg,
    )
    return {
        "dlq_by_status": dlq_by_status,
        "recent_dlq_records": recent_dlq,
        "rejected_clearing_batches": rejected_batches,
    }


def get_outbox_and_payment_summary(cfg: Optional[InvestigatorConfig] = None) -> dict[str, Any]:
    """Check unpublished Kafka outbox backlogs, payment statuses, and PCI scan findings."""
    payment_statuses = run_readonly_query(
        """
        SELECT status, COUNT(*)::int AS count
        FROM payment.payments
        GROUP BY status
        ORDER BY count DESC
        """,
        cfg=cfg,
    )
    payment_outbox = run_readonly_query(
        """
        SELECT COUNT(*)::int AS unpublished_count, MIN(created_at)::text AS oldest_unpublished_at
        FROM payment.outbox_events
        WHERE published = FALSE
        """,
        cfg=cfg,
    )
    ledger_outbox = run_readonly_query(
        """
        SELECT COUNT(*)::int AS unpublished_count, MIN(created_at)::text AS oldest_unpublished_at
        FROM ledger.outbox_events
        WHERE published = FALSE
        """,
        cfg=cfg,
    )
    pci_violations = run_readonly_query(
        """
        SELECT
            scanned_target,
            findings_count,
            status,
            created_at::text AS created_at
        FROM compliance.pci_audit_scans
        WHERE findings_count > 0
        ORDER BY created_at DESC
        LIMIT 10
        """,
        cfg=cfg,
    )
    return {
        "payment_statuses": payment_statuses,
        "payment_outbox_pending": payment_outbox[0] if payment_outbox else {"unpublished_count": 0},
        "ledger_outbox_pending": ledger_outbox[0] if ledger_outbox else {"unpublished_count": 0},
        "recent_pci_violations": pci_violations,
    }
