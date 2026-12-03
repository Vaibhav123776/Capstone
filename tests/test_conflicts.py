from datetime import datetime, timedelta
from types import SimpleNamespace

from services.conflict_service import _platform_conflicts, _section_conflicts, _unavailable_platform_conflicts


def test_platform_overlap_and_headway_are_distinct():
    start = datetime(2026, 12, 3, 8)
    rows = [
        SimpleNamespace(id=1, train_id=1, platform_id=7, scheduled_arrival=start, scheduled_departure=start+timedelta(minutes=10)),
        SimpleNamespace(id=2, train_id=2, platform_id=7, scheduled_arrival=start+timedelta(minutes=5), scheduled_departure=start+timedelta(minutes=15)),
        SimpleNamespace(id=3, train_id=3, platform_id=7, scheduled_arrival=start+timedelta(minutes=17), scheduled_departure=start+timedelta(minutes=25)),
    ]
    result = _platform_conflicts(rows, 5)
    assert any(row["conflict_type"] == "platform_overlap" and row["train_ids"] == [1,2] for row in result)
    assert any(row["conflict_type"] == "platform_headway" and row["train_ids"] == [2,3] for row in result)


def test_closed_platform_assignment_is_flagged():
    schedule = SimpleNamespace(id=1, train_id=9, platform_id=4)
    platform = SimpleNamespace(id=4, status="maintenance")
    result = _unavailable_platform_conflicts([schedule], {4:platform})
    assert result[0]["conflict_type"] == "platform_unavailable"
    assert result[0]["train_ids"] == [9]


def test_section_capacity_and_physical_track_checks():
    start = datetime(2026, 12, 3, 8)
    section = SimpleNamespace(capacity=3, headway_minutes=5)
    rows = [
        SimpleNamespace(id=1, train_id=1, section_id=4, track_number=1, direction="forward", status="planned", entry_time=start, exit_time=start+timedelta(minutes=20)),
        SimpleNamespace(id=2, train_id=2, section_id=4, track_number=1, direction="reverse", status="planned", entry_time=start+timedelta(minutes=1), exit_time=start+timedelta(minutes=15)),
        SimpleNamespace(id=3, train_id=3, section_id=4, track_number=2, direction="forward", status="planned", entry_time=start+timedelta(minutes=2), exit_time=start+timedelta(minutes=17)),
    ]
    result = _section_conflicts(rows, {4: section})
    assert any(row["conflict_type"] == "section_track_overlap" for row in result)
    assert not any(row["conflict_type"] == "section_capacity" for row in result)
