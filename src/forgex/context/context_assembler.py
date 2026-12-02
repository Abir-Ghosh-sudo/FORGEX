"""Context assembly: builds bounded prompt context from repository retrieval."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from forgex.context.file_retrieval import FileRetriever
from forgex.context.rag import WorkspaceRAG

logger = logging.getLogger(__name__)


class ContextAssembler:
    """Assembles task-scoped context text within a token budget."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace).expanduser().resolve()
        self.retriever = FileRetriever(self.workspace)
        self.rag = WorkspaceRAG(self.workspace)

    def assemble(
        self,
        *,
        task: str,
        focus_files: list[str] | None = None,
        symbols: dict[str, list[dict[str, Any]]] | None = None,
        max_tokens: int = 16384,
    ) -> str:
        """Build a bounded context text using focused files and relevant RAG chunks."""
        budget = max(512, max_tokens)
        parts: list[str] = []
        used = 0
        header = (
            "## Repository Context\n"
            f"Task: {task}\n"
            f"Workspace: {self.workspace}\n"
            "Use the source labels below as evidence. Do not assume unseen files or APIs.\n"
        )
        parts.append(header)
        used += self._estimate_tokens(header)

        if symbols:
            sym_text = self._format_symbols(symbols)
            cost = self._estimate_tokens(sym_text)
            if sym_text and used + cost <= budget:
                parts.append(sym_text)
                used += cost

        included: set[str] = set()
        for relative in focus_files or []:
            if relative in included:
                continue
            try:
                content = self.retriever.read(relative)
            except (OSError, ValueError):
                continue
            block = f"\n### Focus file: {relative}\n```\n{content}\n```\n"
            cost = self._estimate_tokens(block)
            if used + cost > budget:
                # A large early focus file must not starve smaller, useful files
                # later in the caller's explicit focus list.
                continue
            parts.append(block)
            used += cost
            included.add(relative)

        try:
            retrieved = self.rag.retrieve(task, top_k=8)
        except Exception:
            logger.warning("Workspace retrieval failed; continuing without RAG.", exc_info=True)
            retrieved = []

        focused_sources = set(included)
        seen_chunks: set[tuple[str, int]] = set()
        for chunk in retrieved:
            chunk_key = (chunk.source, chunk.chunk_index)
            if chunk.source in focused_sources or chunk_key in seen_chunks:
                continue
            block = (
                f"\n### Retrieved source: {chunk.source} "
                f"(chunk {chunk.chunk_index}, relevance {chunk.score:.3f})\n"
                f"```\n{chunk.text}\n```\n"
            )
            cost = self._estimate_tokens(block)
            if used + cost > budget:
                # A large high-ranked chunk must not starve later compact
                # chunks that still fit within the remaining context budget.
                continue
            parts.append(block)
            used += cost
            seen_chunks.add(chunk_key)
            included.add(chunk.source)

        result = "\n".join(parts)
        logger.debug(
            "Context assembled: %d chars, ~%d tokens, %d source files",
            len(result),
            used,
            len(included),
        )
        return result

    @staticmethod
    def _format_symbols(symbols: dict[str, list[dict[str, Any]]]) -> str:
        lines = ["## Repository symbols"]
        count = 0
        for file_path, file_symbols in sorted(symbols.items()):
            names = [str(item.get("name", "")) for item in file_symbols[:10]]
            names = [name for name in names if name]
            if names:
                lines.append(f"- {file_path}: {', '.join(names)}")
                count += len(names)
            if count >= 200:
                break
        return "\n".join(lines) if count else ""

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        return max(1, len(text) // 4) if text else 0


__all__ = ["ContextAssembler"]
