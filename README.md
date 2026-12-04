# Railway Traffic Management Decision Support System

SIH25022-inspired Streamlit application for managing a simulated railway network. It includes train, station, section, platform, schedule, alert, route, prediction, and what-if workflows backed by SQLAlchemy and SQLite.

**Every record and map marker is simulated.** This application is a decision-support capstone demo. It does not connect to Indian Railways data, signalling, or train controls. AI and optimization results are advisory and require human review.

## Open the deployed demo

[Launch the Streamlit app](https://capstone-il2jxbx6cugwjvggahscwt.streamlit.app/)

Source code: [Vaibhav123776/Capstone on GitHub](https://github.com/Vaibhav123776/Capstone).

Use the page selector in the left sidebar to open any of the 15 control-room pages. The app has no login, so anyone with the public link can change the current demo data. Streamlit Community Cloud's local SQLite file is temporary; edits may reset when the app restarts or redeploys. Use the local setup below when you need saved records.

## Run it on Windows

Open PowerShell in the project folder. Confirm `app.py` is present before starting Streamlit; run the command without a trailing backslash.

```powershell
cd C:\Users\Vaibhav\OneDrive\Desktop\capstone
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m database.init_db
python -m database.seed_data
.\.venv\Scripts\streamlit.exe run app.py
```

Then open the **Local URL** printed in the terminal, usually `http://localhost:8501`. If the virtual environment does not exist yet, create it first with `python -m venv .venv`.

To stop the local server, focus the PowerShell window and press **Ctrl+C**. Local edits are stored in `data/railway.db`; the app initializes missing tables and seeds an empty database on startup.

## What to click to try the workflows

1. **Overview**: review the seeded simulated trains, network counts, delays, conflicts, and alerts.
2. **Live Train Monitoring**: select a train, update its details or status, or add a simulated train.
3. **Railway Network Map**: inspect the map markers and choose a section in **Inspect a section** for its capacity, tracks, headway, status, and reservations.
4. **Section Traffic Monitoring**: review booked section load, add a reservation, or create a station/section. Use **Update section capacity and availability** to change its settings.
5. **Platform Management**: update platform status, change a schedule assignment, or calculate an OR-Tools plan. The solver plan is advisory until you apply a reviewed assignment yourself.
6. **Conflict Detection**: click **Run conflict detection**, review each affected train and recommendation, record a decision, then resolve reviewed items.
7. **AI Congestion Prediction**: inspect the generated model metrics and per-section estimates. Use **Create alerts** to add deduplicated demo alerts.
8. **Optimal Route Recommendations**: choose different origin/destination stations and click **Find feasible route**. Dijkstra and Ant Colony Optimization are both available.
9. **Train Priority Management**: change the simulated priority or emergency flag and review the advisory ranking.
10. **Weather Monitoring** and **Dwell Time Analytics**: add a simulated weather record or adjust a stop's dwell time.
11. **What-if Simulation**: change arrival/departure, delay, platform, priority, weather buffer, section availability, or section load. Compare the scenario, then click **Save this simulation run** to save only the scenario record.
12. **Notification Center**: review and resolve alerts. **Reports and Analytics**: download CSV files for trains, schedules, conflicts, decisions, optimizations, and simulation runs.
13. **Datasets and Downloads**: download the sample ZIP, keep its six operational CSV filenames and headers, edit the rows, then upload the ZIP. Review the preview, check the replacement confirmation, and click **Apply dataset to all pages**. The app validates links between stations, sections, trains, schedules, reservations, and weather before replacing the active records together. Conflicts and weather alerts are recalculated; other pages then read the imported records from SQLite. A single unrelated CSV cannot populate every page. On the AI Congestion Prediction page, an included synthetic_congestion_training.csv trains the model from its labels; without it, the demonstration model remains active. You can also download a ZIP of the current active data or save sample CSV files locally.

Most changes in local development persist in SQLite across app restarts. What-if changes remain a preview; saving a run does not apply them to schedules or reservations.

## Database and configuration

- Default local database: `data/railway.db` (SQLite).
- `DATABASE_URL` can override the SQLAlchemy connection string. `.env.example` shows the local SQLite setting; copy it to `.env` only if you need local environment overrides.
- `python -m database.init_db` creates tables and applies small additive migrations for earlier demo databases.
- `python -m database.seed_data` creates deterministic sample records only when needed. It covers 10 stations, 16 sections, 25 trains, platform schedules, conflicts, reservations, weather, and positions.
- Ready-to-use simulated CSV datasets are in `data/sample_data/`. Regenerate them with `python -m services.dataset_service`. The ML sample has 2,400 generated rows.
- `data/*.db` is ignored by Git so personal/local data is not uploaded.

For shared, durable cloud records, configure a managed database through Streamlit secrets and use a PostgreSQL SQLAlchemy URL. Do not rely on Streamlit Community Cloud's local SQLite file for persistence across restarts. Back up local SQLite files before moving or resetting them.

## Tests

With dependencies installed, run:

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider
```

## Implemented workflows

- Train CRUD and simulated status, delay, speed, priority, and emergency flag.
- Station, railway section, track/capacity/headway, platform, schedule, and reservation management.
- Simulated section entry/exit events and train-position map markers.
- Platform overlap/headway, section capacity/physical-track, and delay-induced conflict detection with persistent, deduplicated notifications.
- Random Forest congestion and delay estimates: the model uses generated sample data by default, or the labeled training CSV in an uploaded bundle. Holdout metrics depend on the selected data and labels and are not independently validated.
- Direction-aware Dijkstra and deterministic Ant Colony route recommendations, plus OR-Tools CP-SAT platform planning.
- Weather impact buffers, dwell-time summaries, train priority ranking, human decision audit, what-if simulation, and CSV exports.
- A dataset center that previews, downloads, and saves CSV bundles, and validates/imports a complete ZIP so the dashboard pages use the uploaded railway records.

The system is a single-process demo. It has no user authentication, live railway feed, multi-user synchronization, or operational authority. For a real deployment, add access control, a durable shared database, migrations, audit/security review, and authorized integrations before exposing real data.
