from __future__ import annotations

import logging
import os

import joblib
import mlflow
import mlflow.sklearn
import pandas as pd

from tmt_mlops.model.factory import build_pipeline
from tmt_mlops.utils.config import load_config, load_params, root_path
from tmt_mlops.utils.logging import configure_logging
from tmt_mlops.utils.mlflow_utils import configure_mlflow

logger = logging.getLogger(__name__)


def main() -> None:
    configure_logging()
    config = load_config()
    params = load_params()
    configure_mlflow(config)
    train_path = root_path(config["data"]["processed_train_path"])
    train_df = pd.read_csv(train_path)
    target = config["data"]["target"]
    feature_cols = [
        "sku", "region", "price_per_ton", "competitor_price_per_ton", "inventory_tons",
        "promotion", "holiday", "rainfall_mm", "temperature_c", "orders_count",
        "lag_1_demand_tons", "lag_7_demand_tons", "lag_28_demand_tons", "rolling_7_mean",
        "rolling_28_mean", "day_of_week", "day_of_month", "month", "is_month_end"
    ]
    X = train_df[feature_cols]
    y = train_df[target]
    provenance_values = set(train_df.get("data_provenance", pd.Series(dtype=str)).dropna().astype(str))
    data_provenance = (
        next(iter(provenance_values))
        if len(provenance_values) == 1
        else "mixed_or_unverified"
    )
    data_source = (
        "generated_demo" if data_provenance.startswith("synthetic")
        else "measured_import" if data_provenance == "measured"
        else "unverified"
    )
    effective_model_params = params["model"].copy()
    if os.getenv("EXPERIMENT_LR"):
        effective_model_params["learning_rate"] = float(os.environ["EXPERIMENT_LR"])
    if os.getenv("EXPERIMENT_MAX_ITER"):
        effective_model_params["max_iter"] = int(os.environ["EXPERIMENT_MAX_ITER"])
    effective_params = {**params, "model": effective_model_params}
    model = build_pipeline(effective_params)
    run_name = os.getenv("EXPERIMENT_NAME_SUFFIX", "candidate-training")
    with mlflow.start_run(run_name=run_name) as run:
        model.fit(X, y)
        mlflow.log_params(effective_model_params)
        mlflow.log_param("train_rows", len(train_df))
        mlflow.log_param("feature_count", len(feature_cols))
        mlflow.set_tag("model_stage", "candidate")
        mlflow.set_tag("experiment_name", run_name)
        mlflow.set_tag("reproducible", "true")
        mlflow.set_tag("data_source", data_source)
        mlflow.set_tag("data_provenance", data_provenance)
        mlflow.sklearn.log_model(model, "model")
        run_id_path = root_path("models/run_id.txt")
        run_id_path.parent.mkdir(parents=True, exist_ok=True)
        run_id_path.write_text(run.info.run_id, encoding="utf-8")
    candidate_path = root_path("models/candidate.joblib")
    candidate_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, candidate_path)
    logger.info("Trained candidate model; run_id=%s", run.info.run_id)


if __name__ == "__main__":
    main()
