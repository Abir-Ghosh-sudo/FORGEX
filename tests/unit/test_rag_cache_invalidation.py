"""Regression coverage for workspace RAG cache invalidation."""

from forgex.context.rag import WorkspaceRAG


def test_workspace_rag_invalidates_cached_index_when_workspace_changes(tmp_path):
    original = tmp_path / "original.py"
    original.write_text("def original_marker(): pass", encoding="utf-8")
    rag = WorkspaceRAG(tmp_path)

    assert rag.retrieve("newly_added_marker", top_k=5) == []

    added = tmp_path / "new_module.py"
    added.write_text("def newly_added_marker(): return True", encoding="utf-8")

    refreshed = rag.retrieve("newly_added_marker", top_k=5)

    assert refreshed
    assert refreshed[0].source == "new_module.py"
