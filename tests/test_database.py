from sqlalchemy import create_engine, inspect

from database.db import Base
from database import models  # noqa: F401


def test_database_metadata_covers_operational_tables():
    engine=create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    tables=set(inspect(engine).get_table_names())
    assert {"users","stations","railway_sections","trains","platforms","schedules",
        "train_positions","section_reservations","conflicts","notifications","weather_records",
        "optimization_results","operator_decisions","simulation_runs"} <= tables
