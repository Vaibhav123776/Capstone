"""Data access and derived measures for the control-room UI."""
from datetime import datetime, timedelta

from sqlalchemy import func, select

from database.db import SessionLocal
from database.models import Conflict, Notification, Platform, RailwaySection, Schedule, SectionReservation, Station, Train, WeatherRecord
from optimization.platform_optimizer import optimize_platform_assignments
from optimization.route_finder import ant_colony_route, dijkstra_route
from services.railway_service import list_platforms, list_schedules, list_sections, list_stations, list_trains


def dashboard_metrics():
    trains = list_trains()
    sections = list_sections()
    platforms = list_platforms()
    with SessionLocal() as session:
        active_conflicts = session.scalar(select(func.count()).select_from(Conflict)
            .where(Conflict.resolved.is_(False))) or 0
        unresolved_notifications = session.scalar(select(func.count()).select_from(Notification)
            .where(Notification.resolved.is_(False))) or 0
        reservations = session.scalars(select(SectionReservation)).all()
        weather_count = session.scalar(select(func.count()).select_from(WeatherRecord)) or 0
        now = datetime.now()
        section_exits_last_hour = session.scalar(select(func.count()).select_from(SectionReservation)
            .where(SectionReservation.status == "completed",
                   SectionReservation.exit_time >= now - timedelta(hours=1),
                   SectionReservation.exit_time <= now)) or 0
        occupied_sections = session.scalar(select(func.count(func.distinct(SectionReservation.section_id)))
            .where(SectionReservation.status == "in_section",
                   SectionReservation.entry_time <= now, SectionReservation.exit_time > now)) or 0
    delays = [t["delay_minutes"] for t in trains]
    return {"total_trains": len(trains), "active_trains": sum(t["status"] in {"running", "delayed"} for t in trains),
        "sections": len(sections), "stations": len(list_stations()), "platforms": len(platforms),
        "available_platforms": sum(p["status"] == "available" for p in platforms),
        "delayed_trains": sum(d > 0 for d in delays), "average_delay": round(sum(delays)/max(1,len(delays)), 1),
        "active_conflicts": active_conflicts, "unresolved_notifications": unresolved_notifications,
        "weather_records": weather_count, "section_reservations": len(reservations),
        "occupied_sections": occupied_sections, "section_exits_last_hour": section_exits_last_hour}


def section_loads():
    sections = list_sections()
    with SessionLocal() as session:
        reservations = session.scalars(select(SectionReservation).where(SectionReservation.status.not_in(["cancelled", "completed"]))).all()
        trains = {t.id: t.number for t in session.scalars(select(Train)).all()}
    by_section = {}
    for row in reservations:
        by_section.setdefault(row.section_id, []).append(row)
    result = []
    for section in sections:
        rows = by_section.get(section["id"], [])
        load = len(rows)
        events = [(row.entry_time, 1) for row in rows] + [(row.exit_time, 0) for row in rows]
        active = peak = 0
        for _, entering in sorted(events, key=lambda event:(event[0],event[1])):
            active += 1 if entering else -1
            peak = max(peak, active)
        result.append({**section, "reserved_trains": peak, "reservation_count": load,
            "peak_concurrent": peak,
            "load_ratio": round(peak/max(1,section["capacity"]),2),
            "train_numbers": ", ".join(trains[r.train_id] for r in rows),
            "bottleneck": peak >= section["capacity"] and peak > 0})
    return result


