from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from samd_verifier.ingestion.fmea import (
    FMEA_COLUMN_PATTERNS,
    normalize_residual_acceptability,
    parse_fmea_spreadsheet,
)
from samd_verifier.ingestion.index import DossierIndex
from samd_verifier.ingestion.manifests import (
    MANIFEST_PARSERS,
    DependencySpec,
    extract_dependencies_from_manifest,
    extract_dependency_specs_from_manifest,
)
from samd_verifier.ingestion.parsers import (
    EXTENSION_PARSERS,
    MANIFEST_FILENAMES,
    SUPPORTED_EXTENSIONS,
    parse_document_bytes,
)
from samd_verifier.models import ParsedDocument

_MAX_CACHED_DOSSIERS = 16
_CacheKey = tuple[str, tuple[tuple[str, int, int], ...]]
_DOSSIER_CACHE: OrderedDict[_CacheKey, tuple[list[ParsedDocument], dict[str, bytes]]] = OrderedDict()


def load_dossier_from_directory(folder: Path) -> tuple[list[ParsedDocument], dict[str, bytes]]:
    """Ingest all supported files from a directory (recursively) in deterministic sorted order."""
    resolved = Path(folder).resolve()
    candidate_paths: list[Path] = []
    for p in sorted(resolved.rglob("*")):
        rel_parts = p.relative_to(resolved).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS:
            candidate_paths.append(p)

    fingerprint = tuple(
        (p.relative_to(resolved).as_posix(), p.stat().st_size, p.stat().st_mtime_ns)
        for p in candidate_paths
    )
    cache_key: _CacheKey = (str(resolved), fingerprint)
    if cache_key in _DOSSIER_CACHE:
        _DOSSIER_CACHE.move_to_end(cache_key)
        return _DOSSIER_CACHE[cache_key]

    docs: list[ParsedDocument] = []
    raw_map: dict[str, bytes] = {}
    for path in candidate_paths:
        rel_key = path.relative_to(resolved).as_posix()
        raw = path.read_bytes()
        raw_map[rel_key] = raw
        docs.append(parse_document_bytes(rel_key, raw))

    _DOSSIER_CACHE[cache_key] = (docs, raw_map)
    if len(_DOSSIER_CACHE) > _MAX_CACHED_DOSSIERS:
        _DOSSIER_CACHE.popitem(last=False)
    return docs, raw_map


__all__ = [
    "DependencySpec",
    "DossierIndex",
    "EXTENSION_PARSERS",
    "FMEA_COLUMN_PATTERNS",
    "MANIFEST_FILENAMES",
    "MANIFEST_PARSERS",
    "SUPPORTED_EXTENSIONS",
    "extract_dependencies_from_manifest",
    "extract_dependency_specs_from_manifest",
    "load_dossier_from_directory",
    "normalize_residual_acceptability",
    "parse_document_bytes",
    "parse_fmea_spreadsheet",
]
