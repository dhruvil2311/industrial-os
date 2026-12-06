# Deployment

## Local containers

```bash
docker compose config --quiet
docker compose up --build
```

The default compose stack includes PostgreSQL, the Industrial OS Designer API, and a private ClamAV scanner for uploaded documents. Open `http://localhost:8000/`; API docs are at `/docs`. Factory projects are stored in PostgreSQL. The root workspace also runs with SQLite when started directly with Uvicorn.

Set a unique `POSTGRES_PASSWORD` in `.env` before starting Compose; the insecure built-in database password has been removed. Generate random values for `AUTH_SECRET` and `DOCUMENT_ENCRYPTION_KEY` rather than using the placeholders in `.env.example`.

Production readiness requires a valid `DOCUMENT_ENCRYPTION_KEY`, a mounted persistent `DOCUMENT_STORAGE_DIR`, and a reachable ClamAV `CLAMAV_HOST`. `/health/ready` returns 503 in production until all three dependencies and the database are available. The Compose stack supplies the scanner hostname and persistent named volume.

## Database migration

The database schema change is additive. Apply Alembic before deploying when using a managed database:

```bash
alembic upgrade head
```

Revisions `0002_factory_projects` through `0014_password_version` add project storage, immutable calculation/scenario/draft/energy snapshots, organization accounts, ownership constraints, and the organization equipment catalogue. Revisions `0009_project_documents` through `0014_password_version` add encrypted document metadata, candidate review, session revocation, and lifecycle study persistence and database-backed sign-in throttling and password-change session invalidation. They preserve legacy prediction audit tables. The container applies migrations before starting the API. Back up production databases according to the deployment's normal policy before applying migrations.

## Render blueprint

`render.yaml` provisions one web service and one PostgreSQL database. The blueprint no longer starts an MLflow server or scheduled forecasting job. Existing Render resources from an earlier deployment may remain until explicitly retired in Render; the new blueprint does not migrate or delete their data.

## Render scope and readiness

The current Render blueprint provisions the web service and PostgreSQL only. Its explicit `INDUSTRIAL_OS_DEMO_PREVIEW=true` mode keeps production cookies and migrations, but permits readiness without the document disk and ClamAV scanner because organization registration and document uploads are disabled in this mode. This is a demo-only deployment: do not store real project or customer data. A production Render deployment still requires persistent document storage and a reachable ClamAV scanner; Render lists persistent disks as a paid add-on. See [the no-cost OCI staging option](FREE_DEPLOYMENT.md) for a self-hosted Compose path that fits within published Always Free resource quotas but has no production SLA.

No cloud deployment has been run from this workspace. Docker Compose includes PostgreSQL and ClamAV, but this environment's Docker daemon was unavailable, so container startup and scanner image health were not verified. Local API, unit, migration, scanner-protocol, and browser tests do not substitute for a staging deployment.

The app also supports a manual, organization-scoped CSV evaluation flow; it does not require an external ERP account. It is not an automatic SFTP/API sync. See [the measured-output data contract](MEASURED_OUTPUTS_CONTRACT.md).

Configure a unique random `AUTH_SECRET` of at least 32 characters, a URL-safe-base64 `DOCUMENT_ENCRYPTION_KEY` decoding to 32 bytes, TLS, backups, a data-retention process, scanner host, and persistent storage before public production. Legacy projects remain in the legacy workspace until an administrator performs a controlled ownership migration.

## Legacy project ownership

Projects from before tenant registration stay assigned to `local-workspace`. To transfer them, prepare a reviewed JSON mapping with every current legacy project ID, its verified target organization ID, the reviewer, and the evidence reference. Run the command first without `--apply`; inspect every proposed owner and unmapped project. Re-run with `--apply` only after the map is verified:

```powershell
$env:DATABASE_URL = "postgresql+psycopg://..."
python scripts/claim_legacy_projects.py --mapping reviewed-project-owners.json
python scripts/claim_legacy_projects.py --mapping reviewed-project-owners.json --apply
```

The apply run rejects stale project sets, unknown organizations and incomplete mappings, updates project documents with their parent project, and writes an audit event for every transfer. It does not infer an owner from account registration.
Production Compose disables organization self-registration by default. Set `ALLOW_ORGANIZATION_REGISTRATION=true` only when open organization signup is intended. Configure unique `AUTH_SECRET` and a URL-safe-base64 `DOCUMENT_ENCRYPTION_KEY` that decodes to 32 bytes. The Render blueprint requires these secrets to be entered manually. It does not provision ClamAV or durable document storage, so uploaded documents remain unavailable there until a scanner and persistent storage are configured.