def route_recommendation(source_station_id, destination_station_id, *, train_priority=3, algorithm="Dijkstra"):
    from datetime import datetime
    sections = list_sections()
    current_time = datetime.now()
    with SessionLocal() as session:
        reservations = session.execute(select(SectionReservation.section_id, Train.delay_minutes)
            .join(Train, SectionReservation.train_id == Train.id)
            .where(SectionReservation.status.not_in(["cancelled", "completed"]),
                (SectionReservation.status == "in_section") |
                ((SectionReservation.entry_time <= current_time) & (SectionReservation.exit_time > current_time)))).all()
        congestion, delays = {}, {}
        for section_id, train_delay in reservations:
            congestion[section_id] = congestion.get(section_id,0)+1
            delays[section_id] = max(delays.get(section_id,0), max(0,train_delay))
    common = dict(train_priority=train_priority, congestion_counts=congestion, delay_by_section=delays)
    if algorithm == "Ant Colony Optimization":
        result = ant_colony_route(sections, source_station_id, destination_station_id, **common)
    else:
        result = dijkstra_route(sections, source_station_id, destination_station_id, **common)
    names = {s["id"]: s["name"] for s in list_stations()}
    if result.get("feasible"):
        for edge in result["sections"]:
            edge["from_station"] = names.get(edge["from_station_id"], str(edge["from_station_id"]))
            edge["to_station"] = names.get(edge["to_station_id"], str(edge["to_station_id"]))
    result["reason"] = result.get("reason", "Feasible by declared section availability, direction, capacity, and demonstration weights.")
    result["human_review"] = "Route recommendation only; confirm current operating rules and authorize changes manually."
    return result


def optimize_platform_schedule(*, headway_minutes=5):
    with SessionLocal() as session:
        rows = session.execute(select(Schedule, Train.number)
            .join(Train, Schedule.train_id == Train.id)).all()
        platforms = session.scalars(select(Platform)).all()
    now = min((schedule.scheduled_arrival for schedule, _ in rows if schedule.scheduled_arrival), default=None)
    def minutes(timestamp):
        return int((timestamp-now).total_seconds()/60) if timestamp and now else 0
    inputs = [{"id": s.id, "train": train_number, "station_id": s.station_id,
        "start_min": minutes(s.scheduled_arrival), "end_min": minutes(s.scheduled_departure),
        "current_platform_id": s.platform_id} for s, train_number in rows if s.scheduled_arrival and s.scheduled_departure]
    platform_inputs = [{"id": p.id, "station_id": p.station_id, "status": p.status} for p in platforms]
    return optimize_platform_assignments(inputs, platform_inputs, headway_minutes=headway_minutes)


def what_if_data():
    with SessionLocal() as session:
        rows = session.execute(select(Schedule, Train.number, Train.delay_minutes, Station.name,
            Train.category, Train.priority, Train.is_emergency)
            .join(Train, Schedule.train_id == Train.id).join(Station, Schedule.station_id == Station.id)).all()
    return [{"id": s.id, "train_id": s.train_id, "train": number, "category": category,
        "priority": priority, "is_emergency": is_emergency, "station_id": s.station_id,
        "station": station, "platform_id": s.platform_id, "arrival": s.scheduled_arrival,
        "departure": s.scheduled_departure, "dwell_minutes": s.dwell_minutes,
        "train_delay": delay} for s, number, delay, station, category, priority, is_emergency in rows]


def what_if_section_reservations():
    with SessionLocal() as session:
        rows = session.execute(select(SectionReservation, RailwaySection.code, RailwaySection.capacity)
            .join(RailwaySection, SectionReservation.section_id == RailwaySection.id)).all()
        return [{"section_id":r.section_id,"code":code,"capacity":capacity,"track_number":r.track_number,"train_id":r.train_id,
            "entry":r.entry_time,"exit":r.exit_time,"status":r.status}
            for r,code,capacity in rows]


def weather_records():
    with SessionLocal() as session:
        rows = session.execute(select(WeatherRecord, Station.name, Station.code)
            .join(Station, WeatherRecord.station_id == Station.id)
            .order_by(WeatherRecord.recorded_at.desc())).all()
        return [{"id": w.id, "station_id": w.station_id, "station": name, "code": code,
            "condition": w.condition, "visibility_km": w.visibility_km, "rainfall_mm": w.rainfall_mm,
            "impact_buffer_minutes": w.impact_buffer_minutes, "recorded_at": w.recorded_at}
            for w, name, code in rows]


def dwell_metrics():
    from modules.dwell_time_optimization.analytics import summarize_dwell
    return summarize_dwell(list_schedules())
