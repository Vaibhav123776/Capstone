"""Constraint-based platform allocation recommendations using OR-Tools CP-SAT."""
from ortools.sat.python import cp_model


def optimize_platform_assignments(schedules, platforms, *, headway_minutes=5, time_limit_seconds=3):
    """Return a feasible assignment for fixed windows; never writes the database."""
    if headway_minutes < 0:
        return {"feasible": False, "assignments": [], "status": "invalid_headway"}
    model = cp_model.CpModel()
    if not schedules:
        return {"feasible": True, "assignments": [], "status": "empty"}
    variables = {}
    intervals_by_platform = {p["id"]: [] for p in platforms if p["status"] != "closed"}
    for item in schedules:
        if item["end_min"] <= item["start_min"]:
            return {"feasible": False, "assignments": [], "status": "invalid_schedule_window"}
        choices = []
        for platform in platforms:
            if platform["status"] == "closed" or platform["station_id"] != item["station_id"]:
                continue
            choose = model.new_bool_var(f"s{item['id']}_p{platform['id']}")
            start = model.new_int_var(item["start_min"], item["start_min"], f"start_{item['id']}_{platform['id']}")
            duration = item["end_min"] - item["start_min"] + headway_minutes
            padded_end = item["start_min"] + duration
            end = model.new_int_var(padded_end, padded_end, f"end_{item['id']}_{platform['id']}")
            interval = model.new_optional_interval_var(start, duration, end, choose, f"interval_{item['id']}_{platform['id']}")
            variables[(item["id"], platform["id"])] = choose
            intervals_by_platform[platform["id"]].append(interval)
            choices.append(choose)
        if choices:
            model.add_exactly_one(choices)
        else:
            return {"feasible": False, "assignments": [], "status": "no_platform_at_station"}
    for intervals in intervals_by_platform.values():
        model.add_no_overlap(intervals)
    # Small deterministic preference: retain current assignments when possible.
    changes = []
    for item in schedules:
        for platform in platforms:
            variable = variables.get((item["id"], platform["id"]))
            if variable is not None and item.get("current_platform_id") == platform["id"]:
                changes.append(variable)
    if changes:
        model.maximize(sum(changes))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_seconds
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {"feasible": False, "assignments": [], "status": solver.status_name(status)}
    assignments = []
    for item in schedules:
        selected = next((platform["id"] for platform in platforms
            if (item["id"], platform["id"]) in variables and solver.value(variables[(item["id"], platform["id"])])), None)
        assignments.append({"schedule_id": item["id"], "train": item.get("train"), "platform_id": selected,
                            "station_id": item["station_id"]})
    return {"feasible": True, "assignments": assignments, "status": solver.status_name(status)}
