"""Conflict, section-capacity and headway checks with persistent alerts."""
from collections import defaultdict

from sqlalchemy import select

from database.db import SessionLocal
from database.models import (Conflict, Notification, Platform, RailwaySection, Schedule,
                             SectionReservation, Train)
def _platform_conflicts(schedules, headway_minutes):
    groups = defaultdict(list)
    for schedule in schedules:
        if schedule.platform_id and schedule.scheduled_arrival and schedule.scheduled_departure:
            groups[schedule.platform_id].append(schedule)
    conflicts = []
    from datetime import timedelta
    headway = timedelta(minutes=headway_minutes)
    for platform_id, rows in groups.items():
        rows.sort(key=lambda row: row.scheduled_arrival)
        for i, first in enumerate(rows):
            for second in rows[i + 1:]:
                if second.scheduled_arrival >= first.scheduled_departure + headway:
                    break
                if second.scheduled_arrival < first.scheduled_departure:
                    conflicts.append({"conflict_type": "platform_overlap", "severity": "high",
                        "resource_type": "platform", "resource_id": platform_id,
                        "train_ids": sorted([first.train_id, second.train_id]),
                        "reason": "Train platform windows overlap.",
                        "recommendation": "Review another platform at the same station or resequence one booking."})
                elif second.scheduled_arrival < first.scheduled_departure + headway:
                    conflicts.append({"conflict_type": "platform_headway", "severity": "medium",
                        "resource_type": "platform", "resource_id": platform_id,
                        "train_ids": sorted([first.train_id, second.train_id]),
                        "reason": f"Only {int((second.scheduled_arrival-first.scheduled_departure).total_seconds()/60)} minutes separate the platform bookings; configured headway is {headway_minutes} minutes.",
                        "recommendation": "Increase the gap or use another available platform."})
    return conflicts


def _unavailable_platform_conflicts(schedules, platforms):
    conflicts = []
    for schedule in schedules:
        platform = platforms.get(schedule.platform_id)
        if platform and platform.status != "available":
            conflicts.append({"conflict_type":"platform_unavailable","severity":"high",
                "resource_type":"platform","resource_id":platform.id,
                "train_ids":[schedule.train_id],
                "reason":f"A schedule is assigned to a platform marked {platform.status}.",
                "recommendation":"Review an available platform at this station or resequence the stop."})
    return conflicts


def _section_conflicts(reservations, sections):
    groups = defaultdict(list)
    for reservation in reservations:
        if reservation.status not in {"cancelled", "completed"}:
            groups[reservation.section_id].append(reservation)
    conflicts = []
    for section_id, rows in groups.items():
        capacity = sections[section_id].capacity
        if capacity > 1:
            for index, first in enumerate(rows):
                for second in rows[index+1:]:
                    if first.track_number == second.track_number and first.entry_time < second.exit_time and second.entry_time < first.exit_time:
                        conflicts.append({"conflict_type":"section_track_overlap","severity":"high",
                            "resource_type":"section","resource_id":section_id,
                            "train_ids":sorted([first.train_id,second.train_id]),
                            "reason":f"Two trains overlap on explicitly assigned physical track {first.track_number}; direction does not make the track interchangeable.",
                            "recommendation":"Assign a separately verified free track or resequence the requests."})
        events = []
        for row in rows:
            events.append((row.entry_time, 1, row))
            events.append((row.exit_time, 0, row))  # exits sort before entries: windows are half-open
        events.sort(key=lambda e: (e[0], e[1]))
        active = {}
        emitted = set()
        for _, entering, row in events:
            if not entering:
                active.pop(row.id, None)
                continue
            if len(active) >= capacity:
                for other in active.values():
                    key = tuple(sorted((row.train_id, other.train_id)))
                    if key in emitted:
                        continue
                    emitted.add(key)
                    conflicts.append({"conflict_type": "section_capacity", "severity": "critical" if capacity == 1 else "high",
                        "resource_type": "section", "resource_id": section_id,
                        "train_ids": list(key),
                        "reason": f"Concurrent section reservations exceed declared capacity {capacity}; directions are preserved as recorded and are not assumed interchangeable.",
                        "recommendation": "Hold for authorized controller review; resequence or select a separately verified feasible route."})
            active[row.id] = row
        # Direction-specific headway is checked independently and does not treat opposite directions as equivalent.
        by_direction = defaultdict(list)
        for row in rows:
            by_direction[row.direction].append(row)
        for direction, directional_rows in by_direction.items():
            directional_rows.sort(key=lambda r: r.entry_time)
            for first, second in zip(directional_rows, directional_rows[1:]):
                separation = (second.entry_time - first.entry_time).total_seconds() / 60
                min_headway = sections[section_id].headway_minutes
                if separation < min_headway and second.entry_time >= first.exit_time:
                    conflicts.append({"conflict_type": "section_headway", "severity": "medium",
                        "resource_type": "section", "resource_id": section_id,
                        "train_ids": sorted([first.train_id, second.train_id]),
                        "reason": f"Same-direction headway is {separation:.0f} minutes; configured minimum is {min_headway} minutes.",
                        "recommendation": "Resequence the reservation to restore the configured headway."})
    return conflicts


