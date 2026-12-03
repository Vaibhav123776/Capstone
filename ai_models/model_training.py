"""Training/evaluation pipeline for the reproducible synthetic baseline."""
from ai_models.congestion_model import train_and_evaluate


def train_baselines():
    _, _, metrics = train_and_evaluate()
    return metrics
