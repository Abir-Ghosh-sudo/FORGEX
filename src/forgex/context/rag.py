"""Local-first RAG utilities: lexical workspace retrieval plus optional Chroma vectors."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from forgex.context.file_retrieval import FileRetriever

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,}|[\u0980-\u09FF]{2,}")
_IGNORED_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".zip",
    ".gz",
    ".pyc",
    ".pyo",
    ".so",
    ".dll",
    ".exe",
    ".bin",
    ".lock",
}
_QUERY_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "can",
    "do",
    "does",
    "for",
    "from",
    "how",
    "i",
    "in",
    "is",
    "it",
    "me",
    "of",
    "on",
    "or",
    "please",
    "the",
    "this",
    "to",
    "what",
    "when",
    "where",
    "which",
    "why",
    "with",
    "you",
    "your",
}
_IGNORED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "node_modules",
    "build",
    "dist",
    "target",
    ".idea",
    ".vscode",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".next",
    ".nuxt",
    "coverage",
}


class EmbeddingFunction(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    text: str
    source: str
    chunk_index: int
    score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "source": self.source,
            "chunk_index": self.chunk_index,
            "score": self.score,
        }


def chunk_text(
    text: str,
    *,
    chunk_size: int = 1200,
    chunk_overlap: int = 160,
) -> list[str]:
    """Split text into deterministic character windows with overlap."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive.")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be non-negative and smaller than chunk_size.")
    normalized = text.strip()
    if not normalized:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(normalized):
        end = min(len(normalized), start + chunk_size)
        if end < len(normalized):
            boundary = normalized.rfind("\n", start + chunk_size // 2, end)
            if boundary > start:
                end = boundary
        piece = normalized[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(normalized):
            break
        start = max(start + 1, end - chunk_overlap)
    return chunks


class WorkspaceRAG:
    """Dependency-free, workspace-confined lexical retriever for coding context."""

    def __init__(
        self,
        workspace: str | Path,
        *,
        chunk_size: int = 1200,
        chunk_overlap: int = 160,
        max_files: int = 200,
        max_file_bytes: int = 128_000,
    ) -> None:
        if chunk_size < 1 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("Invalid chunk_size/chunk_overlap configuration.")
        if max_files < 1 or max_file_bytes < 1:
            raise ValueError("max_files and max_file_bytes must be positive.")
        self.retriever = FileRetriever(Path(workspace).expanduser().resolve())
        self.workspace = self.retriever.workspace
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.max_files = max_files
        self.max_file_bytes = max_file_bytes
        self._index: list[tuple[str, int, str, Counter[str]]] | None = None
        self._document_frequency: Counter[str] | None = None
        self._index_signature: tuple[tuple[str, int, int], ...] | None = None

    def _workspace_signature(self) -> tuple[tuple[str, int, int], ...]:
        """Return a cheap file metadata signature to detect stale in-memory RAG."""
        signature: list[tuple[str, int, int]] = []
        for relative in self.retriever.find("*", max_results=20_000):
            if Path(relative).suffix.lower() in _IGNORED_SUFFIXES:
                continue
            if any(part in _IGNORED_DIRS for part in Path(relative).parts):
                continue
            path = self.workspace / relative
            try:
                stat = path.stat()
                if stat.st_size <= self.max_file_bytes:
                    signature.append((relative, stat.st_size, stat.st_mtime_ns))
        return tuple(signature)

    @staticmethod
    def _tokens(text: str) -> Counter[str]:
        # Split snake_case identifiers so natural-language queries can match
        # source symbols such as authenticate_user and verify_jwt.
        tokens: list[str] = []
        for token in _TOKEN_RE.findall(text):
            tokens.extend(part for part in token.lower().split("_") if len(part) > 1)
        return Counter(tokens)

    def retrieve(self, query: str, *, top_k: int = 6) -> list[RetrievedChunk]:
        """Retrieve relevant source chunks using normalized token overlap."""
        if not query.strip():
            return []
        if top_k < 1:
            raise ValueError("top_k must be positive.")
        query_terms = self._tokens(query)
        query_terms = Counter(
            {term: count for term, count in query_terms.items() if term not in _QUERY_STOPWORDS}
        )
        if not query_terms:
            return []
        signature = self._workspace_signature()
        if self._index is None or signature != self._index_signature:
            indexed: list[tuple[str, int, str, Counter[str]]] = []
            eligible_files = 0
            scan_limit = max(self.max_files, min(20_000, self.max_files * 50))
            for relative in self.retriever.find("*", max_results=scan_limit):
                if eligible_files >= self.max_files:
                    break
                path = self.workspace / relative
                if path.suffix.lower() in _IGNORED_SUFFIXES:
                    continue
                if any(part in _IGNORED_DIRS for part in Path(relative).parts):
                    continue
                try:
                    if path.stat().st_size > self.max_file_bytes:
                        continue
                    content = self.retriever.read(relative)
                except (OSError, ValueError):
                    continue
                eligible_files += 1
                if eligible_files > self.max_files:
                    break
                for index, chunk in enumerate(
                    chunk_text(
                        content,
                        chunk_size=self.chunk_size,
                        chunk_overlap=self.chunk_overlap,
                    )
                ):
                    terms = self._tokens(chunk)
                    if terms:
                        indexed.append((relative, index, chunk, terms))
            self._index = indexed
            self._index_signature = signature
            self._document_frequency = Counter()
            for _relative, _index, _chunk, terms in indexed:
                self._document_frequency.update(terms.keys())

        document_count = max(1, len(self._index))
        document_frequency = self._document_frequency or Counter()

        query_weight = {
            term: count
            * (
                1.0
                + math.log(
                    1.0
                    + (document_count - document_frequency.get(term, 0) + 0.5)
                    / (document_frequency.get(term, 0) + 0.5)
                )
            )
            for term, count in query_terms.items()
        }
        total_query_weight = sum(query_weight.values())
        candidates: list[tuple[float, RetrievedChunk]] = []
        for relative, index, chunk, terms in self._index:
            matched = {
                term: min(count, terms.get(term, 0))
                for term, count in query_terms.items()
                if terms.get(term, 0)
            }
            if not matched:
                continue
            matched_weight = sum(
                query_weight[term] * matched_count for term, matched_count in matched.items()
            )
            precision = matched_weight / max(1e-9, total_query_weight)
            coverage = sum(matched.values()) / max(1, sum(terms.values()))
            path_terms = self._tokens(relative)
            filename_bonus = 0.08 if any(term in path_terms for term in query_terms) else 0.0
            score = min(1.0, precision * 0.9 + coverage * 0.1 + filename_bonus)
            candidates.append((score, RetrievedChunk(chunk, relative, index, score)))
        candidates.sort(key=lambda item: (-item[0], item[1].source, item[1].chunk_index))
        return [item[1] for item in candidates[:top_k]]

    def refresh(self) -> None:
        """Discard the in-memory index so the next retrieval sees workspace changes."""
        self._index = None
        self._document_frequency = None
        self._index_signature = None

    def build_context(self, query: str, *, top_k: int = 6) -> str:
        """Format retrieved chunks with explicit source labels."""
        chunks = self.retrieve(query, top_k=top_k)
        if not chunks:
            return "No matching repository files were found for this query."
        return "\n\n".join(
            f"[Source: {chunk.source} | chunk {chunk.chunk_index} | relevance {chunk.score:.3f}]\n"
            f"{chunk.text}"
            for chunk in chunks
        )


class ChromaRAG:
    """Persistent vector index with source-aware replacement and stale cleanup."""

    def __init__(
        self,
        workspace: str | Path,
        embeddings: EmbeddingFunction,
        *,
        collection_name: str = "forgex_repository",
        persist_directory: str | Path | None = None,
        chunk_size: int = 1200,
        chunk_overlap: int = 160,
    ) -> None:
        if chunk_size < 1 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("Invalid chunk_size/chunk_overlap configuration.")
        self.workspace = Path(workspace).expanduser().resolve()
        if not self.workspace.is_dir():
            raise NotADirectoryError(
                f"Workspace does not exist or is not a directory: {self.workspace}"
            )
        try:
            import chromadb
        except ImportError as exc:
            raise ImportError(
                "Chroma RAG requires the optional dependency: pip install 'forgex-ai[vector]'"
            ) from exc
        self.embeddings = embeddings
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.retriever = FileRetriever(self.workspace)
        self.client = (
            chromadb.PersistentClient(path=str(persist_directory))
            if persist_directory
            else chromadb.Client()
        )
        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def ingest(self, paths: list[str] | None = None) -> int:
        """Upsert current chunks and remove superseded chunks for indexed sources."""
        full_scan = paths is None
        selected = paths if paths is not None else list(self.retriever.find("*"))
        ids: list[str] = []
        docs: list[str] = []
        metas: list[dict[str, Any]] = []
        selected_sources: set[str] = set()
        for relative in selected:
            try:
                # Normalize and record the requested source before reading it so
                # an explicitly re-ingested/deleted file also loses old chunks.
                resolved = self.retriever._resolve(relative, must_exist=False)
                source = resolved.relative.as_posix()
                selected_sources.add(source)
                resolved = self.retriever._resolve(relative, must_exist=True)
                if not resolved.is_file:
                    continue
                source = resolved.relative.as_posix()
                if any(part in _IGNORED_DIRS for part in Path(source).parts):
                    continue
                if resolved.absolute.suffix.lower() in _IGNORED_SUFFIXES:
                    continue
                if resolved.absolute.stat().st_size > 512_000:
                    continue
                content = self.retriever.read(source)
            except (OSError, ValueError):
                continue
            selected_sources.add(source)
            for index, chunk in enumerate(
                chunk_text(content, chunk_size=self.chunk_size, chunk_overlap=self.chunk_overlap)
            ):
                digest = hashlib.sha256(f"{source}:{index}:{chunk}".encode()).hexdigest()
                ids.append(digest)
                docs.append(chunk)
                metas.append({"source": source, "chunk_index": index})

        existing = self.collection.get(include=["metadatas"])
        stale_ids: list[str] = []
        for old_id, metadata in zip(
            existing.get("ids") or [],
            existing.get("metadatas") or [],
            strict=False,
        ):
            source = str((metadata or {}).get("source", ""))
            if source in selected_sources or (full_scan and source not in selected_sources):
                stale_ids.append(old_id)
        if not docs:
            if stale_ids:
                self.collection.delete(ids=stale_ids)
            return 0
        vectors = self.embeddings.embed_documents(docs)
        if len(vectors) != len(docs):
            raise ValueError(
                "Embedding provider returned a different number of vectors than documents."
            )
        if vectors and any(len(vector) != len(vectors[0]) for vector in vectors):
            raise ValueError("Embedding provider returned inconsistent vector dimensions.")
        # Preserve the last good index if embedding fails or returns invalid
        # vectors; only remove stale records after replacement data is ready.
        # Upsert before deleting old chunks: a failed write must not destroy
        # the last usable source index. IDs reused by unchanged chunks must not
        # be deleted after the upsert.
        current_ids = set(ids)
        stale_ids = [old_id for old_id in stale_ids if old_id not in current_ids]
        self.collection.upsert(ids=ids, documents=docs, embeddings=vectors, metadatas=metas)
        if stale_ids:
            self.collection.delete(ids=stale_ids)
        return len(docs)

    def retrieve(self, query: str, *, top_k: int = 5) -> list[RetrievedChunk]:
        """Return relevant chunks after validating their workspace-relative sources."""
        if not query.strip():
            raise ValueError("Query cannot be empty.")
        if top_k < 1:
            raise ValueError("top_k must be positive.")
        count = self.collection.count()
        if count == 0:
            return []
        result = self.collection.query(
            query_embeddings=[self.embeddings.embed_query(query)],
            n_results=min(top_k, count),
            include=["documents", "metadatas", "distances"],
        )
        docs = (result.get("documents") or [[]])[0]
        metas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        chunks: list[RetrievedChunk] = []
        for index, (doc, meta) in enumerate(zip(docs, metas, strict=False)):
            source = str((meta or {}).get("source", ""))
            if not source:
                continue
            try:
                self.retriever._resolve(source, must_exist=True)
            except (OSError, ValueError):
                continue
            distance = distances[index] if index < len(distances) else None
            chunks.append(
                RetrievedChunk(
                    text=doc,
                    source=source,
                    chunk_index=int((meta or {}).get("chunk_index", 0)),
                    score=1.0 - float(distance) if distance is not None else None,
                )
            )
        return chunks

    def build_context(self, query: str, *, top_k: int = 5) -> str:
        """Format retrieved chunks with explicit source labels for grounding."""
        chunks = self.retrieve(query, top_k=top_k)
        if not chunks:
            return "No relevant repository context was found."
        return "\n\n".join(
            f"[Source: {item.source} | chunk {item.chunk_index}]\n{item.text}" for item in chunks
        )


__all__ = [
    "ChromaRAG",
    "EmbeddingFunction",
    "RetrievedChunk",
    "WorkspaceRAG",
    "chunk_text",
]
