"""Read-only what-if simulation over a copy of the current sample timetable."""
from collections import Counter
from datetime import timedelta


def simulate_schedule(schedules, *, delay_by_train=None, platform_by_schedule=None,
                      dwell_by_schedule=None, disabled_section_ids=None, weather_buffer_minutes=0,
                      section_reservations=None, added_section_load=None,
                      arrival_by_schedule=None, departure_by_schedule=None, priority_by_train=None):
    delay_by_train = delay_by_train or {}
    platform_by_schedule = platform_by_schedule or {}
    dwell_by_schedule = dwell_by_schedule or {}
    arrival_by_schedule = arrival_by_schedule or {}
    departure_by_schedule = departure_by_schedule or {}
    priority_by_train = priority_by_train or {}
    weather_buffer_minutes = max(0, int(weather_buffer_minutes))
    disabled = set(disabled_section_ids or [])
    section_reservations = section_reservations or []
    added_section_load = added_section_load or {}
    original_total_delay = sum(max(0, int(row.get("train_delay", 0))) for row in {r["train_id"]:r for r in schedules}.values())
    scenario_delay_by_train = {}
    changed = []
    for row in schedules:
        item = dict(row)
        extra_delay = max(0, int(delay_by_train.get(row["train_id"], 0)))
        original_arrival = row.get("arrival")
        base_arrival = arrival_by_schedule.get(row["id"]) or original_arrival
        if base_arrival:
            item["arrival"] = base_arrival + timedelta(minutes=extra_delay + weather_buffer_minutes)
            if original_arrival:
                arrival_delta = max(0, int((item["arrival"]-original_arrival).total_seconds()/60))
                scenario_delay_by_train[row["train_id"]] = max(
                    scenario_delay_by_train.get(row["train_id"], 0), arrival_delta)
        base_departure = departure_by_schedule.get(row["id"])
        if base_departure:
            item["departure"] = base_departure + timedelta(minutes=extra_delay + weather_buffer_minutes)
        else:
            item["departure"] = (item.get("arrival") + timedelta(minutes=dwell_by_schedule.get(row["id"], row.get("dwell_minutes", 5)))) if item.get("arrival") else item.get("departure")
        item["platform_id"] = platform_by_schedule.get(row["id"], row.get("platform_id"))
        item["priority"] = priority_by_train.get(row["train_id"], row.get("priority"))
        item["extra_delay"] = extra_delay
        changed.append(item)
    by_platform = Counter()
    conflicts = []
    for i, first in enumerate(changed):
        if first.get("platform_id") is None or first.get("arrival") is None or first.get("departure") is None:
            continue
        for second in changed[i+1:]:
            if second.get("platform_id") == first["platform_id"] and second.get("arrival") and second.get("departure") and second["arrival"] < first["departure"] and second["departure"] > first["arrival"]:
                conflicts.append((first["id"], second["id"]))
                by_platform[first["platform_id"]] += 1
    current_delay_by_train = {row["train_id"]: max(0, int(row.get("train_delay", 0))) for row in schedules}
    total_delay = sum(delay + scenario_delay_by_train.get(train_id, 0)
                      for train_id, delay in current_delay_by_train.items())
    # Occupancy is measured from schedule windows; disabled sections are flagged, never rerouted automatically.
    platform_windows = {}
    for item in changed:
        if item.get("platform_id") is not None and item.get("arrival") and item.get("departure"):
            platform_windows.setdefault(item["platform_id"], []).append(item)
    utilization = {platform: min(100.0, round(sum((r["departure"]-r["arrival"]).total_seconds()/60 for r in rows) / 240 * 100, 1))
                   for platform, rows in platform_windows.items()}
    def occupancy(reservations, apply_changes):
        groups = {}
        for row in reservations:
            if row.get("status") in {"cancelled", "completed"}:
                continue
            shift = (max(0,int(delay_by_train.get(row["train_id"],0))) + (weather_buffer_minutes if apply_changes else 0)) if apply_changes else 0
            start, end = row["entry"]+timedelta(minutes=shift), row["exit"]+timedelta(minutes=shift)
            groups.setdefault(row["section_id"], []).append((start,end,row.get("capacity",1),row.get("code",str(row["section_id"]))))
        summary=[]
        for section_id, windows in groups.items():
            capacity=windows[0][2]
            events=[]
            for start,end,_,_ in windows:
                events.extend([(start,1),(end,0)])
            active=peak=0
            for _,entering in sorted(events,key=lambda event:(event[0],event[1])):
                active += 1 if entering else -1
                peak=max(peak,active)
            summary.append({"section_id":section_id,"section":windows[0][3],"peak_reserved":peak,
                "capacity":capacity,"capacity_conflict":peak>capacity})
        return summary
    original_occupancy=occupancy(section_reservations,False)
    predicted_occupancy=occupancy(section_reservations,True)
    if added_section_load:
        from datetime import datetime
        scenario_base = min((row["arrival"] for row in changed if row.get("arrival")), default=datetime.now())
        extra = []
        next_train_id = -1
        for section_id, specification in added_section_load.items():
            if isinstance(specification, dict):
                count = max(0, int(specification.get("count", 0)))
            else:
                count = max(0, int(specification))
            section_rows = [row for row in section_reservations if row["section_id"] == section_id
                and row.get("status") not in {"cancelled", "completed"}]
            sample = section_rows[0] if section_rows else None
            if not sample and not isinstance(specification, dict):
                continue
            capacity = sample["capacity"] if sample else specification["capacity"]
            code = sample["code"] if sample else specification.get("code", str(section_id))
            entry = min((row["entry"] for row in section_rows), default=scenario_base)
            exit_time = max((row["exit"] for row in section_rows), default=entry+timedelta(minutes=15))
            for _ in range(count):
                extra.append({"section_id":section_id,"code":code,"capacity":capacity,
                    "train_id":next_train_id,"entry":entry,"exit":exit_time,"status":"planned"})
                next_train_id -= 1
        if extra:
            predicted_occupancy=occupancy(section_reservations+extra,True)
    original_conflicts=sum(row["capacity_conflict"] for row in original_occupancy)
    predicted_conflicts=sum(row["capacity_conflict"] for row in predicted_occupancy)
    return {"original_total_delay_minutes": original_total_delay,
        "predicted_total_delay_minutes": total_delay,
        "delay_change_minutes": total_delay-original_total_delay,
        "original_platform_conflicts": sum(1 for i,a in enumerate(schedules) for b in schedules[i+1:]
            if a.get("platform_id") == b.get("platform_id") and a.get("arrival") and a.get("departure") and b.get("arrival") and b.get("departure") and b["arrival"] < a["departure"] and b["departure"] > a["arrival"]),
        "predicted_platform_conflicts": len(conflicts),
        "original_section_capacity_conflicts": original_conflicts,
        "predicted_section_capacity_conflicts": predicted_conflicts,
        "section_occupancy": predicted_occupancy,
        "platform_utilization_percent": utilization,
        "unavailable_sections": sorted(disabled),
        "throughput_trains_per_hour": max(0, round(len(changed) - len(conflicts))),
        "schedule_preview": changed,
        "applied_to_database": False}
