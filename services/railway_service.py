"""Transactional write operations for the simulated operations database."""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from database.db import SessionLocal
from database.models import (OperatorDecision, Platform, RailwaySection, Schedule,
                             SectionReservation, Station, Train, TrainPosition, WeatherRecord)


class OperationError(ValueError):
    """A user-correctable operational validation error."""


def list_trains():
    with SessionLocal() as session:
        rows = session.execute(select(Train, Station.name.label("source"), Station.code.label("source_code"))
            .join(Station, Train.source_station_id == Station.id).order_by(Train.number)).all()
        destinations = dict(session.execute(select(Train.id, Station.name)
            .join(Station, Train.destination_station_id == Station.id)).all())
        result = []
        for train, source, source_code in rows:
            result.append({"id": train.id, "number": train.number, "name": train.name,
                "category": train.category, "source": source, "source_code": source_code,
                "source_station_id": train.source_station_id,
                "destination_station_id": train.destination_station_id,
                "destination": destinations[train.id], "status": train.status,
                "priority": train.priority, "is_emergency": train.is_emergency,
                "speed_kmph": train.speed_kmph, "delay_minutes": train.delay_minutes,
                "simulated": train.simulated})
        return result


def create_train(*, number, name, category, source_station_id, destination_station_id,
                 priority, status="scheduled", is_emergency=False):
    if not number.strip() or not name.strip():
        raise OperationError("Train number and name are required.")
    if source_station_id == destination_station_id:
        raise OperationError("Source and destination must be different stations.")
    with SessionLocal.begin() as session:
        train = Train(number=number.strip(), name=name.strip(), category=category,
            source_station_id=source_station_id, destination_station_id=destination_station_id,
            priority=priority, status=status, is_emergency=is_emergency, simulated=True)
        session.add(train)
        try:
            session.flush()
        except IntegrityError as exc:
            raise OperationError("That train number already exists or a selected station is invalid.") from exc
        return train.id


def update_train(train_id, **changes):
    allowed = {"name", "category", "status", "priority", "delay_minutes", "speed_kmph", "is_emergency",
               "source_station_id", "destination_station_id"}
    with SessionLocal.begin() as session:
        train = session.get(Train, train_id)
        if train is None:
            raise OperationError("Train not found.")
        for key, value in changes.items():
            if key in allowed and value is not None:
                setattr(train, key, value)
        if train.source_station_id == train.destination_station_id:
            raise OperationError("Source and destination must be different stations.")
        return train.id


def delete_train(train_id):
    with SessionLocal.begin() as session:
        train = session.get(Train, train_id)
        if train is None:
            raise OperationError("Train not found.")
        session.delete(train)


def list_stations():
    with SessionLocal() as session:
        return [{"id": s.id, "code": s.code, "name": s.name, "latitude": s.latitude, "longitude": s.longitude}
                for s in session.scalars(select(Station).order_by(Station.name)).all()]


def create_station(*, code, name, latitude, longitude, platform_count=1):
    if not code.strip() or not name.strip() or platform_count < 1:
        raise OperationError("Station code, name, and at least one platform are required.")
    with SessionLocal.begin() as session:
        station = Station(code=code.strip().upper(), name=name.strip(), latitude=latitude, longitude=longitude)
        session.add(station)
        try:
            session.flush()
        except IntegrityError as exc:
            raise OperationError("Station code already exists.") from exc
        for number in range(1, platform_count+1):
            session.add(Platform(station_id=station.id, number=number))
        return station.id


def list_sections():
    with SessionLocal() as session:
        rows = session.execute(select(RailwaySection, Station.name.label("from_name"), Station.code.label("from_code"))
            .join(Station, RailwaySection.from_station_id == Station.id).order_by(RailwaySection.code)).all()
        stations = {s.id: s for s in session.scalars(select(Station)).all()}
        return [{"id": sec.id, "code": sec.code, "from_station": from_name, "from_code": from_code,
            "to_station": stations[sec.to_station_id].name, "to_station_id": sec.to_station_id,
            "from_station_id": sec.from_station_id, "distance_km": sec.distance_km, "capacity": sec.capacity,
            "tracks": sec.tracks, "headway_minutes": sec.headway_minutes,
            "direction": sec.direction, "is_available": sec.is_available}
            for sec, from_name, from_code in rows]


