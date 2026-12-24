"""Tests for ranking, reranking and settings. No database, models or API key needed."""

import pytest

from knowledge import store
from knowledge.config import load_knowledge_config
from knowledge.reranker import build_rerank_text, rerank
from knowledge import retriever
from knowledge.retriever import best_documents, combine_rankings, load_parent_document, rank_chunks


def chunk(id_, source="runbooks/a.md"):
    return {"id": id_, "source": source, "section": "Fix", "content": f"text {id_}"}


class FakeReranker:
    """Stands in for the reranker model: gives each pair a fixed score."""

    def __init__(self, scores):
        self.scores = scores

    def predict(self, pairs, show_progress_bar=False):
        assert len(pairs) == len(self.scores)
        return self.scores


def test_hybrid_search_prefers_chunks_found_by_both(monkeypatch):
    monkeypatch.setattr(store, "vector_search", lambda conn, emb, top_k: [chunk(1), chunk(2)])
    monkeypatch.setattr(store, "keyword_search", lambda conn, text, top_k: [chunk(3), chunk(2)])
    results = store.hybrid_search(None, [0.1], "question", top_k=3)
    assert results[0]["id"] == 2
    assert results[0]["found_by"] == "vector + keyword"
    assert results[0]["rrf_score"] == pytest.approx(2 / 62, abs=1e-6)


def test_reranker_sorts_by_score_and_keeps_old_position():
    results = rerank(FakeReranker([0.1, 5.0, -2.0]), "q", [chunk(1), chunk(2), chunk(3)], top_k=2)
    assert [(r["id"], r["old_rank"]) for r in results] == [(2, 2), (1, 1)]


def test_reranker_text_starts_with_the_document_name():
    text = build_rerank_text({"source": "runbooks/oom-kill.md", "content": "Fix\n\nRestart."})
    assert text.startswith("oom kill\n")


def test_combined_ranking_uses_both_orders():
    reranked = [{"id": "c", "old_rank": 3}, {"id": "a", "old_rank": 1}, {"id": "b", "old_rank": 2}]
    assert [r["id"] for r in combine_rankings(reranked)] == ["a", "c", "b"]


def test_ranking_methods():
    candidates = [chunk(1), chunk(2)]
    assert rank_chunks("hybrid", "q", candidates) == candidates
    assert [r["id"] for r in rank_chunks("reranker", "q", candidates, FakeReranker([1, 2]))] == [2, 1]
    with pytest.raises(ValueError):
        rank_chunks("reranker", "q", candidates)
    with pytest.raises(ValueError):
        rank_chunks("unknown", "q", candidates)


def test_best_documents_are_different_and_in_order():
    ranked = [chunk(1, "b.md"), chunk(2, "b.md"), chunk(3, "a.md"), chunk(4, "c.md")]
    assert best_documents(ranked, limit=2) == ["b.md", "a.md"]


def test_parent_document_keeps_the_section_order(monkeypatch):
    sections = [{"section": "Symptoms", "content": "Symptoms\n\nSlow."}, {"section": "Fix", "content": "Fix\n\nRestart."}]
    monkeypatch.setattr("knowledge.retriever.get_document_sections", lambda conn, source: sections)
    document = load_parent_document(None, "runbooks/a.md")
    assert document["sections"] == ["Symptoms", "Fix"]
    assert document["text"] == "## Symptoms\n\nSlow.\n\n## Fix\n\nRestart."


DATABASE = {
    "runbooks/oom-kill.md": [{"section": "Fix", "content": "Fix\n\nStart it."}],
    "runbooks/redis-cache-failure.md": [{"section": "Fix", "content": "Fix\n\nStart Redis."}],
    "faqs/infrastructure-faq.md": [{"section": "Q: A container stopped",
                                    "content": "Q: A container stopped\n\nSee `oom-kill.md`. Also `missing.md`."}],
    "architecture/ledger-service.md": [{"section": "Overview", "content": "Overview\n\nLedger."}],
}


