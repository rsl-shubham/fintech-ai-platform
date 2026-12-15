from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from investigator import database
from investigator.database import ReadOnlyQueryError, validate_readonly_sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM payment.payments;",
        "  with cte as (select 1) select * from cte  ",
        "SELECT COUNT(*) FROM clearing.dlq_records",
    ],
)
def test_validate_readonly_sql_allows_select_and_with(sql: str) -> None:
    cleaned = validate_readonly_sql(sql)
    assert cleaned


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "   ",
        "DELETE FROM payment.payments",
        "INSERT INTO payment.payments VALUES (1)",
        "UPDATE ledger.accounts SET balance_minor = 0",
        "DROP TABLE payment.payments",
        "SELECT 1; DROP TABLE payment.payments",
        "WITH d AS (DELETE FROM payment.payments RETURNING *) SELECT * FROM d",
    ],
)
def test_validate_readonly_sql_blocks_mutations_and_multi_statements(sql: str) -> None:
    with pytest.raises(ReadOnlyQueryError):
        validate_readonly_sql(sql)


def test_get_ledger_balance_summary_aggregates_queries() -> None:
    responses = [
        [
            {"currency": "INR", "entry_type": "CREDIT", "total_minor": 12500, "entry_count": 1},
            {"currency": "INR", "entry_type": "DEBIT", "total_minor": 12500, "entry_count": 1},
        ],
        [],
    ]
    with patch.object(database, "run_readonly_query", side_effect=responses) as mock_query:
        result = database.get_ledger_balance_summary()

    assert result["is_balanced"] is True
    assert result["imbalanced_transactions"] == []
    assert len(result["totals_by_currency_and_type"]) == 2
    assert mock_query.call_count == 2


def test_get_ledger_balance_summary_flags_imbalance() -> None:
    responses = [
        [
            {"currency": "INR", "entry_type": "CREDIT", "total_minor": 10000, "entry_count": 1},
            {"currency": "INR", "entry_type": "DEBIT", "total_minor": 12500, "entry_count": 1},
        ],
        [
            {
                "transaction_id": "tx-1",
                "currency": "INR",
                "debit_minor": 12500,
                "credit_minor": 10000,
            }
        ],
    ]
    with patch.object(database, "run_readonly_query", side_effect=responses):
        result = database.get_ledger_balance_summary()

    assert result["is_balanced"] is False
    assert result["imbalanced_transactions"][0]["transaction_id"] == "tx-1"


def test_run_readonly_query_uses_readonly_connection() -> None:
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = [{"count": 3}]
    mock_conn = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

    with patch.object(database, "get_readonly_connection") as mock_ctx:
        mock_ctx.return_value.__enter__.return_value = mock_conn
        rows = database.run_readonly_query("SELECT COUNT(*) AS count FROM payment.payments")

    assert rows == [{"count": 3}]
    mock_cursor.execute.assert_called_once_with("SELECT COUNT(*) AS count FROM payment.payments")


def test_run_readonly_query_allows_like_percent_when_no_params() -> None:
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = [{"table_name": "dlq_records"}]
    mock_conn = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

    sql = "SELECT table_name FROM information_schema.tables WHERE table_schema LIKE '%clearing%'"
    with patch.object(database, "get_readonly_connection") as mock_ctx:
        mock_ctx.return_value.__enter__.return_value = mock_conn
        rows = database.run_readonly_query(sql)

    assert rows == [{"table_name": "dlq_records"}]
    # Must omit `params` argument so psycopg doesn't treat '%clearing%' as a placeholder.
    mock_cursor.execute.assert_called_once_with(sql)