def create_section(*, code, from_station_id, to_station_id, distance_km, capacity, tracks, direction, headway_minutes=5):
    if not code.strip() or from_station_id == to_station_id or min(distance_km, capacity, tracks, headway_minutes) <= 0:
        raise OperationError("Section needs a unique code, two different stations, and positive distance/capacity/tracks/headway.")
    if direction not in {"bidirectional", "both", "two-way", "forward", "reverse"}:
        raise OperationError("Section direction must be bidirectional, forward, or reverse.")
    with SessionLocal.begin() as session:
        item = RailwaySection(code=code.strip().upper(), from_station_id=from_station_id,
            to_station_id=to_station_id, distance_km=distance_km, capacity=capacity,
            tracks=tracks, direction=direction, headway_minutes=headway_minutes)
        session.add(item)
        try:
            session.flush()
        except IntegrityError as exc:
            raise OperationError("Section code is already used or the station selection is invalid.") from exc
        return item.id


def list_platforms():
    with SessionLocal() as session:
        rows = session.execute(select(Platform, Station.name, Station.code)
            .join(Station, Platform.station_id == Station.id).order_by(Station.name, Platform.number)).all()
        return [{"id": p.id, "station_id": p.station_id, "station": name, "station_code": code,
            "number": p.number, "status": p.status} for p, name, code in rows]


def create_platform(station_id, number):
    if number < 1:
        raise OperationError("Platform number must be positive.")
    with SessionLocal.begin() as session:
        if session.get(Station, station_id) is None:
            raise OperationError("Station not found.")
        session.add(Platform(station_id=station_id, number=number))
        try:
            session.flush()
        except IntegrityError as exc:
            raise OperationError("That platform number already exists at this station.") from exc


def update_section(section_id, *, capacity=None, tracks=None, headway_minutes=None, is_available=None):
    with SessionLocal.begin() as session:
        section = session.get(RailwaySection, section_id)
        if section is None:
            raise OperationError("Section not found.")
        if capacity is not None:
            if capacity < 1:
                raise OperationError("Section capacity must be at least one.")
            section.capacity = capacity
        if tracks is not None:
            if tracks < 1:
                raise OperationError("Track count must be at least one.")
            section.tracks = tracks
        if headway_minutes is not None:
            if headway_minutes < 1:
                raise OperationError("Section headway must be at least one minute.")
            section.headway_minutes = headway_minutes
        if is_available is not None:
            section.is_available = is_available


def list_schedules():
    with SessionLocal() as session:
        rows = session.execute(select(Schedule, Train.number, Train.name, Station.name, Platform.number)
            .join(Train, Schedule.train_id == Train.id).join(Station, Schedule.station_id == Station.id)
            .outerjoin(Platform, Schedule.platform_id == Platform.id)
            .order_by(Schedule.scheduled_arrival)).all()
        return [{"id": s.id, "train_id": s.train_id, "train": number, "train_name": name,
            "station_id": s.station_id, "station": station, "platform_id": s.platform_id, "platform": platform_number,
            "arrival": s.scheduled_arrival, "departure": s.scheduled_departure,
            "dwell_minutes": s.dwell_minutes} for s, number, name, station, platform_number in rows]


