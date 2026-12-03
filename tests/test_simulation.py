from datetime import datetime, timedelta

from modules.simulation.engine import simulate_schedule


def test_what_if_reports_platform_conflict_without_applying_changes():
    start=datetime(2026,12,3,8)
    rows=[
        {"id":1,"train_id":1,"train":"T1","arrival":start,"departure":start+timedelta(minutes=10),"platform_id":1,"dwell_minutes":10,"train_delay":0},
        {"id":2,"train_id":2,"train":"T2","arrival":start+timedelta(minutes=10),"departure":start+timedelta(minutes=20),"platform_id":1,"dwell_minutes":10,"train_delay":0},
    ]
    result=simulate_schedule(rows,delay_by_train={1:5})
    assert result["original_platform_conflicts"] == 0
    assert result["predicted_platform_conflicts"] == 1
    assert result["applied_to_database"] is False


def test_what_if_detects_declared_section_capacity_and_track_load():
    start=datetime(2026,12,3,8)
    reservations=[
        {"section_id":8,"code":"S8","capacity":1,"train_id":1,"entry":start,"exit":start+timedelta(minutes=20),"status":"planned"},
        {"section_id":8,"code":"S8","capacity":1,"train_id":2,"entry":start+timedelta(minutes=5),"exit":start+timedelta(minutes=30),"status":"planned"},
    ]
    result=simulate_schedule([],section_reservations=reservations)
    assert result["original_section_capacity_conflicts"] == 1
    assert result["predicted_section_capacity_conflicts"] == 1


def test_what_if_edits_times_and_priority_without_mutating_input():
    start = datetime(2026, 12, 3, 8)
    schedule = {"id": 1, "train_id": 7, "train": "T7", "arrival": start,
        "departure": start+timedelta(minutes=10), "platform_id": 2,
        "priority": 4, "train_delay": 3, "dwell_minutes": 10}
    result = simulate_schedule([schedule], arrival_by_schedule={1: start+timedelta(minutes=5)},
        departure_by_schedule={1: start+timedelta(minutes=25)}, priority_by_train={7: 1})
    simulated = result["schedule_preview"][0]
    assert simulated["arrival"] == start+timedelta(minutes=5)
    assert simulated["departure"] == start+timedelta(minutes=25)
    assert simulated["priority"] == 1
    assert result["predicted_total_delay_minutes"] == 8
    assert schedule["arrival"] == start and schedule["priority"] == 4


def test_what_if_adds_congestion_to_a_section_without_existing_reservations():
    result = simulate_schedule([], added_section_load={9:{"count":2,"capacity":1,"code":"S9"}})
    assert result["predicted_section_capacity_conflicts"] == 1
    assert result["section_occupancy"][0]["section"] == "S9"
