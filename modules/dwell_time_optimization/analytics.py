"""Station dwell-time summaries and non-binding improvement hints."""
from collections import defaultdict


def summarize_dwell(schedules):
    groups = defaultdict(list)
    for row in schedules:
        groups[row["station"]].append(int(row.get("dwell_minutes", 0)))
    result = []
    for station, values in sorted(groups.items()):
        average = sum(values) / len(values)
        result.append({"station": station, "stops": len(values), "average_dwell_minutes": round(average, 1),
            "maximum_dwell_minutes": max(values),
            "recommendation": "Review stops above 12 minutes" if max(values) > 12 else "Dwell times within the current demonstration threshold."})
    return result
