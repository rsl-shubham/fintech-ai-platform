"""Tests for the checks in the Knowledge Agent. No database, internet or API key needed."""

import pytest

from knowledge.agent import (
    Citation,
    KnowledgeAgent,
    LLMAnswer,
    LLMStep,
    build_messages,
    check_answer,
    check_command,
    number_sections,
)
from knowledge.config import KnowledgeConfig

DOCUMENTS = [
    {
        "source": "runbooks/redis-cache-failure.md",
        "sections": ["Description", "Fix"],
        "contents": [
            "Description\n\nNew payments fail when Redis is down.",
            "Fix\n\n1. Start Redis.\n   ```\n   docker start fintech-redis\n   docker exec fintech-redis redis-cli ping\n   ```",
        ],
        "text": "## Description\n\nNew payments fail when Redis is down.\n\n## Fix\n\n1. Start Redis.\n"
                "   ```\n   docker start fintech-redis\n   docker exec fintech-redis redis-cli ping\n   ```",
    },
    {
        "source": "faqs/infrastructure-faq.md",
        "sections": ["Q: Which ports are used?"],
        "contents": ["Q: Which ports are used?\n\nRedis uses port 6379."],
        "text": "## Q: Which ports are used?\n\nRedis uses port 6379.",
    },
]
FIX = Citation(source="runbooks/redis-cache-failure.md", section="Fix")


def make_answer(**changes):
    values = {
        "answer_found": True,
        "summary": "Start Redis.",
        "summary_section_numbers": [2],
        "steps": [LLMStep(instruction="Start Redis.", command="docker start fintech-redis", section_numbers=[2])],
        "missing_information": "",
    }
    return LLMAnswer(**{**values, **changes})


def check(answer):
    _, lookup = number_sections(DOCUMENTS)
    return check_answer(answer, DOCUMENTS, lookup)


def make_config():
    return KnowledgeConfig(
        pg_host="localhost", pg_port=5433, pg_db="fintech", admin_user="fintech", admin_password="admin-secret",
        readonly_user="sre_readonly", readonly_password="reader-secret", gemini_api_key="key-secret",
        openai_api_key="openai-secret",
    )


class FakeLLM:
    """Stands in for Gemini: returns a fixed answer or raises an error."""

    def __init__(self, result):
        self.result = result
        self.messages = None

    def with_structured_output(self, schema):
        assert schema is LLMAnswer
        return self

    def invoke(self, messages):
        self.messages = messages
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def make_agent(result, documents=DOCUMENTS):
    """A KnowledgeAgent without the real models and database."""
    agent = KnowledgeAgent.__new__(KnowledgeAgent)
    agent.cfg = make_config()
    agent.llm = FakeLLM(result)
    agent.searched = []

    def find_documents(search_text, alert_name=None):
        agent.searched.append((search_text, alert_name))
        if isinstance(documents, Exception):
            raise documents
        return documents

    agent.find_documents = find_documents
    return agent


def test_sections_are_numbered_across_documents():
    text, lookup = number_sections(DOCUMENTS)
    assert list(lookup) == [1, 2, 3]
    assert lookup[2] == FIX
    assert "[3] Q: Which ports are used?" in text


def test_good_answer_keeps_step_and_exact_citation():
    result = check(make_answer())
    assert result["answer_found"] is True
    assert result["citations"] == [FIX]
    assert result["recommended_steps"][0].command_verified is True
    assert result["warnings"] == []


def test_command_check_ignores_spaces_and_line_breaks():
    command = "docker start fintech-redis\ndocker exec  fintech-redis redis-cli ping"
    step = LLMStep(instruction="Start and test.", command=command, section_numbers=[2])
    assert check(make_answer(steps=[step]))["recommended_steps"][0].command_verified is True


def test_written_newline_matches_real_line_break():
    documents = [{**DOCUMENTS[0], "text": 'Run: for p in 8081; do curl -w "$p %{http_code}\\n" x; done'}]
    _, lookup = number_sections(documents)
    step = LLMStep(instruction="Check.", command='for p in 8081; do curl -w "$p %{http_code}\n" x; done',
                   section_numbers=[2])
    result = check_answer(make_answer(steps=[step]), documents, lookup)
    assert result["recommended_steps"][0].command_verified is True


def test_invented_command_is_marked():
    step = LLMStep(instruction="Delete data.", command="docker exec fintech-redis redis-cli FLUSHALL", section_numbers=[2])
    result = check(make_answer(steps=[step]))
    assert result["recommended_steps"][0].command_verified is False
    assert "not in the documents" in result["warnings"][0]


@pytest.mark.parametrize("command, expected", [
    ("docker restart fintech-payment-service", (True, False)),                  # same as in the document
    ("docker restart fintech-ledger-service", (True, True)),                    # other service
    ("curl http://localhost:8082/actuator/health", (True, True)),               # other port
    ("docker rm fintech-ledger-service", (False, False)),                       # other command
    ("curl http://localhost:9999/actuator/health", (False, False)),             # unknown port
    ("docker logs fintech-ledger-service && curl http://localhost:8083/x", (False, False)),  # mixed services
])
def test_only_service_name_and_port_may_change(command, expected):
    text = ("docker restart fintech-payment-service curl http://localhost:8081/actuator/health "
            "docker logs fintech-payment-service && curl http://localhost:8081/x")
    assert check_command(command, text) == expected


