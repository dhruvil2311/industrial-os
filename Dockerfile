FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src \
    DATABASE_URL=sqlite:////app/data/industrial_os.db

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev && rm -rf /var/lib/apt/lists/* && mkdir -p /app/data/documents

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt
COPY alembic.ini README.md pyproject.toml ./
COPY alembic ./alembic
COPY web ./web
COPY scripts/healthcheck.py ./scripts/healthcheck.py
COPY src/tmt_mlops/__init__.py ./src/tmt_mlops/__init__.py
COPY src/tmt_mlops/api/__init__.py ./src/tmt_mlops/api/__init__.py
COPY src/tmt_mlops/api/main.py ./src/tmt_mlops/api/main.py
COPY src/tmt_mlops/db ./src/tmt_mlops/db
COPY src/tmt_mlops/industrial ./src/tmt_mlops/industrial
COPY src/tmt_mlops/model/__init__.py src/tmt_mlops/model/production_gate.py src/tmt_mlops/model/validation.py ./src/tmt_mlops/model/
COPY src/tmt_mlops/services/audit.py ./src/tmt_mlops/services/audit.py
COPY src/tmt_mlops/utils/__init__.py ./src/tmt_mlops/utils/__init__.py
COPY src/tmt_mlops/utils/logging.py ./src/tmt_mlops/utils/logging.py
RUN useradd --create-home --uid 10001 appuser && chown -R appuser:appuser /app

USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python scripts/healthcheck.py || exit 1
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn tmt_mlops.api.main:app --host 0.0.0.0 --port 8000"]
