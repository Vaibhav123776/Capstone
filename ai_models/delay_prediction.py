"""Delay-estimation entry point using the synthetic-data baseline pipeline."""
from ai_models.congestion_model import predict_congestion


def predict_delay(features):
    result = predict_congestion(features)
    return {"expected_delay_minutes": result["expected_delay_minutes"],
            "model_note": result["model_note"], "evaluation": result["metrics"]}
