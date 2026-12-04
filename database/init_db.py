from sqlalchemy import inspect, text

from database import dataset_models, models  # noqa: F401 - registers mapped tables
from database.db import Base, engine


def initialize_database():
    Base.metadata.create_all(bind=engine)
    # Lightweight additive migration for databases created by earlier demo versions.
    with engine.begin() as connection:
        train_columns = {column["name"] for column in inspect(connection).get_columns("trains")}
        section_columns = {column["name"] for column in inspect(connection).get_columns("railway_sections")}
        if "is_emergency" not in train_columns:
            connection.execute(text("ALTER TABLE trains ADD COLUMN is_emergency BOOLEAN NOT NULL DEFAULT FALSE"))
        if "headway_minutes" not in section_columns:
            connection.execute(text("ALTER TABLE railway_sections ADD COLUMN headway_minutes INTEGER NOT NULL DEFAULT 5"))
        reservation_columns = {column["name"] for column in inspect(connection).get_columns("section_reservations")}
        if "track_number" not in reservation_columns:
            connection.execute(text("ALTER TABLE section_reservations ADD COLUMN track_number INTEGER NOT NULL DEFAULT 1"))


if __name__ == "__main__":
    initialize_database()
    print("Railway database tables initialized.")
