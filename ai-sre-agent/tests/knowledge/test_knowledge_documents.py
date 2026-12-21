"""Tests for the documents and the chunker. No database, internet or API key needed."""

import re

import pytest

from knowledge.chunker import MAX_CHUNK_SIZE, chunk_all_documents, chunk_document
from knowledge.config import ALERT_RUNBOOKS, DOCS_BASE_DIR, PROJECT_ROOT

CHUNKS = chunk_all_documents(str(DOCS_BASE_DIR))


def test_document_is_split_at_headings(tmp_path):
    path = tmp_path / "demo.md"
    path.write_text("# Demo Title\n\n## Symptoms\nIt is slow.\n\n## Fix\nRestart it.\n")
    chunks = chunk_document(str(path))
    assert [c["metadata"]["section_heading"] for c in chunks] == ["Symptoms", "Fix"]
    assert chunks[1]["content"] == "Fix\n\nRestart it."
    assert chunks[0]["metadata"]["document_title"] == "Demo Title"


def test_long_section_is_split_into_parts(tmp_path):
    path = tmp_path / "long.md"
    path.write_text("# Long\n\n## Fix\n" + "\n\n".join(f"Step {i}: " + "x" * 300 for i in range(10)))
    chunks = chunk_document(str(path))
    assert len(chunks) > 1
    assert chunks[0]["metadata"]["section_heading"] == "Fix (part 1)"


def test_all_four_folders_are_loaded():
    folders = {c["metadata"]["source_file"].split("/")[0] for c in CHUNKS}
    assert folders == {"runbooks", "postmortems", "architecture", "faqs"}


def test_no_chunk_is_too_long():
    too_long = [c["metadata"] for c in CHUNKS if len(c["content"]) > MAX_CHUNK_SIZE]
    assert too_long == []


def test_every_prometheus_alert_has_a_runbook():
    """If someone adds a new alert, this test reminds us to write a runbook for it."""
    rules = (PROJECT_ROOT / "infra" / "prometheus" / "alerts.yml").read_text()
    alerts = re.findall(r"- alert: (\w+)", rules)
    runbooks = " ".join(c["content"] for c in CHUNKS if c["metadata"]["source_file"].startswith("runbooks/"))
    assert alerts
    assert [alert for alert in alerts if alert not in runbooks] == []


def test_every_alert_has_a_main_runbook_that_mentions_it():
    rules = (PROJECT_ROOT / "infra" / "prometheus" / "alerts.yml").read_text()
    alerts = re.findall(r"- alert: (\w+)", rules)
    assert sorted(ALERT_RUNBOOKS) == sorted(alerts)
    for alert, runbook in ALERT_RUNBOOKS.items():
        assert alert in (DOCS_BASE_DIR / runbook).read_text(), f"{runbook} does not mention {alert}"


@pytest.mark.parametrize("folder", ["runbooks", "postmortems", "architecture", "faqs"])
def test_links_between_documents_exist(folder):
    files = {path.name for name in ("runbooks", "postmortems", "architecture", "faqs")
             for path in (DOCS_BASE_DIR / name).glob("*.md")}
    for path in (DOCS_BASE_DIR / folder).glob("*.md"):
        for link in re.findall(r"`([\w-]+\.md)`", path.read_text()):
            assert link in files, f"{path.name} mentions {link}, which does not exist"
