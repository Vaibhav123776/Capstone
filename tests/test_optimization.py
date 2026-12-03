from optimization.route_finder import ant_colony_route, dijkstra_route
from optimization.platform_optimizer import optimize_platform_assignments


def _sections():
    return [
        {"id":1,"code":"A","from_station_id":1,"to_station_id":2,"distance_km":10,"capacity":1,"tracks":1,"direction":"forward","is_available":True},
        {"id":2,"code":"B","from_station_id":2,"to_station_id":3,"distance_km":10,"capacity":1,"tracks":1,"direction":"forward","is_available":True},
        {"id":3,"code":"C","from_station_id":1,"to_station_id":3,"distance_km":40,"capacity":1,"tracks":1,"direction":"bidirectional","is_available":True},
    ]


def test_dijkstra_finds_shortest_permitted_route():
    result=dijkstra_route(_sections(),1,3)
    assert result["feasible"]
    assert [edge["code"] for edge in result["sections"]] == ["A","B"]


def test_closed_or_saturated_section_not_recommended():
    sections=_sections()
    sections[0]["is_available"]=False
    result=dijkstra_route(sections,1,3,congestion_counts={3:1})
    assert not result["feasible"]


def test_aco_returns_a_feasible_route_deterministically():
    first=ant_colony_route(_sections(),1,3,seed=3,ants=8,iterations=8)
    second=ant_colony_route(_sections(),1,3,seed=3,ants=8,iterations=8)
    assert first["feasible"] and first["sections"] == second["sections"]


def test_platform_optimizer_respects_configured_headway():
    schedules = [
        {"id": 1, "train": "T1", "station_id": 1, "start_min": 0, "end_min": 10},
        {"id": 2, "train": "T2", "station_id": 1, "start_min": 12, "end_min": 20},
    ]
    platforms = [{"id": 1, "station_id": 1, "status": "available"}]
    assert not optimize_platform_assignments(schedules, platforms, headway_minutes=5)["feasible"]
    assert optimize_platform_assignments(schedules, platforms, headway_minutes=1)["feasible"]
