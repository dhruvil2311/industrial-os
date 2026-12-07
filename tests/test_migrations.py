from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_revision_ids_fit_alembic_version_column():
    project_root = Path(__file__).resolve().parents[1]
    config = Config(str(project_root / "alembic.ini"))
    scripts = ScriptDirectory.from_config(config)

    overlong_revisions = [
        revision.revision
        for revision in scripts.walk_revisions()
        if len(revision.revision) > 32
    ]

    assert overlong_revisions == []
