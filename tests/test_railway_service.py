from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import services.railway_service as railway_service
from database.db import Base
from database.models import RailwaySection, Station, Train
from services.railway_service import OperationError


@pytest.fixture
def isolated_database(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread":False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(railway_service, "SessionLocal", sessions)
    with sessions.begin() as session:
        first = Station(code="AAA", name="Alpha", latitude=20.0, longitude=72.0)
        second = Station(code="BBB", name="Beta", latitude=21.0, longitude=73.0)
        session.add_all([first, second])
        session.flush()
        section = RailwaySection(code="S-1", from_station_id=first.id, to_station_id=second.id,
            distance_km=20, capacity=1, tracks=1, direction="forward", headway_minutes=4,
            is_available=True)
        session.add(section)
        session.flush()
        ids = {"first_station":first.id, "second_station":second.id, "section":section.id}
    yield sessions, ids
    engine.dispose()


def test_train_crud_and_section_headway_are_persisted(isolated_database):
    sessions, ids = isolated_database
    train_id = railway_service.create_train(number="T100", name="Demo train", category="Express",
        source_station_id=ids["first_station"], destination_station_id=ids["second_station"],
        priority=2)
    railway_service.update_train(train_id, delay_minutes=12, status="delayed", priority=1)
    railway_service.update_section(ids["section"], headway_minutes=7)
    train = next(row for row in railway_service.list_trains() if row["id"] == train_id)
    section = next(row for row in railway_service.list_sections() if row["id"] == ids["section"])
    assert train["delay_minutes"] == 12 and train["priority"] == 1
    assert section["headway_minutes"] == 7
    with pytest.raises(OperationError, match="already exists"):
        railway_service.create_train(number="T100", name="Duplicate", category="Express",
            source_station_id=ids["first_station"], destination_station_id=ids["second_station"],
            priority=2)


def test_section_entry_exit_checks_track_capacity_and_records_positions(isolated_database):
    sessions, ids = isolated_database
    first_train = railway_service.create_train(number="T101", name="First", category="Passenger",
        source_station_id=ids["first_station"], destination_station_id=ids["second_station"], priority=3)
    second_train = railway_service.create_train(number="T102", name="Second", category="Freight",
        source_station_id=ids["first_station"], destination_station_id=ids["second_station"], priority=4)
    now = datetime.now()
    first_reservation = railway_service.create_section_reservation(train_id=first_train,
        section_id=ids["section"], entry_time=now-timedelta(minutes=2),
        exit_time=now+timedelta(minutes=18), direction="forward")
    second_reservation = railway_service.create_section_reservation(train_id=second_train,
        section_id=ids["section"], entry_time=now, exit_time=now+timedelta(minutes=15),
        direction="forward")
    with pytest.raises(OperationError, match="only permits forward"):
        railway_service.create_section_reservation(train_id=second_train,
            section_id=ids["section"], entry_time=now, exit_time=now+timedelta(minutes=15),
            direction="reverse")
    railway_service.record_section_entry(first_reservation)
    with pytest.raises(OperationError, match="already occupied"):
        railway_service.record_section_entry(second_reservation)
    railway_service.record_section_exit(first_reservation)
    with sessions() as session:
        completed = session.scalar(select(railway_service.SectionReservation)
            .where(railway_service.SectionReservation.id == first_reservation))
        positions = session.scalars(select(railway_service.TrainPosition)
            .where(railway_service.TrainPosition.train_id == first_train)).all()
    assert completed.status == "completed"
    assert len(positions) == 2
