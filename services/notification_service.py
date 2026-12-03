"""Persist and resolve deduplicated operational alerts."""
from sqlalchemy import select

from database.db import SessionLocal
from database.models import Notification, RailwaySection, WeatherRecord


def notify_once(*, dedupe_key, severity, category, message, details=None):
    with SessionLocal.begin() as session:
        existing = session.scalar(select(Notification).where(
            Notification.dedupe_key == dedupe_key, Notification.resolved.is_(False)))
        if existing:
            existing.severity = severity
            existing.message = message
            existing.details = details or {}
            return existing.id
        item = Notification(dedupe_key=dedupe_key, severity=severity, category=category,
            message=message, details=details or {}, resolved=False)
        session.add(item)
        session.flush()
        return item.id


def list_notifications(include_resolved=False):
    with SessionLocal() as session:
        query = select(Notification).order_by(Notification.created_at.desc())
        if not include_resolved:
            query = query.where(Notification.resolved.is_(False))
        return [{"id": n.id, "severity": n.severity, "category": n.category,
            "message": n.message, "details": n.details, "resolved": n.resolved,
            "created_at": n.created_at} for n in session.scalars(query).all()]


def resolve_notification(notification_id):
    with SessionLocal.begin() as session:
        item = session.get(Notification, notification_id)
        if item is None:
            return False
        item.resolved = True
        return True


def refresh_environment_alerts():
    """Create current delay/weather/closure alerts without duplicating open alerts."""
    from services.analytics_service import weather_records
    from services.railway_service import list_sections, list_trains
    current_keys = set()
    for train in list_trains():
        if train["delay_minutes"] >= 5 and train["status"] not in {"completed", "cancelled"}:
            key = f"delay:train:{train['id']}"
            current_keys.add(key)
            notify_once(dedupe_key=key, severity="high" if train["delay_minutes"] >= 15 else "medium",
                category="train_delay", message=f"Train {train['number']} has a simulated {train['delay_minutes']} minute delay.",
                details={"train": train["number"], "suggested_action": "Review downstream bookings and the controller-approved recovery plan."})
    latest_weather = {}
    for weather in weather_records():  # newest records are returned first
        latest_weather.setdefault(weather["station_id"], weather)
    for weather in latest_weather.values():
        if weather["impact_buffer_minutes"] >= 5:
            key = f"weather:station:{weather['station_id']}:{weather['id']}"
            current_keys.add(key)
            notify_once(dedupe_key=key, severity="high" if weather["impact_buffer_minutes"] >= 15 else "medium",
                category="weather_risk", message=f"{weather['station']}: {weather['condition']} conditions indicate an advisory buffer.",
                details={"station": weather["station"], "buffer_minutes": weather["impact_buffer_minutes"],
                    "suggested_action": "Review local weather and railway rules; this is not a speed instruction."})
    for section in list_sections():
        if not section["is_available"]:
            key = f"route:section:{section['id']}:unavailable"
            current_keys.add(key)
            notify_once(dedupe_key=key, severity="high", category="route_unavailable",
                message=f"Section {section['code']} is marked unavailable.",
                details={"suggested_action": "Confirm availability with an authorized controller before routing."})
    with SessionLocal.begin() as session:
        rows = session.scalars(select(Notification).where(Notification.resolved.is_(False))).all()
        for row in rows:
            if row.category in {"train_delay", "weather_risk", "route_unavailable"} and row.dedupe_key not in current_keys:
                row.resolved = True
