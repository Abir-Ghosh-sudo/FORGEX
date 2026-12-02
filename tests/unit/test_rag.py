"""Tests for workspace retrieval and RAG chunking."""

from __future__ import annotations

import pytest

from forgex.context.rag import WorkspaceRAG, chunk_text


def test_chunk_text_empty():
    assert chunk_text("  ") == []


def test_chunk_text_preserves_content():
    chunks = chunk_text("alpha\nbeta\ngamma", chunk_size=10, chunk_overlap=2)
    assert chunks
    assert "alpha" in chunks[0]


def test_chunk_text_validates_overlap():
    with pytest.raises(ValueError):
        chunk_text("abc", chunk_size=10, chunk_overlap=10)


def test_workspace_rag_retrieves_relevant_source(tmp_path):
    (tmp_path / "auth.py").write_text(
        "def authenticate_user(token):\n    return verify_jwt(token)\n",
        encoding="utf-8",
    )
    (tmp_path / "billing.py").write_text(
        "def calculate_invoice(items):\n    return sum(items)\n",
        encoding="utf-8",
    )

    results = WorkspaceRAG(tmp_path).retrieve("authenticate user verify jwt", top_k=2)

    assert results
    assert results[0].source == "auth.py"
    assert "verify_jwt" in results[0].text


def test_workspace_rag_ignores_binary_and_large_files(tmp_path):
    (tmp_path / "image.png").write_bytes(b"\x89PNG\r\n")
    (tmp_path / "huge.py").write_text("x" * 600_000, encoding="utf-8")
    (tmp_path / "small.py").write_text("def useful_function(): pass", encoding="utf-8")

    results = WorkspaceRAG(tmp_path).retrieve("useful function", top_k=5)
    assert results
    assert {item.source for item in results} == {"small.py"}


def test_workspace_rag_returns_no_results_for_unmatched_query(tmp_path):
    (tmp_path / "app.py").write_text("def start_server(): pass", encoding="utf-8")
    assert WorkspaceRAG(tmp_path).retrieve("quantum banana", top_k=3) == []



def test_workspace_rag_ignores_natural_language_stopwords(tmp_path):
    (tmp_path / "auth.py").write_text(
        "def authenticate_user(token): return verify_jwt(token)",
        encoding="utf-8",
    )
    assert WorkspaceRAG(tmp_path).retrieve("how do I", top_k=5) == []


def test_workspace_rag_prefers_rare_relevant_terms(tmp_path):
    (tmp_path / "generic.py").write_text(
        "def process_request(data): return data",
        encoding="utf-8",
    )
    (tmp_path / "payments.py").write_text(
        "def reconcile_payment_ledger(invoice_id): return invoice_id",
        encoding="utf-8",
    )
    results = WorkspaceRAG(tmp_path).retrieve(
        "please explain payment ledger", top_k=2
    )
    assert results
    assert results[0].source == "payments.py"



def test_workspace_rag_refresh_rebuilds_cached_document_frequencies(tmp_path):
    source = tmp_path / "auth.py"
    source.write_text("def authenticate_user(): pass", encoding="utf-8")
    rag = WorkspaceRAG(tmp_path)
    assert rag.retrieve("authenticate user")
    assert rag._document_frequency is not None

    source.write_text("def authorize_payment(): pass", encoding="utf-8")
    rag.refresh()

    assert rag.retrieve("authorize payment")
    assert "authorize" in rag._document_frequency
    assert "authenticate" not in rag._document_frequency

def test_workspace_rag_file_limit_counts_only_indexable_files(tmp_path):
    (tmp_path / "00_large.py").write_text("x" * 200, encoding="utf-8")
    (tmp_path / "01_binary.png").write_bytes(b"\\x89PNG")
    (tmp_path / "02_target.py").write_text(
        "def authenticate_user(): return verify_jwt()",
        encoding="utf-8",
    )
    rag = WorkspaceRAG(tmp_path, max_files=1, max_file_bytes=100)

    results = rag.retrieve("authenticate verify jwt", top_k=3)

    assert results
    assert results[0].source == "02_target.py"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"chunk_size": 0},
        {"chunk_size": 10, "chunk_overlap": 10},
        {"max_files": 0},
        {"max_file_bytes": 0},
    ],
)
def test_workspace_rag_rejects_invalid_index_limits(tmp_path, kwargs):
    with pytest.raises(ValueError):
        WorkspaceRAG(tmp_path, **kwargs)


def test_workspace_rag_refreshes_when_file_changes(tmp_path):
    source = tmp_path / "auth.py"
    source.write_text("def authenticate_user(): pass", encoding="utf-8")
    rag = WorkspaceRAG(tmp_path)
    assert rag.retrieve("authenticate user")

    source.write_text("def authorize_payment(): pass", encoding="utf-8")

    results = rag.retrieve("authorize payment")
    assert results
    assert results[0].source == "auth.py"
    assert "authorize_payment" in results[0].text


def test_workspace_rag_refreshes_when_file_is_deleted(tmp_path):
    source = tmp_path / "auth.py"
    source.write_text("def authenticate_user(): pass", encoding="utf-8")
    rag = WorkspaceRAG(tmp_path)
    assert rag.retrieve("authenticate user")

    source.unlink()

    assert rag.retrieve("authenticate user") == []
