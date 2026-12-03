"""Dijkstra and Ant Colony route search over explicitly directed sections."""
from heapq import heappop, heappush
import random


def _adjacency(sections, train_priority=3, congestion_counts=None, delay_by_section=None):
    congestion_counts = congestion_counts or {}
    delay_by_section = delay_by_section or {}
    graph = {}
    for section in sections:
        if not section["is_available"]:
            continue
        reserved = congestion_counts.get(section["id"], 0)
        available_slots = min(section["capacity"], section["tracks"])
        if reserved >= available_slots:
            continue
        source, target = section["from_station_id"], section["to_station_id"]
        direction = (section["direction"] or "bidirectional").lower()
        weight = max(0.1, float(section["distance_km"]))
        weight += 14 * reserved
        weight += max(0, delay_by_section.get(section["id"], 0)) * (1 + max(0, 5-train_priority)*0.08)
        weight += max(0, 2-section["capacity"]) * 10
        forward = {"both", "bidirectional", "two-way", "forward"}
        reverse = {"both", "bidirectional", "two-way", "reverse"}
        if direction in forward:
            graph.setdefault(source, []).append((target, section, weight, "forward"))
        if direction in reverse:
            graph.setdefault(target, []).append((source, section, weight, "reverse"))
    return graph


def dijkstra_route(sections, source_station_id, destination_station_id, *, train_priority=3,
                   congestion_counts=None, delay_by_section=None):
    graph = _adjacency(sections, train_priority, congestion_counts, delay_by_section)
    queue = [(0.0, source_station_id, [])]
    best = {source_station_id: 0.0}
    while queue:
        cost, station, path = heappop(queue)
        if station == destination_station_id:
            return {"algorithm": "Dijkstra", "feasible": True, "cost": round(cost, 2), "sections": path}
        if cost > best.get(station, float("inf")):
            continue
        for next_station, section, weight, direction in graph.get(station, []):
            candidate = cost + weight
            if candidate < best.get(next_station, float("inf")):
                best[next_station] = candidate
                entry = {"code": section["code"], "section_id": section["id"],
                    "from_station_id": station, "to_station_id": next_station,
                    "distance_km": section["distance_km"], "direction": direction,
                    "capacity": section["capacity"], "weight": round(weight, 2)}
                heappush(queue, (candidate, next_station, path + [entry]))
    return {"algorithm": "Dijkstra", "feasible": False, "cost": None, "sections": [],
            "reason": "No route exists using currently available sections and their configured directions."}


def ant_colony_route(sections, source_station_id, destination_station_id, *, train_priority=3,
                     congestion_counts=None, delay_by_section=None, ants=28, iterations=35, seed=25022):
    graph = _adjacency(sections, train_priority, congestion_counts, delay_by_section)
    rng = random.Random(seed)
    pheromone = {(node, nxt, section["id"]): 1.0 for node, edges in graph.items() for nxt, section, _, _ in edges}
    best_path, best_cost = None, float("inf")
    for _ in range(iterations):
        candidates = []
        for _ant in range(ants):
            node, visited, path, cost = source_station_id, {source_station_id}, [], 0.0
            while node != destination_station_id:
                options = [(nxt, sec, weight, direction) for nxt, sec, weight, direction in graph.get(node, []) if nxt not in visited]
                if not options:
                    break
                weights = [pheromone[(node, nxt, sec["id"])] ** 1.2 * (1 / max(weight, 0.1)) ** 2 for nxt, sec, weight, _ in options]
                nxt, section, edge_cost, direction = rng.choices(options, weights=weights, k=1)[0]
                path.append({"code": section["code"], "section_id": section["id"],
                    "from_station_id": node, "to_station_id": nxt, "distance_km": section["distance_km"],
                    "direction": direction, "capacity": section["capacity"], "weight": round(edge_cost, 2)})
                cost += edge_cost
                node = nxt
                visited.add(node)
            if node == destination_station_id:
                candidates.append((cost, path))
                if cost < best_cost:
                    best_cost, best_path = cost, path
        for key in pheromone:
            pheromone[key] *= 0.82
        for cost, path in candidates:
            deposit = 1 / max(cost, 1)
            for edge in path:
                key = (edge["from_station_id"], edge["to_station_id"], edge["section_id"])
                pheromone[key] += deposit
    if best_path is None:
        return {"algorithm": "Ant Colony Optimization", "feasible": False, "cost": None, "sections": [],
                "reason": "No feasible route found under current section availability and direction settings."}
    return {"algorithm": "Ant Colony Optimization", "feasible": True,
            "cost": round(best_cost, 2), "sections": best_path}
