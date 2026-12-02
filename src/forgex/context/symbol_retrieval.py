"""Symbol retrieval for FORGEX context engine.

Scans source files for function/class/import symbols using lightweight
regex-based parsing, falling back to tree-sitter where available.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from forgex.context.file_retrieval import FileRetriever

logger = logging.getLogger(__name__)


class SymbolRetriever:
    """Extracts symbols from source files within the workspace."""

    EXTENSIONS = {
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".cpp",
        ".c",
        ".h",
        ".rs",
        ".go",
        ".java",
        ".rb",
    }

    PY_SYMBOL_RE = re.compile(r"(?:^\s*(?:def|class|async\s+def)\s+([A-Za-z_][A-Za-z0-9_]*))")
    IMPORT_RE = re.compile(r"(?:^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_.]*))")

    def __init__(
        self,
        workspace: Path,
        *,
        max_files: int = 10000,
        max_file_bytes: int = 512000,
    ) -> None:
        if max_files < 1 or max_file_bytes < 1:
            raise ValueError("Symbol scan limits must be positive.")
        self.retriever = FileRetriever(Path(workspace).expanduser().resolve())
        self.workspace = self.retriever.workspace
        self.max_files = max_files
        self.max_file_bytes = max_file_bytes
        self._tree_sitter_available = self._check_tree_sitter()

    def _check_tree_sitter(self) -> bool:
        try:
            import tree_sitter  # noqa: F401
            import tree_sitter_language_pack  # noqa: F401

            return True
        except Exception:
            return False

    def scan_symbols(self) -> dict[str, list[dict[str, Any]]]:
        """Extract symbols from bounded, workspace-confined source files."""
        symbols: dict[str, list[dict[str, Any]]] = {}
        for relative in self.retriever.find("*", max_results=self.max_files):
            path = self.workspace / relative
            if path.suffix.lower() not in self.EXTENSIONS:
                continue
            try:
                resolved = self.retriever._resolve(relative, must_exist=True)
                if resolved.absolute.stat().st_size > self.max_file_bytes:
                    continue
                text = self.retriever.read(relative)
                file_symbols = self._extract_symbols(text, path.suffix.lower())
                if file_symbols:
                    symbols[relative] = file_symbols
            except (OSError, ValueError):
                logger.debug("Symbol scan skipped %s", relative, exc_info=True)
        return symbols

    def _extract_symbols(self, text: str, ext: str) -> list[dict[str, Any]]:
        symbols: list[dict[str, Any]] = []
        if ext == ".py":
            for match in self.PY_SYMBOL_RE.finditer(text):
                symbols.append({"kind": "def_or_class", "name": match.group(1)})
            for match in self.IMPORT_RE.finditer(text):
                symbols.append({"kind": "import", "name": match.group(1)})
        else:
            # Generic line-based fallback
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.startswith(("def ", "class ", "function ", "fn ")):
                    name_match = re.search(r"([A-Za-z_][A-Za-z0-9_]*)", stripped)
                    if name_match:
                        symbols.append({"kind": "declaration", "name": name_match.group(1)})
        return symbols[:100]

    def search_symbol(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search symbols by name substring."""
        all_symbols = self.scan_symbols()
        matches: list[dict[str, Any]] = []
        q = query.lower()
        for file_path, file_symbols in all_symbols.items():
            for sym in file_symbols:
                if q in sym.get("name", "").lower():
                    matches.append({"file": file_path, **sym})
                    if len(matches) >= limit:
                        return matches
        return matches


__all__ = ["SymbolRetriever"]
