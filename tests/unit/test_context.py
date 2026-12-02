"""Unit tests for FORGEX context layer."""

from __future__ import annotations

import pytest

from forgex.context.context_manager import ContextManager
from forgex.context.context_assembler import ContextAssembler
from forgex.context.file_retrieval import FileRetriever
from forgex.context.symbol_retrieval import SymbolRetriever
from forgex.context.parsers import detect_language, list_supported_languages, parse_file


class TestFileRetriever:
    def test_read_nonexistent(self, tmp_path):
        r = FileRetriever(tmp_path)
        with pytest.raises(FileNotFoundError):
            r.read("nonexistent.py")


class TestSymbolRetriever:
    def test_scan_symbols_empty(self, tmp_path):
        s = SymbolRetriever(tmp_path)
        syms = s.scan_symbols()
        assert isinstance(syms, dict)


class TestParsers:
    def test_detect_language_python(self):
        assert detect_language("foo.py") == "python"

    def test_detect_language_unknown(self):
        assert detect_language("foo.xyz") is None

    def test_list_languages(self):
        langs = list_supported_languages()
        assert "python" in langs


class TestContextAssembler:
    def test_assemble_empty(self, tmp_path):
        a = ContextAssembler(tmp_path)
        text = a.assemble(task="test", max_tokens=1024)
        assert "Task: test" in text


class TestFileRetrieverWorkspaceSecurity:
    def test_read_rejects_path_outside_workspace(self, tmp_path):
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        outside = tmp_path / "outside.txt"
        outside.write_text("secret", encoding="utf-8")

        retriever = FileRetriever(workspace)
        with pytest.raises(Exception):
            retriever.read("../outside.txt")

    def test_write_rejects_path_outside_workspace(self, tmp_path):
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        retriever = FileRetriever(workspace)

        with pytest.raises(Exception):
            retriever.write("../outside.txt", "should not escape")

        assert not (tmp_path / "outside.txt").exists()

    def test_delete_requires_explicit_confirmation(self, tmp_path):
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        target = workspace / "keep.txt"
        target.write_text("keep", encoding="utf-8")
        retriever = FileRetriever(workspace)

        with pytest.raises(PermissionError):
            retriever.delete("keep.txt", permanent=True)

        assert target.exists()

    def test_delete_cannot_remove_workspace_root(self, tmp_path):
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        retriever = FileRetriever(workspace)

        with pytest.raises(PermissionError):
            retriever.delete(".", permanent=True, confirm=True)

        assert workspace.exists()



def test_context_assembler_retrieves_relevant_workspace_files(tmp_path):
    source = tmp_path / "auth.py"
    source.write_text(
        "def authenticate_user(token):\\n    return verify_jwt(token)\\n",
        encoding="utf-8",
    )

    assembler = ContextAssembler(tmp_path)
    context = assembler.assemble(
        task="authenticate user verify jwt",
        max_tokens=2048,
    )

    assert "Retrieved source: auth.py" in context
    assert "verify_jwt" in context



def test_symbol_retriever_skips_symlinks_and_oversized_sources(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("class SecretOutsideWorkspace: pass", encoding="utf-8")
    try:
        (workspace / "linked.py").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform")

    (workspace / "large.py").write_text("class " + "Huge " * 200000, encoding="utf-8")
    (workspace / "safe.py").write_text("class WorkspaceClass: pass", encoding="utf-8")

    symbols = SymbolRetriever(workspace, max_file_bytes=1000).scan_symbols()

    assert "safe.py" in symbols
    assert "linked.py" not in symbols
    assert "large.py" not in symbols


def test_context_manager_ignores_generated_directories(tmp_path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "bad.py").write_text(
        "import leaked_dependency", encoding="utf-8"
    )
    (tmp_path / "app.py").write_text("import safe_dependency", encoding="utf-8")

    manager = ContextManager(tmp_path)

    assert manager._detect_languages() == ["Python"]
    imports = manager._collect_imports()
    assert "app.py" in imports
    assert "node_modules/bad.py" not in imports



def test_context_assembler_keeps_multiple_relevant_chunks_from_same_file(tmp_path):
    source = tmp_path / "long_source.py"
    first = "alpha_unique_symbol first_section\n" * 90
    second = "beta_unique_symbol second_section\n" * 90
    source.write_text(first + second, encoding="utf-8")

    assembler = ContextAssembler(tmp_path)
    retrieved = assembler.rag.retrieve("alpha beta unique symbol", top_k=8)
    context = assembler.assemble(
        task="alpha beta unique symbol",
        max_tokens=10000,
    )

    assert len({chunk.chunk_index for chunk in retrieved}) >= 2
    assert context.count("### Retrieved source: long_source.py") >= 2


def test_context_assembler_skips_oversized_focus_file_and_keeps_later_files(tmp_path):
    (tmp_path / "large.txt").write_text("x" * 12000, encoding="utf-8")
    (tmp_path / "small.py").write_text("def important_function(): pass", encoding="utf-8")

    context = ContextAssembler(tmp_path).assemble(
        task="inspect focused files",
        focus_files=["large.txt", "small.py"],
        max_tokens=512,
    )

    assert "### Focus file: small.py" in context
    assert "important_function" in context



def test_context_assembler_skips_oversized_rag_chunk_but_keeps_later_fit(
    tmp_path, monkeypatch
):
    from forgex.context.rag import RetrievedChunk

    assembler = ContextAssembler(tmp_path)
    chunks = [
        RetrievedChunk("large " * 500, "large.py", 0, 0.99),
        RetrievedChunk("compact relevant code", "small.py", 0, 0.80),
    ]
    monkeypatch.setattr(assembler.rag, "retrieve", lambda *args, **kwargs: chunks)

    context = assembler.assemble(task="retrieve code", max_tokens=512)

    assert "Retrieved source: large.py" not in context
    assert "Retrieved source: small.py" in context
    assert "compact relevant code" in context
