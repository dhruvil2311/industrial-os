# Architecture decisions

## Keep the existing serving framework

The repository already uses FastAPI, SQLAlchemy, PostgreSQL/SQLite, Alembic, and a static HTML entry point. These remain sufficient for the first project-centric engineering workflow. A frontend framework migration is not required for this slice.

## Use deterministic calculations for engineering values

The steel re-rolling screening engine is ordinary versioned Python code. It uses entered values and reports missing prices as incomplete. No LLM or trained model creates process coefficients, equipment prices, savings, or feasibility claims.

## Preserve the prior schema while adding project records

Factory project storage is added with Alembic revision `0002_factory_projects`. The existing prediction audit tables are left intact for migration safety. Old model and data artifacts are disconnected from the runtime and excluded from the container.

## Keep project data in one reporting currency

A calculated case requires an explicit three-letter reporting currency. The user must enter every price and cost in that currency; the application performs no foreign-exchange conversion.

## Make process support explicit

Steel re-rolling is marked screening-supported. Foundry, forging, and cement appear in the process catalog as research-stage and cannot be calculated. Each additional route needs its own reviewed process model.

## Enforce organization scoping; production integration still requires review

The current application has organization accounts, roles, and tenant-scoped project/document APIs with authentication and CSRF controls. This does not by itself establish production readiness: deployment secrets, external email delivery, persistent document storage, scanner availability, backup/restore, and independent cross-tenant security review still need verification.
