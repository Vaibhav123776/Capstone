# Railway Traffic Management Decision Support System

SIH25022-inspired local prototype using clearly simulated railway data. It is an operator decision-support tool and does not connect to signalling or control real train movement.

## Current phase

The project has a runnable Streamlit dashboard, modular directory structure, SQLAlchemy schema, and deterministic simulated seed data. The dashboard reads from the local SQLite database and includes Overview, Train Monitoring, Sections & Platforms, and Conflicts & Weather pages.

## Local setup

Requires Python 3.11 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m database.init_db
python -m database.seed_data
streamlit run app.py
```

Open the Local URL printed in the terminal (normally `http://localhost:8501`). Use the page selector in the left sidebar to navigate.

On its first run, the app creates and seeds the SQLite database if it is empty. The sample content is simulated.

The SQLite database is stored at `data/railway.db`. Seed data is deterministic, covers 10 stations, 16 sections, more than 5 platforms and 25 trains, and includes deliberately overlapping platform schedules plus weather and delay scenarios. Seeding is idempotent for a non-empty station table.

## Planned phases

Next: implement editable train/section/platform operations and persistent conflict notifications. Then add prediction and route optimization, simulation and deployment guidance. Predictions trained on synthetic data will be labelled as demonstrations and must not be interpreted as validated operational accuracy.

## Cloud deployment

Streamlit Community Cloud can host the UI, but its local filesystem is not a durable shared database. For persistent multi-user deployment, configure `DATABASE_URL` for a managed PostgreSQL service and apply schema migrations before use. No deployed URL is claimed by this repository.
