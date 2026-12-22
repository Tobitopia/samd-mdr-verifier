from __future__ import annotations

from samd_verifier.config import settings
from samd_verifier.ingestion import DossierIndex, load_dossier_from_directory
from samd_verifier.regulatory_db import RegulatoryDB
from samd_verifier.requirements import SAMD_EU_MDR_REQUIREMENTS

FORBIDDEN_DEMO_LITERALS = (
    "tidepool",
    "diy loop",
    "nct03838900",
    "862.1356",
    "jaeb",
    "51 participants",
    "2,900",
    "hba1c",
    "insulin",
    "diabetes",
    "watchos",
    "apple watch",
    "iphone",
    "icgm",
)


def test_requirements_are_device_agnostic_and_anchored_in_db() -> None:
    db = RegulatoryDB()
    db.ensure_built()

    for spec in SAMD_EU_MDR_REQUIREMENTS:
        combined = f"{spec.dossier_search_query} {spec.audit_focus}".lower()
        for literal in FORBIDDEN_DEMO_LITERALS:
            assert literal not in combined, (
                f"{spec.requirement_id} contains device-specific literal '{literal}'"
            )

        assert spec.statutory_node_ids, f"{spec.requirement_id} has no statutory_node_ids"
        for node_id in spec.statutory_node_ids:
            assert db.get_node(node_id) is not None, (
                f"{spec.requirement_id} references unknown DB node '{node_id}'"
            )


def test_generic_requirement_queries_retrieve_tidepool_evidence() -> None:
    docs, _ = load_dossier_from_directory(settings.sample_dossier_dir)
    index = DossierIndex(docs)
    try:
        for spec in SAMD_EU_MDR_REQUIREMENTS:
            hits = index.search_pages(spec.dossier_search_query, limit=4, max_per_file=2)
            assert len(hits) >= 2, (
                f"{spec.requirement_id} retrieved too few pages ({len(hits)}) with generic query"
            )
    finally:
        index.close()