def update_schedule(schedule_id, *, arrival=None, departure=None, platform_id=None,
                    change_platform=False, delay_minutes=None):
    with SessionLocal.begin() as session:
        schedule = session.get(Schedule, schedule_id)
        if schedule is None:
            raise OperationError("Schedule not found.")
        new_arrival = arrival if arrival is not None else schedule.scheduled_arrival
        new_departure = departure if departure is not None else schedule.scheduled_departure
        if new_arrival and new_departure and new_departure <= new_arrival:
            raise OperationError("Departure must be after arrival.")
        if change_platform:
            platform = session.get(Platform, platform_id) if platform_id else None
            if platform is None or platform.station_id != schedule.station_id:
                raise OperationError("Choose a platform at the schedule's station.")
            overlaps = session.scalars(select(Schedule).where(Schedule.platform_id == platform_id,
                Schedule.id != schedule.id, Schedule.scheduled_arrival < new_departure,
                Schedule.scheduled_departure > new_arrival)).all()
            if overlaps:
                raise OperationError("That platform has an overlapping booking. Choose a different platform or time.")
            schedule.platform_id = platform_id
        schedule.scheduled_arrival = new_arrival
        schedule.scheduled_departure = new_departure
        if delay_minutes is not None:
            train = session.get(Train, schedule.train_id)
            train.delay_minutes = max(0, int(delay_minutes))
            if train.delay_minutes and train.status not in {"completed", "cancelled"}:
                train.status = "delayed"
        return schedule.id


def assign_platform(schedule_id, platform_id):
    return update_schedule(schedule_id, platform_id=platform_id, change_platform=True)


def update_platform_status(platform_id, status):
    if status not in {"available", "maintenance", "closed"}:
        raise OperationError("Platform status must be available, maintenance, or closed.")
    with SessionLocal.begin() as session:
        platform = session.get(Platform, platform_id)
        if platform is None:
            raise OperationError("Platform not found.")
        platform.status = status


def create_section_reservation(*, train_id, section_id, entry_time, exit_time, direction, track_number=1):
    if exit_time <= entry_time:
        raise OperationError("Section exit time must be after entry time.")
    with SessionLocal.begin() as session:
        train, section = session.get(Train, train_id), session.get(RailwaySection, section_id)
        if not train or not section:
            raise OperationError("Select an existing train and section.")
        if not section.is_available:
            raise OperationError("This section is marked unavailable. The request was not recorded.")
        if direction not in {"forward", "reverse"}:
            raise OperationError("Reservation direction must be forward or reverse.")
        section_direction = (section.direction or "bidirectional").lower()
        if section_direction in {"forward", "reverse"} and direction != section_direction:
            raise OperationError(f"This section only permits {section_direction} reservations.")
        if track_number < 1 or track_number > section.tracks:
            raise OperationError(f"Track number must be between 1 and {section.tracks} for this section.")
        row = SectionReservation(train_id=train_id, section_id=section_id,
            track_number=track_number, entry_time=entry_time, exit_time=exit_time,
            direction=direction, status="planned")
        session.add(row)
        session.flush()
        return row.id


def record_section_entry(reservation_id):
    """Record a simulated entry event after capacity check; never controls signalling."""
    with SessionLocal.begin() as session:
        row = session.get(SectionReservation, reservation_id)
        if not row or row.status != "planned":
            raise OperationError("Only a planned section reservation can be marked entered.")
        section = session.get(RailwaySection, row.section_id)
        if not section.is_available:
            raise OperationError("This section is marked unavailable. Entry was not recorded.")
        # The UI stores naive local datetimes, so compare in the same clock convention.
        now = datetime.now()
        current = session.scalars(select(SectionReservation).where(
            SectionReservation.section_id == row.section_id,
            SectionReservation.status == "in_section",
            SectionReservation.entry_time <= now,
            SectionReservation.exit_time > now)).all()
        if any(active.track_number == row.track_number for active in current):
            raise OperationError(f"Track {row.track_number} is already occupied. Entry was not recorded.")
        if len(current) >= section.capacity:
            raise OperationError("The declared section capacity is already occupied. Entry was not recorded.")
        planned_duration = row.exit_time - row.entry_time
        row.entry_time = now
        row.exit_time = now + planned_duration
        row.status = "in_section"
        train = session.get(Train, row.train_id)
        train.status = "running"
        a = session.get(Station, section.from_station_id)
        b = session.get(Station, section.to_station_id)
        session.add(TrainPosition(train_id=train.id, section_id=section.id,
            latitude=(a.latitude+b.latitude)/2, longitude=(a.longitude+b.longitude)/2,
            speed_kmph=train.speed_kmph))


