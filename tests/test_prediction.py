from ai_models.congestion_model import make_synthetic_training_data, predict_congestion, train_and_evaluate


def test_training_pipeline_labels_metrics_as_synthetic():
    _,_,metrics=train_and_evaluate()
    assert metrics["test_rows"] > 0
    assert "synthetic" in metrics["data_note"].lower()


def test_congestion_prediction_has_probability_and_delay():
    features={"trains_in_section":5,"arrivals_per_hour":10,"departures_per_hour":9,
        "historical_delay_minutes":12,"capacity":1,"hour_of_day":18,"priority_mean":2,"weather_impact":8}
    result=predict_congestion(features)
    assert 0 <= result["probability"] <= 1
    assert result["expected_delay_minutes"] >= 0
    assert "not an operationally validated" in result["model_note"]


def test_synthetic_training_data_is_reproducible():
    first=make_synthetic_training_data(n_samples=25)
    second=make_synthetic_training_data(n_samples=25)
    assert (first[0] == second[0]).all()
    assert (first[1] == second[1]).all()
