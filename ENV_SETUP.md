# Environment Setup

Industrial OS Designer reads configuration from environment variables. Start from the safe template:

```powershell
Copy-Item .env.example .env
```

For local development, set a unique `AUTH_SECRET`; the default SQLite URL is suitable only for local use. For Docker Compose, also set a unique `POSTGRES_PASSWORD`, a URL-safe-base64 `DOCUMENT_ENCRYPTION_KEY` decoding to 32 bytes, `CORS_ORIGINS`, and `APP_DOMAIN` as described in [Deployment](docs/DEPLOYMENT.md).

Never commit `.env`, database files, uploaded documents, encryption keys, passwords, cloud credentials, or provider tokens. The repository ignores local environments and document storage.

The Render blueprint is a preview configuration, not a production-ready free host: free storage is ephemeral and the production readiness check requires persistent encrypted-document storage and a reachable ClamAV scanner. See [free deployment options and limitations](docs/FREE_DEPLOYMENT.md). No cloud account, service, or live URL is configured yet.

For the supported local application workflow, see [Getting Started](docs/GETTING_STARTED.md).
