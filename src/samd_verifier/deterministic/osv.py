from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Callable, Optional

OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"
OSVQueryFn = Callable[[list[tuple[str, str, str]]], list[tuple[str, str, list[str]]]]


def manifest_osv_ecosystem(filename: str) -> Optional[str]:
    lower = Path(filename).name.lower()
    if lower in {"requirements.txt", "pyproject.toml"}:
        return "PyPI"
    if lower == "package.json":
        return "npm"
    if lower == "package.resolved":
        return "SwiftURL"
    return None


def query_osv_vulnerabilities(
    packages: list[tuple[str, str, str]],
    timeout_s: float = 10.0,
) -> list[tuple[str, str, list[str]]]:
    """Query OSV.dev batch API for known CVEs on pinned (ecosystem, name, version) tuples."""
    if not packages:
        return []
    payload = {
        "queries": [
            {"package": {"name": name, "ecosystem": eco}, "version": version}
            for eco, name, version in packages
        ]
    }
    req = urllib.request.Request(
        OSV_BATCH_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "samd-mdr-verifier"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    vulnerable: list[tuple[str, str, list[str]]] = []
    for (_, name, version), res in zip(packages, body.get("results", [])):
        vulns = [str(v.get("id")) for v in res.get("vulns", []) if v.get("id")]
        if vulns:
            vulnerable.append((name, version, vulns))
    return vulnerable
