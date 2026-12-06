# No-cost deployment option

## Recommendation and limits

The current Render free blueprint supports a demo-only deployment, not a production workspace. Its explicit `INDUSTRIAL_OS_DEMO_PREVIEW=true` mode keeps production cookies and migrations, but allows `/health/ready` to pass without the document disk or ClamAV scanner because organization registration and document uploads are disabled. The web filesystem is ephemeral; do not store real project or customer data. Render lists persistent disks at $0.25/GB/month, and production readiness still requires both persistent encrypted document storage and a reachable scanner. To validate on Render Hobby, the blueprint omits Preview Environments and uses the free Postgres plan's default disk size rather than requesting a custom size.

The most complete no-monthly-charge option found for a demo or staging deployment is one OCI Ampere A1 VM using only Always Free resources, running the existing Docker Compose stack (PostgreSQL, API and ClamAV) with persistent VM storage. Oracle documents 2 OCPUs, 12 GB memory and 200 GB combined boot/block storage for the Always Free allocation in the tenancy's home region. These limits can change; choose only resources labeled **Always Free** in the OCI console and do not upgrade the account.

This is not a production SLA. Always Free instances can be reclaimed after seven days below Oracle's stated CPU/network/memory usage thresholds, capacity may be unavailable, and backups/monitoring need operator attention. Free-tier signup may require a payment card and a temporary verification authorization. If a card hold is unacceptable, do not create the cloud account. Do not use the trial credits or any resource not explicitly marked Always Free.

Official terms:

- [OCI Always Free resources and quotas](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
- [OCI Free Tier conditions](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm)
- [Render pricing](https://render.com/pricing)

## Prepare an OCI demo/staging VM

1. In the tenancy home region, create one Ubuntu 24.04 ARM VM with no more than 2 OCPUs, 12 GB memory, and a 50 GB boot volume. Confirm every selected resource is labeled Always Free. Do not provision trial-credit or paid resources.
2. Create a DNS A record pointing a domain you control to the VM's public IPv4 address. Configure the OCI network security list and host firewall to allow inbound TCP 22, 80 and 443 only. Do not expose port 8000 or PostgreSQL port 5432 to the internet.
3. Install Docker Engine and the Docker Compose plugin using [Docker's Ubuntu instructions](https://docs.docker.com/engine/install/ubuntu/). Clone this repository on the VM.
4. Copy `.env.example` to `.env`. Set a unique alphanumeric `POSTGRES_PASSWORD`, a random `AUTH_SECRET` of at least 32 characters, a URL-safe-base64 `DOCUMENT_ENCRYPTION_KEY` decoding to 32 bytes, `CORS_ORIGINS` to the HTTPS origin, and `APP_DOMAIN` to the DNS name. Never commit `.env` or paste secrets into support/chat.
5. From the repository root, start the stack with TLS:

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build
   docker compose -f docker-compose.yml -f docker-compose.tls.yml ps
   ```

   Caddy obtains and renews a public TLS certificate when DNS and ports 80/443 are reachable. PostgreSQL and encrypted documents use persistent Docker volumes on the VM's boot disk. The first ClamAV startup downloads signature databases and can take several minutes.
6. Verify `https://<your-domain>/health/ready` returns HTTP 200 and `/` serves the workspace. A readiness failure is a deployment failure: inspect `docker compose logs api antivirus caddy`, fix the dependency, and do not bypass the health gate.
7. Configure and test encrypted off-instance backups before using real customer data. A local Docker volume is persistent across container restarts, not a backup or disaster-recovery strategy.

Do not expose an unauthenticated or non-TLS instance to real customer data. This no-cost path is appropriate only for a demo/staging workload until availability, restore, security and engineering validation are independently reviewed.

## Runtime limitations in this workspace

The Compose and TLS files can be validated locally, but the Docker daemon was unavailable in the development environment, and no OCI account, VM, DNS domain, or cloud credentials are configured here. Therefore no cloud resources were created and no remote deployment is claimed.