def record_section_exit(reservation_id):
    with SessionLocal.begin() as session:
        row = session.get(SectionReservation, reservation_id)
        if not row or row.status != "in_section":
            raise OperationError("Only an in-section simulated reservation can be marked exited.")
        row.status = "completed"
        row.exit_time = datetime.now()
        train = session.get(Train, row.train_id)
        section = session.get(RailwaySection, row.section_id)
        endpoint_id = section.to_station_id if row.direction == "forward" else section.from_station_id
        endpoint = session.get(Station, endpoint_id)
        session.add(TrainPosition(train_id=train.id, section_id=section.id,
            latitude=endpoint.latitude, longitude=endpoint.longitude, speed_kmph=0))


def list_section_reservations():
    with SessionLocal() as session:
        rows = session.execute(select(SectionReservation, Train.number, RailwaySection.code)
            .join(Train, SectionReservation.train_id == Train.id)
            .join(RailwaySection, SectionReservation.section_id == RailwaySection.id)
            .order_by(SectionReservation.entry_time)).all()
        return [{"id": r.id, "train_id": r.train_id, "train": number, "section_id": r.section_id,
            "section": code, "entry": r.entry_time, "exit": r.exit_time,
            "track_number": r.track_number, "direction": r.direction, "status": r.status} for r, number, code in rows]


def list_train_positions():
    with SessionLocal() as session:
        rows = session.execute(select(TrainPosition, Train.number, RailwaySection.code)
            .join(Train, TrainPosition.train_id == Train.id)
            .outerjoin(RailwaySection, TrainPosition.section_id == RailwaySection.id)
            .order_by(TrainPosition.recorded_at.desc())).all()
        latest = {}
        for position, number, section_code in rows:
            latest.setdefault(number, {"train":number,"section":section_code,"latitude":position.latitude,
                "longitude":position.longitude,"speed_kmph":position.speed_kmph,
                "recorded_at":position.recorded_at,"simulated":True})
        return list(latest.values())


def update_weather(station_id, *, condition, visibility_km, rainfall_mm, buffer_minutes):
    if visibility_km < 0 or rainfall_mm < 0 or buffer_minutes < 0:
        raise OperationError("Weather values and buffer must be non-negative.")
    with SessionLocal.begin() as session:
        if session.get(Station, station_id) is None:
            raise OperationError("Station not found.")
        record = WeatherRecord(station_id=station_id, condition=condition,
            visibility_km=visibility_km, rainfall_mm=rainfall_mm,
            impact_buffer_minutes=buffer_minutes)
        session.add(record)
        return record.id


def record_operator_decision(*, recommendation_type, recommendation, decision, notes=""):
    if decision not in {"accepted", "rejected", "override"}:
        raise OperationError("Decision must be accepted, rejected, or override.")
    with SessionLocal.begin() as session:
        row = OperatorDecision(recommendation_type=recommendation_type,
            recommendation=recommendation, decision=decision, notes=notes.strip())
        session.add(row)
        session.flush()
        return row.id


def decisions_history(limit=100):
    from database.models import OperatorDecision
    with SessionLocal() as session:
        rows = session.scalars(select(OperatorDecision).order_by(OperatorDecision.created_at.desc()).limit(limit)).all()
        return [{"id": r.id, "type": r.recommendation_type, "decision": r.decision,
                 "notes": r.notes, "recommendation": r.recommendation, "at": r.created_at} for r in rows]


def change_schedule_dwell(schedule_id, dwell_minutes):
    if dwell_minutes < 0:
        raise OperationError("Dwell time cannot be negative.")
    with SessionLocal.begin() as session:
        row = session.get(Schedule, schedule_id)
        if row is None:
            raise OperationError("Schedule not found.")
        row.dwell_minutes = dwell_minutes
        if row.scheduled_arrival:
            row.scheduled_departure = row.scheduled_arrival + timedelta(minutes=dwell_minutes)
        return row.id
