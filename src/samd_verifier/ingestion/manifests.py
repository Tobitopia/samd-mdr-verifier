from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Callable, Optional

DependencySpec = tuple[str, str, bool]  # (package_name, version_or_spec, is_pinned)
ManifestParserFn = Callable[[str], list[DependencySpec]]


def _parse_pep508_spec(spec: str) -> Optional[DependencySpec]:
    """Parse a single PEP 508 / requirements.txt dependency into (name, version, is_pinned)."""
    cleaned = spec.split(";", 1)[0].strip()
    if not cleaned:
        return None
    if "@" in cleaned:
        pkg = re.split(r"[\s\[@]", cleaned)[0].strip()
        return (pkg, cleaned.split("@", 1)[1].strip(), True) if pkg else None
    m_exact = re.match(r"^([A-Za-z0-9._-]+)(?:\[[^\]]*\])?\s*==\s*([^\s,;#]+)", cleaned)
    if m_exact:
        ver = m_exact.group(2).strip()
        return (m_exact.group(1), ver, "*" not in ver)
    pkg = re.split(r"[=<>!~;\[\s]", cleaned)[0].strip()
    if not pkg:
        return None
    return (pkg, cleaned[len(pkg) :].strip(), False)


def _is_npm_exact_pin(ver: str) -> bool:
    v = ver.strip()
    if not v or v.lower() in {"latest", "next", "*"}:
        return False
    return bool(re.match(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9._-]+)?$", v))


def _parse_requirements_txt(text: str) -> list[DependencySpec]:
    out: list[DependencySpec] = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        parsed = _parse_pep508_spec(line)
        if parsed:
            out.append(parsed)
    return out


def _parse_pyproject_toml(text: str) -> list[DependencySpec]:
    out: list[DependencySpec] = []
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return out

    for spec in data.get("project", {}).get("dependencies", []):
        if isinstance(spec, str):
            parsed = _parse_pep508_spec(spec)
            if parsed:
                out.append(parsed)

    poetry_deps = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
    if isinstance(poetry_deps, dict):
        for name, raw_ver in poetry_deps.items():
            if str(name).lower() == "python":
                continue
            ver_str = (
                raw_ver.get("version", "") if isinstance(raw_ver, dict) else str(raw_ver)
            ).strip()
            exact = bool(re.match(r"^=?\d+\.\d+(?:\.\d+)?(?:[-+A-Za-z0-9.]+)?$", ver_str))
            out.append((str(name), ver_str.lstrip("="), exact))
    return out


def _parse_package_json(text: str) -> list[DependencySpec]:
    out: list[DependencySpec] = []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return out
    for key in ("dependencies", "peerDependencies"):
        deps = data.get(key, {})
        if isinstance(deps, dict):
            for name, raw_ver in deps.items():
                ver_str = str(raw_ver).strip()
                out.append((str(name), ver_str, _is_npm_exact_pin(ver_str)))
    return out


def _parse_package_resolved(text: str) -> list[DependencySpec]:
    out: list[DependencySpec] = []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return out
    pins = data.get("pins") or data.get("object", {}).get("pins", [])
    for pin in pins:
        name = pin.get("identity") or pin.get("package")
        state = pin.get("state", {}) if isinstance(pin.get("state"), dict) else {}
        ver = str(state.get("version") or state.get("revision") or "").strip()
        if name:
            out.append((str(name), ver, bool(ver)))
    return out


MANIFEST_PARSERS: dict[str, ManifestParserFn] = {
    "requirements.txt": _parse_requirements_txt,
    "pyproject.toml": _parse_pyproject_toml,
    "package.json": _parse_package_json,
    "package.resolved": _parse_package_resolved,
}


def extract_dependency_specs_from_manifest(filename: str, raw_bytes: bytes) -> list[DependencySpec]:
    """Extract deduplicated (package_name, version_or_spec, is_pinned) tuples from dependency manifests."""
    parser = MANIFEST_PARSERS.get(Path(filename).name.lower())
    if parser is None:
        return []
    text = raw_bytes.decode("utf-8", errors="replace")
    deduped: dict[str, DependencySpec] = {}
    for name, version, pinned in parser(text):
        key = name.lower()
        if key not in deduped or (pinned and not deduped[key][2]):
            deduped[key] = (name, version, pinned)
    return sorted(deduped.values(), key=lambda item: item[0].lower())


def extract_dependencies_from_manifest(filename: str, raw_bytes: bytes) -> list[str]:
    """Extract third-party software package names (SOUP candidates) from common manifests."""
    return [name for name, _, _ in extract_dependency_specs_from_manifest(filename, raw_bytes)]