def detect_conflicts(*, headway_minutes=5, persist=True):
    from datetime import timedelta
    with SessionLocal() as session:
        schedules = session.scalars(select(Schedule).order_by(Schedule.scheduled_arrival)).all()
        platforms = {p.id: p for p in session.scalars(select(Platform)).all()}
        platform_labels = {p.id: f"{p.station.code} platform {p.number}" for p in platforms.values()}
        reservations = session.scalars(select(SectionReservation).order_by(SectionReservation.entry_time)).all()
        sections = {s.id: s for s in session.scalars(select(RailwaySection)).all()}
        trains = {t.id: t for t in session.scalars(select(Train)).all()}
        conflicts = _platform_conflicts(schedules, headway_minutes)
        conflicts += _unavailable_platform_conflicts(schedules, platforms)
        conflicts += _section_conflicts(reservations, sections)
        # A delayed arrival can make a previously non-overlapping platform plan unsafe.
        for schedule in schedules:
            train = trains.get(schedule.train_id)
            if train and train.delay_minutes > 0 and schedule.scheduled_arrival and schedule.platform_id:
                actual_start = schedule.scheduled_arrival + timedelta(minutes=train.delay_minutes)
                for other in schedules:
                    if other.id == schedule.id or other.platform_id != schedule.platform_id or not other.scheduled_arrival or not other.scheduled_departure:
                        continue
                    if other.scheduled_arrival < actual_start + timedelta(minutes=schedule.dwell_minutes) and other.scheduled_departure > actual_start:
                        key = sorted([schedule.train_id, other.train_id])
                        if not any(c["conflict_type"] == "delay_overlap" and c["resource_id"] == schedule.platform_id and c["train_ids"] == key for c in conflicts):
                            conflicts.append({"conflict_type": "delay_overlap", "severity": "high", "resource_type": "platform",
                                "resource_id": schedule.platform_id, "train_ids": key,
                                "reason": f"Train {train.number} delay may extend its arrival into another booking.",
                                "recommendation": "Recheck platform and departure sequence using the updated delay."})
    if persist:
        _persist_conflicts(conflicts, platform_labels, sections, trains)
    return conflicts


def _persist_conflicts(conflicts, platform_labels, sections, trains):
    with SessionLocal.begin() as session:
        existing = session.scalars(select(Conflict).where(Conflict.resolved.is_(False))).all()
        existing_by_key = {(row.conflict_type, row.resource_type, row.resource_id, tuple(sorted(row.train_ids or []))): row for row in existing}
        for item in conflicts:
            key = (item["conflict_type"], item["resource_type"], item["resource_id"], tuple(sorted(item["train_ids"])))
            row = existing_by_key.pop(key, None)
            if row is None:
                row = Conflict(**item, resolved=False)
                session.add(row)
            else:
                row.reason = item["reason"]
                row.recommendation = item["recommendation"]
                row.severity = item["severity"]
            if item["resource_type"] == "platform":
                label = platform_labels.get(item["resource_id"], f"platform {item['resource_id']}")
            else:
                resource = sections.get(item["resource_id"])
                label = resource.code if resource else f"section {item['resource_id']}"
            names = [trains[train_id].number for train_id in item["train_ids"] if train_id in trains]
            dedupe_key = f"{item['conflict_type']}:{item['resource_type']}:{item['resource_id']}:{','.join(map(str,item['train_ids']))}"
            notification = session.scalar(select(Notification).where(
                Notification.dedupe_key == dedupe_key, Notification.resolved.is_(False)))
            if notification is None:
                notification = Notification(dedupe_key=dedupe_key, severity=item["severity"],
                    category=item["conflict_type"], message=f"{label}: {item['reason']}",
                    details={"train_numbers": names, "suggested_action": item["recommendation"]})
                session.add(notification)
            else:
                notification.severity = item["severity"]
                notification.message = f"{label}: {item['reason']}"
                notification.details = {"train_numbers": names, "suggested_action": item["recommendation"]}
        for stale in existing_by_key.values():
            stale.resolved = True
            dedupe_key = f"{stale.conflict_type}:{stale.resource_type}:{stale.resource_id}:{','.join(map(str,sorted(stale.train_ids or [])))}"
            old_alert = session.scalar(select(Notification).where(Notification.dedupe_key == dedupe_key,
                Notification.resolved.is_(False)))
            if old_alert:
                old_alert.resolved = True


def list_conflicts(unresolved_only=True):
    with SessionLocal() as session:
        query = select(Conflict).order_by(Conflict.created_at.desc())
        if unresolved_only:
            query = query.where(Conflict.resolved.is_(False))
        trains = {t.id: t.number for t in session.scalars(select(Train)).all()}
        platforms = {p.id: f"{p.station.code} · Platform {p.number}" for p in session.scalars(select(Platform)).all()}
        sections = {s.id: s.code for s in session.scalars(select(RailwaySection)).all()}
        return [{"id": c.id, "type": c.conflict_type, "severity": c.severity,
            "resource": platforms.get(c.resource_id, sections.get(c.resource_id, str(c.resource_id))) if c.resource_type == "platform" else sections.get(c.resource_id, str(c.resource_id)),
            "trains": ", ".join(trains.get(i, str(i)) for i in c.train_ids or []),
            "reason": c.reason, "recommendation": c.recommendation,
            "resolved": c.resolved, "created_at": c.created_at} for c in session.scalars(query).all()]


def resolve_conflict(conflict_id):
    with SessionLocal.begin() as session:
        row = session.get(Conflict, conflict_id)
        if row is None:
            return False
        row.resolved = True
        dedupe_key = f"{row.conflict_type}:{row.resource_type}:{row.resource_id}:{','.join(map(str,sorted(row.train_ids or [])))}"
        alert = session.scalar(select(Notification).where(Notification.dedupe_key == dedupe_key,
            Notification.resolved.is_(False)))
        if alert:
            alert.resolved = True
        return True
