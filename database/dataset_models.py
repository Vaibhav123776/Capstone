"""Additional ORM state for uploaded railway dataset bundles."""
from datetime import datetime

from sqlalchemy import DateTime, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from database.db import Base


class DatasetImportState(Base):
    """Persistent metadata and optional training rows for the active uploaded dataset."""
    __tablename__ = "dataset_import_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dataset_name: Mapped[str] = mapped_column(String(255))
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    training_data: Mapped[list | None] = mapped_column(JSON, nullable=True)
