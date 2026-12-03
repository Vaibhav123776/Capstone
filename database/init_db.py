from database import models  # noqa: F401 - registers mapped tables
from database.db import Base, engine


def initialize_database():
    Base.metadata.create_all(bind=engine)


if __name__ == "__main__":
    initialize_database()
    print("Railway database tables initialized.")