@pytest.fixture
def fake_search(monkeypatch):
    """Search returns the FAQ first, then the ledger document. Documents come from DATABASE."""
    found = [
        {"source": "faqs/infrastructure-faq.md", "section": "Q: A container stopped",
         "content": DATABASE["faqs/infrastructure-faq.md"][0]["content"]},
        {"source": "architecture/ledger-service.md", "section": "Overview", "content": "Overview\n\nLedger."},
    ]
    monkeypatch.setattr("knowledge.embedder.embed_texts", lambda model, texts: [[0.0]])
    monkeypatch.setattr(retriever, "hybrid_search", lambda conn, emb, text, top_k: found)
    monkeypatch.setattr(retriever, "get_document_sections", lambda conn, source: DATABASE.get(source, []))


def test_document_mentioned_in_a_found_section_is_added(fake_search):
    documents = retriever.retrieve(None, None, "exit code 137", method="hybrid")["documents"]
    assert [d["source"] for d in documents] == [
        "faqs/infrastructure-faq.md", "architecture/ledger-service.md", "runbooks/oom-kill.md"]
    assert "oom-kill.md" in documents[2]["reason"]


def test_alert_runbook_comes_first_and_is_not_repeated(fake_search):
    documents = retriever.retrieve(None, None, "x", method="hybrid", alert_name="ServiceDown")["documents"]
    sources = [d["source"] for d in documents]
    assert sources[0] == "runbooks/oom-kill.md"
    assert sources.count("runbooks/oom-kill.md") == 1
    assert len(sources) == 3     # 1 alert runbook + 2 from search; the link is already included


def test_unknown_alert_changes_nothing(fake_search):
    documents = retriever.retrieve(None, None, "x", method="hybrid", alert_name="NoSuchAlert")["documents"]
    assert documents[0]["source"] == "faqs/infrastructure-faq.md"


SETTINGS = ("POSTGRES_PASSWORD", "SRE_READONLY_PASSWORD", "POSTGRES_HOST_PORT", "GEMINI_API_KEY",
            "GOOGLE_API_KEY", "KNOWLEDGE_LLM_MODEL", "KNOWLEDGE_LLM_PROVIDER", "OPENAI_API_KEY")


@pytest.fixture
def clean_settings(monkeypatch):
    """Remove real settings during a test, and put them back after it."""
    for name in SETTINGS:
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)


def test_settings_are_read_from_the_env_file(tmp_path, clean_settings):
    env_file = tmp_path / ".env"
    env_file.write_text("POSTGRES_PASSWORD=a\nSRE_READONLY_PASSWORD=b\nPOSTGRES_HOST_PORT=6000\n")
    cfg = load_knowledge_config(env_file)
    assert (cfg.admin_password, cfg.readonly_password, cfg.pg_port) == ("a", "b", 6000)
    assert cfg.gemini_api_key is None      # search works without an LLM key


@pytest.mark.parametrize("settings, provider, model", [
    ("", "gemini", "gemini-3.5-flash-lite"),
    ("OPENAI_API_KEY=k\n", "openai", "gpt-6-luna"),
    ("OPENAI_API_KEY=k\nKNOWLEDGE_LLM_PROVIDER=gemini\nGEMINI_API_KEY=g\n", "gemini", "gemini-3.5-flash-lite"),
    ("OPENAI_API_KEY=k\nKNOWLEDGE_LLM_MODEL=my-model\n", "openai", "my-model"),
])
def test_default_model_belongs_to_the_provider(tmp_path, clean_settings, settings, provider, model):
    env_file = tmp_path / ".env"
    env_file.write_text("POSTGRES_PASSWORD=a\nSRE_READONLY_PASSWORD=b\n" + settings)
    cfg = load_knowledge_config(env_file)
    assert (cfg.llm_provider, cfg.llm_model) == (provider, model)


def test_missing_password_gives_a_helpful_error(tmp_path, clean_settings):
    with pytest.raises(RuntimeError, match="POSTGRES_PASSWORD.*cp -n .env.example .env"):
        load_knowledge_config(tmp_path / "missing.env")
