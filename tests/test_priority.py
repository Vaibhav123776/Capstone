from modules.train_priority.scheduler import rank_trains


def test_manual_priority_and_emergency_change_advisory_order():
    trains = [
        {"number":"F1", "category":"Freight", "priority":1, "delay_minutes":0, "is_emergency":False},
        {"number":"E1", "category":"Express", "priority":2, "delay_minutes":0, "is_emergency":False},
        {"number":"X1", "category":"Passenger", "priority":5, "delay_minutes":0, "is_emergency":True},
    ]
    ranked = rank_trains(trains)
    assert [row["number"] for row in ranked] == ["X1", "F1", "E1"]
    assert ranked[0]["rank"] == 0 and ranked[0]["is_emergency"]


def test_emergency_category_is_ranked_as_emergency():
    row = rank_trains([{"number":"X2", "category":"Emergency", "priority":4,
        "delay_minutes":0, "is_emergency":False}])[0]
    assert row["rank"] == 0
    assert row["is_emergency"]
