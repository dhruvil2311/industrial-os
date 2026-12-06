"""Dry-run-first migration of pre-tenant projects using an explicit reviewed map."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import select

from tmt_mlops.db.session import get_session_factory, init_db
from tmt_mlops.industrial.identity import Organization
from tmt_mlops.industrial.models import FactoryDocument, FactoryProject
from tmt_mlops.services.audit import record_event


def load_mapping(path: Path) -> dict[str, dict[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
        raise ValueError("Mapping file must contain an object named 'projects'")
    mapping = data["projects"]
    for project_id, row in mapping.items():
        if not isinstance(row, dict) or not row.get("organization_id"):
            raise ValueError(f"Project {project_id} requires organization_id")
        if not row.get("verified_by") or not row.get("verification_reference"):
            raise ValueError(f"Project {project_id} requires verified_by and verification_reference")
    return mapping


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mapping", required=True, type=Path, help="Reviewed JSON project-to-organization map")
    parser.add_argument("--apply", action="store_true", help="Apply the exact reviewed map; default is a dry run")
    args = parser.parse_args()
    mapping = load_mapping(args.mapping)
    init_db()

    with get_session_factory()() as session:
        legacy = session.scalars(select(FactoryProject).where(
            FactoryProject.organization_id == "local-workspace"
        ).order_by(FactoryProject.id)).all()
        legacy_ids = {project.id for project in legacy}
        supplied_ids = set(mapping)
        missing = sorted(legacy_ids - supplied_ids)
        stale = sorted(supplied_ids - legacy_ids)
        organizations = {item.id for item in session.scalars(select(Organization)).all()}
        unknown_orgs = sorted({row["organization_id"] for row in mapping.values()} - organizations)
        if stale or unknown_orgs:
            raise ValueError(f"Invalid map: non-legacy project IDs={stale}; unknown organizations={unknown_orgs}")
        plan = [{"project_id": project.id, "project_name": project.name,
                 "from_organization": project.organization_id,
                 "to_organization": mapping[project.id]["organization_id"],
                 "verified_by": mapping[project.id]["verified_by"],
                 "verification_reference": mapping[project.id]["verification_reference"]}
                for project in legacy if project.id in mapping]

    print(json.dumps({"mode": "apply" if args.apply else "dry_run", "projects_to_transfer": plan,
                      "unmapped_legacy_project_ids": missing}, indent=2))
    if not args.apply:
        return 0
    if missing:
        raise ValueError("Apply requires an explicit verified mapping for every legacy project")

    with get_session_factory().begin() as session:
        current_ids = set(session.scalars(select(FactoryProject.id).where(
            FactoryProject.organization_id == "local-workspace"
        )).all())
        if current_ids != supplied_ids:
            raise RuntimeError("Legacy project set changed since review; rerun the dry run with a new map")
        for project_id, row in mapping.items():
            project = session.get(FactoryProject, project_id)
            project.organization_id = row["organization_id"]
            documents = session.scalars(select(FactoryDocument).where(
                FactoryDocument.project_id == project_id
            )).all()
            for document in documents:
                document.organization_id = row["organization_id"]

    for item in plan:
        record_event("legacy_project_ownership_transferred", "Legacy project ownership transferred using reviewed map", metadata=item)
    print(f"Transferred {len(plan)} legacy projects to the explicitly mapped organizations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
