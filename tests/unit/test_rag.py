"""Tests for workspace retrieval and RAG chunking."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from forgex.context.rag import ChromaRAG, WorkspaceRAG, chunk_text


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


class _FakeVectorCollection:
    def __init__(self):
        self.records = {}
        self.events = []

    def get(self, include=None):
        return {"ids": list(self.records), "metadatas": [self.records[key][1] for key in self.records]}

    def delete(self, ids):
        self.events.append("delete")
        for key in ids:
            self.records.pop(key, None)

    def upsert(self, ids, documents, embeddings, metadatas):
        self.events.append("upsert")
        for key, doc, vector, metadata in zip(ids, documents, embeddings, metadatas):
            self.records[key] = (doc, metadata, vector)


class _FakeVectorClient:
    def __init__(self, collection):
        self.collection = collection

    def get_or_create_collection(self, **kwargs):
        return self.collection


def _fake_chroma_rag(monkeypatch, workspace, collection, embeddings):
    client = _FakeVectorClient(collection)
    monkeypatch.setitem(
        sys.modules,
        "chromadb",
        SimpleNamespace(Client=lambda: client, PersistentClient=lambda path: client),
    )
    return ChromaRAG(workspace, embeddings)


def test_chroma_ingest_keeps_existing_index_when_embedding_fails(tmp_path, monkeypatch):
    (tmp_path / "module.py").write_text("def changed_symbol(): pass", encoding="utf-8")
    collection = _FakeVectorCollection()
    collection.records["old"] = ("old content", {"source": "module.py"}, [0.1])

    class FailingEmbeddings:
        def embed_documents(self, texts):
            raise RuntimeError("embedding failed")

        def embed_query(self, text):
            return [0.1]

    rag = _fake_chroma_rag(monkeypatch, tmp_path, collection, FailingEmbeddings())
    with pytest.raises(RuntimeError, match="embedding failed"):
        rag.ingest(paths=["module.py"])
    assert collection.events == []
    assert "old" in collection.records


def test_chroma_ingest_cleans_explicitly_deleted_source(tmp_path, monkeypatch):
    collection = _FakeVectorCollection()
    collection.records["stale"] = ("old content", {"source": "removed.py"}, [0.1])

    class Embeddings:
        def embed_documents(self, texts):
            return []

        def embed_query(self, text):
            return [0.1]

    rag = _fake_chroma_rag(monkeypatch, tmp_path, collection, Embeddings())
    assert rag.ingest(paths=["removed.py"]) == 0
    assert collection.records == {}
    assert collection.events == ["delete"]


def test_chroma_ingest_upserts_before_deleting_superseded_chunks(tmp_path, monkeypatch):
    (tmp_path / "module.py").write_text("def current_symbol(): pass", encoding="utf-8")
    collection = _FakeVectorCollection()
    collection.records["old"] = ("old content", {"source": "module.py"}, [0.1])

    class Embeddings:
        def embed_documents(self, texts):
            return [[0.2, 0.3] for _ in texts]

        def embed_query(self, text):
            return [0.2, 0.3]

    rag = _fake_chroma_rag(monkeypatch, tmp_path, collection, Embeddings())
    assert rag.ingest(paths=["module.py"]) == 1
    assert collection.events == ["upsert", "delete"]
    assert "old" not in collection.records
    assert len(collection.records) == 1

def test_workspace_rag_matches_camel_case_symbols(tmp_path):
    (tmp_path / "auth.py").write_text(
        "def authenticateUser(token): return verifyJWT(token)",
        encoding="utf-8",
    )

    results = WorkspaceRAG(tmp_path).retrieve("authenticate user verify jwt", top_k=3)

    assert results
    assert results[0].source == "auth.py"
