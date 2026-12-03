from services.dataset_service import generate_sample_datasets, save_sample_datasets


def test_sample_datasets_have_expected_sizes_and_simulated_labels():
    datasets = generate_sample_datasets()
    assert len(datasets["stations.csv"]) == 10
    assert len(datasets["sections.csv"]) == 16
    assert len(datasets["trains.csv"]) == 25
    assert len(datasets["schedules.csv"]) == 25
    assert len(datasets["synthetic_congestion_training.csv"]) == 2400
    assert datasets["trains.csv"]["simulated"].all()
    assert {"congestion_label", "expected_delay_minutes"} <= set(datasets["synthetic_congestion_training.csv"].columns)


def test_sample_datasets_can_be_saved_to_a_folder(tmp_path):
    saved = save_sample_datasets(tmp_path)
    assert len(saved) == 7
    assert all(path.exists() and path.stat().st_size > 0 for path in saved)
