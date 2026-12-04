"""Create a deterministic, explicitly simulated starter network and traffic plan."""
from datetime import datetime, timedelta

from sqlalchemy import select

from database.db import SessionLocal
from database.dataset_models import DatasetImportState
from database.models import Platform, RailwaySection, Schedule, SectionReservation, Station, Train, TrainPosition, WeatherRecord

BASE_TIME = datetime(2026, 12, 3, 8, 0)
STATIONS = [
    ("BCT", "Mumbai Central", 18.9690, 72.8205), ("BSR", "Vasai Road", 19.3910, 72.8397),
    ("VAPI", "Vapi", 20.3710, 72.9040), ("ST", "Surat", 21.1702, 72.8311),
    ("BRC", "Vadodara Junction", 22.3072, 73.1812), ("ANND", "Anand Junction", 22.5645, 72.9289),
    ("ADI", "Ahmedabad Junction", 23.0225, 72.5714), ("MHD", "Mehsana Junction", 23.5880, 72.3693),
    ("PNU", "Palanpur Junction", 24.1720, 72.4380), ("ABR", "Abu Road", 24.4800, 72.7810),
]
EDGES = [(0,1,54),(1,2,105),(2,3,68),(3,4,129),(4,5,43),(5,6,68),(6,7,75),(7,8,100),(8,9,88),
         (0,3,227),(1,4,183),(2,5,211),(3,6,226),(4,6,109),(6,8,175),(5,7,125)]
CATEGORIES = ["Superfast", "Express", "Passenger", "Freight"]


def seed_database():
    with SessionLocal() as session:
        # An imported bundle is authoritative, including tables it intentionally left empty.
        if session.scalar(select(DatasetImportState.id).limit(1)) is not None:
            return
        if session.scalar(select(Station.id).limit(1)) is not None:
            _seed_section_reservations(session)
            _seed_train_positions(session)
            return
        stations = [Station(code=code, name=name, latitude=lat, longitude=lon) for code, name, lat, lon in STATIONS]
        session.add_all(stations)
        session.flush()
        for i, station in enumerate(stations):
            for platform_no in range(1, 4 if i in (0, 3, 4, 6) else 3):
                session.add(Platform(station_id=station.id, number=platform_no))
        for n, (a, b, distance) in enumerate(EDGES, start=1):
            session.add(RailwaySection(code=f"SEC-{n:02d}", from_station_id=stations[a].id,
                to_station_id=stations[b].id, distance_km=distance, capacity=1 if n % 4 else 2,
                tracks=1 if n % 4 else 2, direction="both" if n % 4 else "bidirectional"))
        session.flush()
        for i in range(25):
            source_idx = i % 8
            destination_idx = source_idx + 2 if source_idx < 8 else 9
            category = CATEGORIES[i % len(CATEGORIES)]
            delay = [0, 0, 4, 12, 25][i % 5]
            train = Train(number=f"{12900+i}", name=f"Simulated {category} {i+1:02d}", category=category,
                source_station_id=stations[source_idx].id, destination_station_id=stations[destination_idx].id,
                status="delayed" if delay >= 10 else ("running" if i % 3 == 0 else "scheduled"),
                priority=1 if category == "Superfast" else (2 if category == "Express" else (3 if category == "Passenger" else 4)),
                speed_kmph=72 + (i * 7 % 55) if i % 3 == 0 else 0, delay_minutes=delay, simulated=True)
            session.add(train)
            session.flush()
            station = stations[1] if i < 2 else stations[(source_idx + 1) % len(stations)]
            arrival = BASE_TIME + timedelta(minutes=(i // 2) * 8 + (0 if i < 2 else i % 4))
            # First two trains intentionally overlap at the same simulated platform for conflict demos.
            platform_no = 1 if i < 2 else (i % len(station.platforms)) + 1
            platform = next((p for p in station.platforms if p.number == platform_no), station.platforms[0])
            session.add(Schedule(train_id=train.id, station_id=station.id, platform_id=platform.id,
                scheduled_arrival=arrival, scheduled_departure=arrival + timedelta(minutes=6 + i % 8),
                dwell_minutes=6 + i % 8))
        for station_idx, (condition, visibility, rain, buffer) in enumerate([
            ("clear", 10, 0, 0), ("fog", 1.2, 0, 8), ("rain", 4, 7, 5), ("clear", 10, 0, 0),
            ("storm", 2, 18, 15), ("cloudy", 8, 0, 0), ("fog", 1.8, 0, 6), ("clear", 10, 0, 0),
            ("rain", 3, 5, 5), ("clear", 10, 0, 0)]):
            session.add(WeatherRecord(station_id=stations[station_idx].id, condition=condition,
                visibility_km=visibility, rainfall_mm=rain, impact_buffer_minutes=buffer))
        session.commit()
        _seed_section_reservations(session)
        _seed_train_positions(session)


def _seed_section_reservations(session):
    if session.scalar(select(SectionReservation.id).limit(1)) is not None:
        return
    sections = session.scalars(select(RailwaySection).order_by(RailwaySection.id)).all()
    trains = session.scalars(select(Train).order_by(Train.number)).all()
    if not sections or not trains:
        return
    for index, train in enumerate(trains):
        section = sections[0] if index < 2 else sections[(index - 2) % len(sections)]
        enter = BASE_TIME + timedelta(minutes=(0 if index < 2 else (index - 2) * 3))
        # Deliberately overlap the first two entries on a single-capacity sample section.
        leave = enter + timedelta(minutes=22 if index == 0 else 18)
        session.add(SectionReservation(train_id=train.id, section_id=section.id,
            track_number=1,
            entry_time=enter, exit_time=leave, direction="forward" if index % 2 == 0 else "reverse"))
    session.commit()


def _seed_train_positions(session):
    if session.scalar(select(TrainPosition.id).limit(1)) is not None:
        return
    running = session.scalars(select(Train).where(Train.status == "running")).all()
    reservations = {r.train_id:r for r in session.scalars(select(SectionReservation)).all()}
    sections = {s.id:s for s in session.scalars(select(RailwaySection)).all()}
    stations = {s.id:s for s in session.scalars(select(Station)).all()}
    for train in running:
        reservation = reservations.get(train.id)
        section = sections.get(reservation.section_id) if reservation else None
        if section:
            a,b=stations[section.from_station_id],stations[section.to_station_id]
            session.add(TrainPosition(train_id=train.id, section_id=section.id,
                latitude=(a.latitude+b.latitude)/2, longitude=(a.longitude+b.longitude)/2,
                speed_kmph=train.speed_kmph))
    session.commit()


if __name__ == "__main__":
    seed_database()
    print("Seeded simulated railway network (10 stations, 16 sections, 25 trains).")
