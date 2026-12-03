"""Decision-support weather buffer guidance; never prescribes train speed."""


def weather_impact(condition, visibility_km, rainfall_mm=0):
    condition = (condition or "clear").strip().lower()
    buffer = {"clear": 0, "cloudy": 0, "rain": 5, "fog": 8, "storm": 15}.get(condition, 3)
    if visibility_km < 2:
        buffer += 5
    if rainfall_mm >= 10:
        buffer += 5
    return {"buffer_minutes": buffer,
        "severity": "high" if buffer >= 15 else "medium" if buffer >= 5 else "low",
        "reason": f"{condition.title()} conditions, {visibility_km:g} km visibility, {rainfall_mm:g} mm rainfall.",
        "disclaimer": "Review local operating rules; this is not a speed instruction."}
