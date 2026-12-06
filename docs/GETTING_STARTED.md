# Getting Started — Industrial OS Designer

This is the supported application workflow. Historical demand-modeling scripts are retained for reproducibility but are not part of the served product.

## Prerequisites

- Python 3.11
- Docker Desktop / Docker Engine (for the full Compose stack)
- Git

## Start the application

```bash
pip install -r requirements.txt -r requirements-dev.txt
pip install -e .
uvicorn tmt_mlops.api.main:app --reload
```

Open `http://127.0.0.1:8000/`. For PostgreSQL, TLS, document scanning and production configuration, follow [Deployment](DEPLOYMENT.md).

## Historical demand-model pipeline (not connected to the product)

The legacy pipeline below is retained for reproducible research only. It does not power the Industrial OS workspace, and synthetic evaluation is not evidence of plant performance. Its default registry name is `industrial-os-legacy-demand`.

To reproduce its local data preparation:

```bash
python -m tmt_mlops.data.generate
python -m tmt_mlops.pipeline.ingest
python -m tmt_mlops.pipeline.validate
python -m tmt_mlops.pipeline.transform
```

Legacy MLflow/Airflow serving and model promotion are not supported deployment paths for this product.
