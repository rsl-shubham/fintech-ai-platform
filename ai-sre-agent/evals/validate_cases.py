"""Validate local evaluation case files without calling agents or external services."""

from __future__ import annotations

import hashlib
import json
import argparse
import re
from pathlib import Path

from evals.schemas import EvalCase, KnowledgeEvalCase

DATASET_ROOT = Path(__file__).parent / "datasets"


def canonical_case_digest(case: EvalCase) -> str:
    """Stable fingerprint for comparing the exact case/fixture snapshot."""
    canonical = json.dumps(case.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_cases() -> list[EvalCase]:
    cases = [EvalCase.model_validate_json(path.read_text()) for path in sorted(DATASET_ROOT.glob("v*/*.json"))]
    ids = [case.case_id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Evaluation case IDs must be unique across dataset versions.")
    return cases


def load_knowledge_cases() -> list[KnowledgeEvalCase]:
    path = DATASET_ROOT / "v1" / "knowledge_candidates.jsonl"
    cases = [
        KnowledgeEvalCase.model_validate_json(line)
        for line in path.read_text().splitlines()
        if line.strip()
    ]
    ids = [case.case_id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Knowledge evaluation case IDs must be unique.")
    project_root = Path(__file__).resolve().parents[1]
    for case in cases:
        sources = set(case.expected_sources) | {label.source for label in case.relevant_sections}
        for source in sources:
            if not (project_root / source).is_file():
                raise ValueError(f"{case.case_id}: source file does not exist: {source}")
        for label in case.relevant_sections:
            path = project_root / label.source
            headings = [
                match.group(1).strip()
                for match in re.finditer(r"^#{1,6}\s+(.+?)\s*#*\s*$", path.read_text(), re.MULTILINE)
            ]
            if not any(heading.startswith(label.heading_prefix) for heading in headings):
                raise ValueError(
                    f"{case.case_id}: heading prefix {label.heading_prefix!r} "
                    f"does not exist in {label.source}"
                )
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate evaluation fixtures and optional offline replay.")
    parser.add_argument("--replay", action="store_true", help="Run each case twice through Boss with fixture-only ports.")
    args = parser.parse_args()
    cases = load_cases()
    for case in cases:
        first = canonical_case_digest(case)
        second = canonical_case_digest(EvalCase.model_validate_json(case.model_dump_json()))
        if first != second:
            raise SystemExit(f"Non-deterministic case serialization: {case.case_id}")
        print(f"valid {case.case_id} dataset={case.dataset_version} fixture_sha256={first}")
        if args.replay:
            from evals.replay import replay_twice

            print(f"replay {json.dumps(replay_twice(case), sort_keys=True)}")
    knowledge_cases = load_knowledge_cases()
    for case in knowledge_cases:
        print(
            f"valid {case.case_id} dataset={case.dataset_version} "
            f"type={case.evaluation_type} review={case.review_status}"
        )
    mode = "offline Boss fixture replay completed" if args.replay else "no agents, models, databases, or live tools were called"
    print(
        f"Validated {len(cases)} Boss fixture case(s) and "
        f"{len(knowledge_cases)} Knowledge candidate case(s); {mode}."
    )


if __name__ == "__main__":
    main()