def test_step_without_valid_source_is_removed():
    result = check(make_answer(steps=[LLMStep(instruction="Buy more servers.", section_numbers=[99])]))
    assert result["recommended_steps"] == []
    assert any("Buy more servers" in warning for warning in result["warnings"])
    assert result["answer_found"] is True      # the summary still has a valid source


def test_answer_without_any_valid_source_is_not_found():
    result = check(make_answer(summary_section_numbers=[], steps=[]))
    assert result["answer_found"] is False
    assert result["summary"] == ""


def test_not_found_answer_has_no_steps():
    result = check(make_answer(answer_found=False, missing_information="No backup steps."))
    assert result["answer_found"] is False
    assert "recommended_steps" not in result
    assert result["missing_information"] == "No backup steps."


APPROVAL_DOCUMENTS = [
    {
        "source": "runbooks/kafka-dlq-pileup.md",
        "sections": ["Fix"],
        "contents": [
            "Fix\n\n1. **Immediate**: Fix the cause first. Start ledger-service if it is down.\n"
            "2. **Send again**: After a human approves, check that no row exists in "
            "`clearing.clearing_batches`. Then start a producer:\n"
            "   ```\n   docker exec -it fintech-kafka kafka-console-producer.sh --topic clearing.outbound\n   ```\n"
            "3. **Long-term**: Retry instead of using the DLQ at once."
        ],
    },
]
APPROVAL_DOCUMENTS[0]["text"] = APPROVAL_DOCUMENTS[0]["contents"][0]
PRODUCER = "docker exec -it fintech-kafka kafka-console-producer.sh --topic clearing.outbound"


def check_approval(*steps):
    _, lookup = number_sections(APPROVAL_DOCUMENTS)
    answer = make_answer(summary_section_numbers=[1], steps=list(steps))
    return check_answer(answer, APPROVAL_DOCUMENTS, lookup)


def test_approval_kept_by_the_llm_gives_no_warning():
    result = check_approval(LLMStep(instruction="After a human approves, start a producer.",
                                    command=PRODUCER, section_numbers=[1]))
    assert result["recommended_steps"][0].needs_approval is True
    assert result["warnings"] == []


def test_approval_dropped_by_the_llm_is_found_by_our_code():
    result = check_approval(
        LLMStep(instruction="Check that no row exists in clearing.clearing_batches.", section_numbers=[1]),
        LLMStep(instruction="Start a producer.", command=PRODUCER, section_numbers=[1]),
    )
    assert [step.needs_approval for step in result["recommended_steps"]] == [True, True]
    assert len(result["warnings"]) == 2
    assert all("needs a human approval" in warning for warning in result["warnings"])


def test_other_steps_from_the_same_section_need_no_approval():
    result = check_approval(LLMStep(instruction="Fix the cause first. Start ledger-service.", section_numbers=[1]))
    assert result["recommended_steps"][0].needs_approval is False
    assert result["warnings"] == []


def test_prompt_contains_alert_question_and_sections():
    system, human = build_messages("why?", "ServiceDown", "[1] text", service="ledger-service")
    assert system[0] == "system" and "ONLY these sections" in system[1]
    assert "Affected service: ledger-service" in human[1]
    assert "Firing alert: ServiceDown" in human[1] and "why?" in human[1] and "[1] text" in human[1]


def test_prompt_keeps_do_not_steps():
    system, _ = build_messages("how to resend messages from clearing.dlq", None, "[1] text")
    assert "do not send it again" in system[1] and "the engineer decides" in system[1]


def test_agent_returns_full_report():
    agent = make_agent(make_answer())
    report = agent.answer("payments fail", alert_name="HighHttp5xxRate")
    assert report.agent_name == "knowledge"
    assert report.answer_found and report.recommended_steps[0].citations == [FIX]
    assert report.documents_used == ["runbooks/redis-cache-failure.md", "faqs/infrastructure-faq.md"]
    assert agent.searched == [("HighHttp5xxRate payments fail", "HighHttp5xxRate")]


def test_alert_name_alone_is_enough_but_nothing_is_not():
    assert "ServiceDown" in make_agent(make_answer()).answer(alert_name="ServiceDown").question
    with pytest.raises(ValueError):
        make_agent(make_answer()).answer("  ")


@pytest.mark.parametrize("result", [RuntimeError("429 quota, key=key-secret openai=openai-secret"), None])
def test_llm_failure_still_shows_the_documents_and_hides_the_key(result):
    report = make_agent(result).answer("payments fail")
    assert report.answer_found is False
    assert "llm" in report.errors and "key-secret" not in report.errors["llm"]
    assert "openai-secret" not in report.errors["llm"]
    assert len(report.documents_used) == 2


def test_search_failure_and_empty_database():
    report = make_agent(make_answer(), documents=RuntimeError("password reader-secret is wrong")).answer("x")
    assert "search" in report.errors and "reader-secret" not in report.errors["search"]
    assert "knowledge.store" in make_agent(make_answer(), documents=[]).answer("x").missing_information


def test_config_never_prints_secrets():
    text = repr(make_config())
    assert "secret" not in text
