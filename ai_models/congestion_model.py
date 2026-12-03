"""Synthetic-data baseline models; output is for demonstration, not operational forecasting."""
from functools import lru_cache

import numpy as np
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


def predict_congestion(features):
    x = np.array([[float(features.get(name, 0)) for name in FEATURES]])
    classifier, regressor, metrics = train_and_evaluate()
    return {"probability": float(classifier.predict_proba(x)[0, 1]),
        "label": "High" if classifier.predict_proba(x)[0, 1] >= 0.5 else "Normal",
        "expected_delay_minutes": float(regressor.predict(x)[0]), "metrics": metrics,
        "model_note": "Synthetic-data demonstration only; not an operationally validated forecast."}
