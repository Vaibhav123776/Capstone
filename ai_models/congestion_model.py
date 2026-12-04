"""Synthetic-data baseline models; output is for demonstration, not operational forecasting."""
from functools import lru_cache

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import accuracy_score, mean_absolute_error, roc_auc_score
from sklearn.model_selection import train_test_split

FEATURES = ["trains_in_section", "arrivals_per_hour", "departures_per_hour",
            "historical_delay_minutes", "capacity", "hour_of_day", "priority_mean", "weather_impact"]


def make_synthetic_training_data(n_samples=2400, seed=25022):
    rng = np.random.default_rng(seed)
    x = np.column_stack([
        rng.integers(0, 9, n_samples), rng.integers(0, 18, n_samples),
        rng.integers(0, 18, n_samples), rng.gamma(2.0, 7.0, n_samples),
        rng.integers(1, 5, n_samples), rng.integers(0, 24, n_samples),
        rng.uniform(1, 5, n_samples), rng.integers(0, 20, n_samples),
    ]).astype(float)
    score = (0.9*x[:,0] + 0.45*(x[:,1]+x[:,2]) + 0.09*x[:,3] - 1.4*x[:,4]
             + 0.12*np.maximum(0, 8-np.abs(x[:,5]-17)) + 0.7*x[:,6] + 0.22*x[:,7] - 9)
    y = (score + rng.normal(0, 2.5, n_samples) > 0).astype(int)
    delay = np.maximum(0, 1.8*x[:,0] + 0.65*(x[:,1]+x[:,2]) + 0.16*x[:,3]
                       - 1.9*x[:,4] + 0.8*x[:,6] + 0.35*x[:,7] + rng.normal(0, 5, n_samples))
    return x, y, delay


@lru_cache(maxsize=1)
def train_and_evaluate():
    x, y, delay = make_synthetic_training_data()
    x_train, x_test, y_train, y_test, d_train, d_test = train_test_split(
        x, y, delay, test_size=0.25, random_state=42, stratify=y)
    classifier = RandomForestClassifier(n_estimators=160, max_depth=9, min_samples_leaf=3,
        class_weight="balanced", random_state=42)
    regressor = RandomForestRegressor(n_estimators=160, max_depth=9, min_samples_leaf=3, random_state=42)
    classifier.fit(x_train, y_train)
    regressor.fit(x_train, d_train)
    probabilities = classifier.predict_proba(x_test)[:, 1]
    metrics = {"accuracy": float(accuracy_score(y_test, probabilities >= 0.5)),
        "roc_auc": float(roc_auc_score(y_test, probabilities)),
        "delay_mae_minutes": float(mean_absolute_error(d_test, regressor.predict(x_test))),
        "test_rows": int(len(y_test)), "training_rows": int(len(y_train)),
        "data_note": "Metrics evaluate a model on generated synthetic data; they do not establish accuracy on real railway traffic."}
    return classifier, regressor, metrics


def train_and_evaluate_frame(frame):
    """Fit the congestion models using an uploaded, labeled training CSV."""
    required = set(FEATURES) | {"congestion_label", "expected_delay_minutes"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError("Training CSV is missing columns: " + ", ".join(missing))
    data = frame[list(FEATURES) + ["congestion_label", "expected_delay_minutes"]].copy()
    for column in data.columns:
        data[column] = pd.to_numeric(data[column], errors="coerce")
    values = data.to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("Training CSV must contain finite numeric values only.")
    raw_labels = data["congestion_label"].to_numpy(dtype=float)
    if not np.equal(raw_labels, np.floor(raw_labels)).all():
        raise ValueError("congestion_label must contain whole numbers, 0 or 1.")
    labels = raw_labels.astype(int)
    if not np.isin(labels, [0, 1]).all():
        raise ValueError("congestion_label must contain only 0 or 1.")
    if len(data) < 20 or min(np.sum(labels == 0), np.sum(labels == 1)) < 4:
        raise ValueError("Training CSV needs at least 20 rows and four examples of each label.")
    x = data[FEATURES].to_numpy(dtype=float)
    delay = data["expected_delay_minutes"].to_numpy(dtype=float)
    x_train, x_test, y_train, y_test, d_train, d_test = train_test_split(
        x, labels, delay, test_size=0.25, random_state=42, stratify=labels)
    classifier = RandomForestClassifier(n_estimators=160, max_depth=9, min_samples_leaf=3,
        class_weight="balanced", random_state=42)
    regressor = RandomForestRegressor(n_estimators=160, max_depth=9, min_samples_leaf=3,
        random_state=42)
    classifier.fit(x_train, y_train)
    regressor.fit(x_train, d_train)
    probabilities = classifier.predict_proba(x_test)[:, 1]
    metrics = {"accuracy": float(accuracy_score(y_test, probabilities >= 0.5)),
        "roc_auc": float(roc_auc_score(y_test, probabilities)),
        "delay_mae_minutes": float(mean_absolute_error(d_test, regressor.predict(x_test))),
        "test_rows": int(len(y_test)), "training_rows": int(len(y_train)),
        "data_note": "Metrics use a holdout split from the uploaded labeled CSV; they depend on the uploaded data and labels and are not independently validated."}
    return classifier, regressor, metrics



def predict_congestion_from_operational_data(features):
    """Return a transparent advisory estimate from the currently uploaded operational records."""
    capacity = max(1.0, float(features.get("capacity", 1)))
    occupancy = max(0.0, float(features.get("trains_in_section", 0))) / capacity
    traffic = max(0.0, float(features.get("arrivals_per_hour", 0)) +
        float(features.get("departures_per_hour", 0)))
    delay = max(0.0, float(features.get("historical_delay_minutes", 0)))
    weather = max(0.0, float(features.get("weather_impact", 0)))

    # This is an interpretable heuristic, not a learned or validated prediction.
    score = (-2.4 + 1.2 * min(occupancy, 2.0) + 0.12 * min(traffic, 12.0)
        + 0.035 * min(delay, 90.0) + 0.035 * min(weather, 45.0))
    probability = float(1.0 / (1.0 + np.exp(-score)))
    expected_delay = max(0.0, 5.0 * max(0.0, occupancy - 0.5)
        + 0.25 * traffic + 0.35 * delay + 0.2 * weather - 2.0)
    return {"probability": probability, "label": "High" if probability >= 0.5 else "Normal",
        "expected_delay_minutes": expected_delay,
        "model_note": "Rules-based estimate from active uploaded operational records; not trained or validated."}

def predict_congestion(features, model_bundle=None):
    x = np.array([[float(features.get(name, 0)) for name in FEATURES]])
    classifier, regressor, metrics = model_bundle or train_and_evaluate()
    probability = float(classifier.predict_proba(x)[0, 1])
    return {"probability": probability,
        "label": "High" if probability >= 0.5 else "Normal",
        "expected_delay_minutes": float(regressor.predict(x)[0]), "metrics": metrics,
        "model_note": metrics["data_note"]}
