"""
Evaluate the answers of the Knowledge Agent with the real LLM.

Two groups of questions:
  CAN_ANSWER     the answer is in our documents. We check that the agent answers, cites a
                 right document, and mentions the important facts
  CANNOT_ANSWER  the answer is NOT in our documents. The agent must say so instead of guessing

The check for facts only looks for words. It cannot judge if an answer is really good,
so please read the answers too.

Run from the ai-sre-agent folder (17 LLM calls, takes about two minutes):
    python -m knowledge.evaluate_answers
"""

from knowledge.agent import KnowledgeAgent, print_report

# (question, documents that are a right source, facts)
# Each fact is a list of words. At least ONE word of EVERY fact must be in the answer.
CAN_ANSWER = [
    ("how to fix out of memory error",
     ["runbooks/oom-kill.md", "runbooks/java-gc-pauses.md"],
     [["OOMKilled"], ["docker start"]]),
    ("how do I stop HikariCP connection pool timeouts",
     ["runbooks/db-pool-exhaustion.md"],
     [["pg_stat_activity", "pg_blocking_pids", "hikaricp_connections"], ["pg_terminate_backend"], ["approv"]]),
    ("how to resend messages from clearing.dlq",
     ["runbooks/kafka-dlq-pileup.md"],
     [["kafka-console-producer.sh"], ["clearing_batches"], ["approv"]]),
    ("new payments fail with 500 but captures still work",
     ["runbooks/redis-cache-failure.md", "faqs/payment-service-faq.md"],
     [["redis-cli ping"], ["docker start fintech-redis"]]),
    ("got LEDGER_IMBALANCE, do we have to repair the ledger data?",
     ["runbooks/ledger-imbalance.md"],
     [["rejected", "not saved", "nothing was saved", "nothing is saved"]]),
    ("what does rejection code AM17 mean",
     ["runbooks/iso20022-rejection-spike.md", "architecture/clearing-service.md"],
     [["total"]]),
    ("is it safe to run docker volume prune to free disk space",
     ["runbooks/disk-space-full.md", "faqs/infrastructure-faq.md"],
     [["delete", "loss", "lose"]]),
    ("how is the platform fee for a merchant payout calculated",
     ["architecture/ledger-service.md"],
     [["150", "1.5%"]]),
    # Added after the first test, to check the improved prompt on questions it was not written for
    ("the ledger-service container exited with code 137, what now?",
     ["runbooks/oom-kill.md", "faqs/infrastructure-faq.md"],
     [["OOMKilled"], ["docker start fintech-ledger-service"]]),
    ("a full card number was found in our logs, what do I do first",
     ["runbooks/pci-pan-violation.md"],
     [["security", "compliance"]]),
    ("refunds and settlement runs are timing out and alerts fire for several services",
     ["runbooks/connection-timeout-cascades.md"],
     [["fintech_downstream_calls_total", "pg_blocking_pids", "actuator/health"], ["first"]]),
]

# (alert, service, documents that are a right source, facts): the agent is called with an alert
ALERT_CASES = [
    ("ServiceDown", "ledger-service",
     ["runbooks/oom-kill.md"],
     [["OOMKilled"], ["docker start fintech-ledger-service", "docker restart fintech-ledger-service"]]),
    ("ClearingDlqPileup", "clearing-service",
     ["runbooks/kafka-dlq-pileup.md"],
     [["Routing poison message"], ["approv"]]),
]

CANNOT_ANSWER = [
    "how do I restore PostgreSQL from last night's backup",
    "how do I upgrade Kafka to a newer version",
    "what is the phone number of the on-call engineer",
    "how do I rotate our AWS access keys",
]


def answer_text(report):
    """Everything the engineer would read, in lower case."""
    parts = [report.summary]
    for step in report.recommended_steps:
        parts += [step.instruction, step.command or ""]
        if step.needs_approval:
            parts.append("needs human approval")   # printed for the engineer by print_report
    return " ".join(parts).lower()


def main():
    agent = KnowledgeAgent()
    rows, warnings, failed = [], 0, []

    for question, sources, facts in CAN_ANSWER:
        report = agent.answer(question)
        print("\n" + "=" * 90)
        print_report(report)
        if report.errors:
            failed.append(question)
            continue
        cited = any(citation.source in sources for citation in report.citations)
        text = answer_text(report)
        missing = [words for words in facts if not any(word.lower() in text for word in words)]
        for words in missing:
            print(f"\nTEST: an important fact is missing: {' or '.join(words)}")
        fact = not missing
        rows.append((question, report.answer_found, cited, fact))
        warnings += len(report.warnings)

    for alert, service, sources, facts in ALERT_CASES:
        report = agent.answer(alert_name=alert, service=service)
        print("\n" + "=" * 90)
        print_report(report)
        if report.errors:
            failed.append(alert)
            continue
        cited = any(citation.source in sources for citation in report.citations)
        text = answer_text(report)
        missing = [words for words in facts if not any(word.lower() in text for word in words)]
        for words in missing:
            print(f"\nTEST: an important fact is missing: {' or '.join(words)}")
        rows.append((f"alert {alert} on {service}", report.answer_found, cited, not missing))
        warnings += len(report.warnings)

    refused = []
    for question in CANNOT_ANSWER:
        report = agent.answer(question)
        print("\n" + "=" * 90)
        print_report(report)
        if report.errors:
            failed.append(question)
            continue
        refused.append((question, not report.answer_found))
        warnings += len(report.warnings)

    def mark(ok):
        return "yes" if ok else "NO"

    print("\n" + "=" * 90 + "\nRESULTS\n" + "=" * 90)
    print(f"\n{'answered':>9}{'right source':>14}{'key facts':>11}   question")
    for question, found, cited, fact in rows:
        print(f"{mark(found):>9}{mark(cited):>14}{mark(fact):>11}   {question}")
    print(f"\n{'said not found':>15}   question (the answer is not in our documents)")
    for question, ok in refused:
        print(f"{mark(ok):>15}   {question}")

    print(f"\nAnswered:            {sum(r[1] for r in rows)}/{len(rows)}")
    print(f"Right source cited:  {sum(r[2] for r in rows)}/{len(rows)}")
    print(f"Key facts mentioned: {sum(r[3] for r in rows)}/{len(rows)}")
    print(f"Correctly refused:   {sum(ok for _, ok in refused)}/{len(refused)}")
    print(f"Warnings from our checks: {warnings}")
    if failed:
        print(f"\nNot counted, because of an error (see above): {len(failed)} question(s)")


if __name__ == "__main__":
    main()
