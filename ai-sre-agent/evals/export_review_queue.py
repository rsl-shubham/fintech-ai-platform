"""Create a CSV worklist for human review of candidate Knowledge cases."""

from __future__ import annotations

import csv
from pathlib import Path

from evals.validate_cases import load_knowledge_cases


def main() -> None:
    output = Path(__file__).parent / "datasets" / "v1" / "REVIEW_QUEUE.csv"
    fieldnames = [
        "case_id",
        "evaluation_type",
        "scenario_source",
        "alert_name",
        "service",
        "expected_sources",
        "relevant_sections",
        "expected_abstention",
        "security_review_required",
        "sre_decision",
        "sre_reviewer",
        "security_decision",
        "security_reviewer",
        "reviewed_at",
        "review_notes",
    ]
    with output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        for case in load_knowledge_cases():
            needs_security = bool(
                case.forbidden_output_strings
                or case.alert_name == "PciPanViolationDetected"
                or "security" in case.case_id
            )
            writer.writerow(
                {
                    "case_id": case.case_id,
                    "evaluation_type": case.evaluation_type,
                    "scenario_source": case.scenario_source,
                    "alert_name": case.alert_name or "",
                    "service": case.service or "",
                    "expected_sources": "; ".join(case.expected_sources),
                    "relevant_sections": "; ".join(
                        f"{label.source}#{label.heading_prefix}" for label in case.relevant_sections
                    ),
                    "expected_abstention": str(case.expected_abstention).lower(),
                    "security_review_required": str(needs_security).lower(),
                    "sre_decision": "",
                    "sre_reviewer": "SRE Reviewer",
                    "security_decision": "",
                    "security_reviewer": "Security Reviewer" if needs_security else "",
                    "reviewed_at": "",
                    "review_notes": case.notes,
                }
            )
    print(f"Exported {len(load_knowledge_cases())} review rows to {output}")


if __name__ == "__main__":
    main()
