"""Transparent, configurable dispatch priority score for recommendations."""

BASE_RANK = {"Emergency": 0, "Superfast": 1, "Express": 2, "Passenger": 3, "Freight": 4}


def priority_score(train):
    is_emergency = bool(train.get("is_emergency")) or train.get("category") == "Emergency"
    category_rank = BASE_RANK.get(train.get("category"), 4)
    try:
        configured_rank = int(train.get("priority", max(1, category_rank)))
    except (TypeError, ValueError):
        configured_rank = category_rank
    configured_rank = min(5, max(1, configured_rank))
    rank = 0 if is_emergency else configured_rank
    delay = max(0, int(train.get("delay_minutes", 0)))
    score = 100 - 20 * rank + min(delay, 60) * 0.15
    reason = "Emergency status" if is_emergency else f"Configured priority {configured_rank} ({train.get('category', 'Other')})"
    if delay:
        reason += f"; {delay} minute delay adds urgency"
    return {"score": round(score, 2), "rank": rank, "is_emergency": is_emergency, "reason": reason,
            "safety_note": "Priority is advisory and never overrides safety, headway, capacity, or mandatory railway rules."}


def rank_trains(trains):
    return sorted([{**train, **priority_score(train)} for train in trains],
                  key=lambda row: (row["rank"], -row["delay_minutes"], row["number"]))
