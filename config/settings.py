from pathlib import Path
import os

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(PROJECT_ROOT / 'data' / 'railway.db').as_posix()}")
RANDOM_SEED = int(os.getenv("RANDOM_SEED", "25022"))
