"""Streamlit control-room dashboard for the simulated railway network."""
from datetime import datetime, timedelta
from io import StringIO
import hashlib
import json
import logging
import pandas as pd
import plotly.express as px
import folium
import streamlit as st
from streamlit_folium import st_folium
from sqlalchemy import func, select

from database.db import SessionLocal
from database.init_db import initialize_database
from database.models import Platform, RailwaySection, Schedule, Station, Train, WeatherRecord
from database.models import Conflict, Notification, OptimizationResult, OperatorDecision, SectionReservation, SimulationRun
from database.seed_data import seed_database
from ai_models.congestion_model import (FEATURES, predict_congestion, predict_congestion_from_operational_data,
    train_and_evaluate, train_and_evaluate_frame)
from modules.dwell_time_optimization.analytics import summarize_dwell
from modules.simulation.engine import simulate_schedule
from modules.train_priority.scheduler import rank_trains
from modules.weather_management.impact import weather_impact
from optimization.route_finder import dijkstra_route
from services.analytics_service import (dashboard_metrics, dwell_metrics, optimize_platform_schedule,
    route_recommendation, section_loads, weather_records, what_if_data, what_if_section_reservations)
from services.conflict_service import detect_conflicts, list_conflicts, resolve_conflict
from services.notification_service import list_notifications, refresh_environment_alerts, resolve_notification
from services.notification_service import notify_once
from services.dataset_service import dataset_bundle, generate_sample_datasets, save_sample_datasets
from services.dataset_import_service import DatasetImportError, export_current_dataset_frames, get_active_dataset_state, import_dataset_bundle, preview_dataset_bundle
from services.railway_service import (OperationError, assign_platform, change_schedule_dwell,
    create_platform, create_section, create_section_reservation, create_station, create_train,
    delete_train, list_platforms, list_schedules, list_sections, list_section_reservations,
    list_stations, list_trains, record_operator_decision, record_section_entry,
    record_section_exit, list_train_positions, update_platform_status, update_schedule, update_section, update_train, update_weather)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)
px.defaults.template = "plotly_white"

@st.cache_resource
def _fit_uploaded_dataset_model(training_json):
    return train_and_evaluate_frame(pd.read_json(StringIO(training_json)))




st.set_page_config(page_title="Railway Traffic Control", page_icon="🚆", layout="wide")
st.markdown("""
<style>
  :root { --navy:#10233f; --blue:#1767a5; --ink:#172b4d; --muted:#65758b;
          --line:#dfe7f1; --canvas:#f3f6fb; }
  .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {
      background:var(--canvas) !important; color:var(--ink) !important; }
  [data-testid="stHeader"] { background:transparent !important; }
  [data-testid="stMainBlockContainer"] { max-width:1500px; padding-top:1.8rem; padding-bottom:3rem; }
  [data-testid="stMarkdownContainer"], [data-testid="stHeading"],
  [data-testid="stWidgetLabel"], [data-testid="stMetricLabel"],
  [data-testid="stMetricValue"], [data-testid="stMetricDelta"] { color:var(--ink) !important; }
  [data-testid="stHeading"] { letter-spacing:-.025em; }
  [data-testid="stSidebar"] { background:linear-gradient(180deg,#10233f 0%,#142f50 100%); }
  [data-testid="stSidebar"] * { color:#f4f7fb; }
  [data-testid="stSidebar"] label[data-baseweb="radio"] {
      border-radius:9px; padding:.22rem .32rem; transition:background .16s ease; }
  [data-testid="stSidebar"] label[data-baseweb="radio"]:hover { background:rgba(255,255,255,.09); }
  .sidebar-notice { background:rgba(255,255,255,.08); border:1px solid rgba(255,255,255,.18);
      color:#f4f7fb; padding:13px 14px; border-radius:12px; line-height:1.55; }
  .sidebar-notice strong { color:#ffffff; letter-spacing:.04em; font-size:.78rem; }
  .hero { position:relative; overflow:hidden; isolation:isolate;
      background:linear-gradient(115deg,#10233f 0%,#15558c 64%,#1978b8 100%);
      color:#f8fbff; padding:1.55rem 1.8rem; border:1px solid rgba(255,255,255,.13);
      border-radius:20px; margin-bottom:1.2rem; box-shadow:0 14px 32px rgba(16,35,63,.16); }
  .hero:after { content:""; position:absolute; z-index:-1; width:260px; height:260px;
      right:-65px; top:-145px; border-radius:50%; background:rgba(255,255,255,.09);
      box-shadow:0 0 0 34px rgba(255,255,255,.035),0 0 0 72px rgba(255,255,255,.025); }
  .hero-top { display:flex; align-items:center; justify-content:space-between; gap:1rem; margin-bottom:.7rem; }
  .hero-kicker { color:#c5def3; font-size:.72rem; font-weight:700; letter-spacing:.13em; }
  .hero-badge { border:1px solid rgba(255,255,255,.26); background:rgba(255,255,255,.11);
      padding:.28rem .65rem; border-radius:999px; color:#f8fbff; font-size:.68rem;
      font-weight:700; letter-spacing:.06em; }
  .hero h1 { color:#fff !important; margin:0; font-size:2rem; letter-spacing:-.035em; }
  .hero p { color:#e4eff9 !important; margin:.35rem 0 0; font-size:.97rem; }
  div[data-testid="stMetric"] { background:linear-gradient(155deg,#fff,#f9fbfe) !important;
      color:var(--ink) !important; border:1px solid var(--line); padding:15px 17px;
      border-radius:15px; box-shadow:0 5px 16px rgba(24,49,79,.055);
      transition:transform .16s ease,box-shadow .16s ease; }
  div[data-testid="stMetric"]:hover { transform:translateY(-2px); box-shadow:0 10px 22px rgba(24,49,79,.11); }
  div[data-testid="stMetric"] label, div[data-testid="stMetric"] div { color:var(--ink) !important; }
  [data-testid="stMetricLabel"] { color:var(--muted) !important; font-weight:600; }
  [data-testid="stMetricValue"] { font-weight:700; letter-spacing:-.035em; }
  [data-testid="stDataFrame"], [data-testid="stTable"] { border:1px solid var(--line);
      border-radius:12px; overflow:hidden; box-shadow:0 4px 14px rgba(24,49,79,.045); }
  [data-testid="stAlert"] { border-radius:12px; }
  .stButton > button, .stDownloadButton > button, [data-testid^="stBaseButton-"] {
      border-radius:10px !important; font-weight:650 !important; transition:transform .15s ease,box-shadow .15s ease; }
  .stButton > button:hover, .stDownloadButton > button:hover,
  [data-testid^="stBaseButton-"]:hover { transform:translateY(-1px); box-shadow:0 6px 16px rgba(23,103,165,.15); }
  [data-testid="stBaseButton-primary"] { background:linear-gradient(110deg,#1767a5,#217fba) !important;
      border:0 !important; color:#fff !important; }
  [data-baseweb="select"] > div, [data-baseweb="input"] > div,
  [data-baseweb="textarea"] > div { border-radius:10px !important; }
  [data-testid="stTabs"] [data-baseweb="tab-list"] { gap:.35rem; }
  [data-testid="stTabs"] button[role="tab"] { font-weight:600; }
  hr { border-color:var(--line); }
  @media (max-width:700px) { [data-testid="stMainBlockContainer"] { padding:1rem 1rem 2rem; }
      .hero { padding:1.25rem; border-radius:16px; } .hero h1 { font-size:1.65rem; } }
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def prepare_database():
    """Create and seed a fresh local/cloud instance once per app process."""
    initialize_database()
    seed_database()
    detect_conflicts()
    refresh_environment_alerts()


prepare_database()


def load_overview():
    with SessionLocal() as session:
        trains = session.execute(
            select(Train.number, Train.name, Train.category, Train.status, Train.priority,
                   Train.speed_kmph, Train.delay_minutes, Station.name.label("source"),
                   Station.code.label("source_code"))
            .join(Station, Train.source_station_id == Station.id)
            .order_by(Train.number)
        ).mappings().all()
        train_rows = [dict(row) for row in trains]
        destinations = dict(session.execute(select(Train.number, Station.name)
            .join(Station, Train.destination_station_id == Station.id)).all())
        for row in train_rows:
            row["destination"] = destinations[row["number"]]
        totals = {
            "trains": session.scalar(select(func.count()).select_from(Train)) or 0,
            "sections": session.scalar(select(func.count()).select_from(RailwaySection)) or 0,
            "stations": session.scalar(select(func.count()).select_from(Station)) or 0,
            "platforms": session.scalar(select(func.count()).select_from(Platform)) or 0,
            "available_platforms": session.scalar(select(func.count()).select_from(Platform).where(Platform.status == "available")) or 0,
            "weather_records": session.scalar(select(func.count()).select_from(WeatherRecord)) or 0,
        }
        schedules = session.execute(select(Schedule.id, Schedule.train_id, Schedule.platform_id,
            Schedule.scheduled_arrival, Schedule.scheduled_departure).where(Schedule.platform_id.is_not(None))).all()
    return train_rows, totals, schedules


def find_platform_conflicts(schedules):
    """Find overlapping simulated platform bookings using their schedule windows."""
    conflicts = []
    by_platform = {}
    for schedule in schedules:
        by_platform.setdefault(schedule.platform_id, []).append(schedule)
    for platform_id, bookings in by_platform.items():
        bookings.sort(key=lambda item: item.scheduled_arrival or item.scheduled_departure)
        for index, first in enumerate(bookings):
            if first.scheduled_arrival is None or first.scheduled_departure is None:
                continue
            for second in bookings[index + 1:]:
                if second.scheduled_arrival is None or second.scheduled_departure is None:
                    continue
                if second.scheduled_arrival < first.scheduled_departure and second.scheduled_departure > first.scheduled_arrival:
                    conflicts.append({"platform_id": platform_id, "first_train_id": first.train_id,
                        "second_train_id": second.train_id, "from": first.scheduled_arrival,
                        "until": min(first.scheduled_departure, second.scheduled_departure)})
    return conflicts


def main():
    train_rows, totals, schedules = load_overview()
    conflicts = find_platform_conflicts(schedules)
    delayed = sum(row["delay_minutes"] > 0 for row in train_rows)
    pages = ["Overview", "Train Monitoring", "Sections & Platforms", "Conflicts & Weather"]
    st.sidebar.title("🚆 Rail Control")
    st.sidebar.caption("SIH25022 · Local simulated environment")
    page = st.sidebar.radio("Open page", pages)
    st.sidebar.divider()
    st.sidebar.info("Simulated decision support only. This app does not control railway signalling or train movement.")

    st.markdown(f'<div class="hero"><h1>{page}</h1><p>Railway Traffic Management · Simulated network</p></div>', unsafe_allow_html=True)

    if page == "Overview":
        cols = st.columns(5)
        for col, label, value in zip(cols, ["Trains", "Sections", "Stations", "Platforms", "Delayed"],
                                     [totals["trains"], totals["sections"], totals["stations"], totals["platforms"], delayed]):
            col.metric(label, value)
        cols2 = st.columns(3)
        cols2[0].metric("Available platforms", totals["available_platforms"])
        cols2[1].metric("Platform schedule conflicts", len(conflicts))
        cols2[2].metric("Weather reports", totals["weather_records"])
        st.subheader("Train categories")
        category_counts = pd.DataFrame(train_rows).groupby("category", as_index=False).size().rename(columns={"size": "Trains"})
        left, right = st.columns([1, 1.5])
        left.plotly_chart(px.pie(category_counts, names="category", values="Trains", hole=.55,
                                 color_discrete_sequence=["#1767a5", "#3b82c4", "#71a9d8", "#f3a847"]), use_container_width=True)
        right.subheader("Current simulated traffic")
        right.dataframe(pd.DataFrame(train_rows)[["number", "name", "category", "status", "delay_minutes"]]
            .rename(columns={"number": "Train", "name": "Name", "category": "Type", "status": "Status", "delay_minutes": "Delay (min)"})
            .head(10), hide_index=True, use_container_width=True)
        st.caption("All figures come from the local SQLite database. Seed data is simulated and is not live Indian Railways data.")

    elif page == "Train Monitoring":
        df = pd.DataFrame(train_rows)
        filter_status = st.multiselect("Filter train status", sorted(df["status"].unique()), default=sorted(df["status"].unique()))
        df = df[df["status"].isin(filter_status)]
        st.dataframe(df[["number", "name", "category", "source", "destination", "status", "speed_kmph", "delay_minutes", "priority"]]
            .rename(columns={"number": "Train", "name": "Name", "category": "Type", "source": "From", "destination": "To",
                             "status": "Status", "speed_kmph": "Speed (km/h)", "delay_minutes": "Delay (min)", "priority": "Priority (1 highest)"}),
            hide_index=True, use_container_width=True)
        selected = st.selectbox("Inspect a train", df["number"].tolist()) if not df.empty else None
        if selected:
            row = next(item for item in train_rows if item["number"] == selected)
            st.info(f"{row['name']} · {row['source']} → {row['destination']} · {row['status']} · {row['delay_minutes']} min simulated delay")

    elif page == "Sections & Platforms":
        with SessionLocal() as session:
            sections = session.execute(select(RailwaySection.code, Station.name.label("from_station"),
                Station.code.label("from_code"), RailwaySection.to_station_id, RailwaySection.distance_km,
                RailwaySection.capacity, RailwaySection.tracks, RailwaySection.direction, RailwaySection.is_available)
                .join(Station, RailwaySection.from_station_id == Station.id).order_by(RailwaySection.code)).mappings().all()
            station_names = dict(session.execute(select(Station.id, Station.name)).all())
            platforms = session.execute(select(Platform.number, Platform.status, Station.name.label("station"), Station.code)
                .join(Station, Platform.station_id == Station.id).order_by(Station.code, Platform.number)).mappings().all()
        section_data = [dict(row) | {"to_station": station_names[row["to_station_id"]]} for row in sections]
        st.subheader("Railway sections")
        st.dataframe(pd.DataFrame(section_data).drop(columns=["to_station_id"]).rename(columns={"code": "Section", "from_station": "From", "from_code": "From code",
            "to_station": "To", "distance_km": "Distance (km)", "capacity": "Capacity", "tracks": "Tracks", "direction": "Direction", "is_available": "Available"}),
            hide_index=True, use_container_width=True)
        st.subheader("Platform inventory")
        st.dataframe(pd.DataFrame([dict(row) for row in platforms]).rename(columns={"station": "Station", "code": "Code", "number": "Platform", "status": "Status"}),
            hide_index=True, use_container_width=True)
        st.caption("Track direction and track count are shown as stored; the app does not infer that tracks are interchangeable.")

    else:
        if conflicts:
            st.warning(f"Found {len(conflicts)} overlapping platform schedule(s). These are simulated schedule checks, not signalling alerts.")
            train_by_id = {row_id: row["number"] for row_id, row in zip(
                [item["id"] for item in []], train_rows)}
            # Resolve train IDs and platform labels from the database for the conflict table.
            with SessionLocal() as session:
                train_numbers = dict(session.execute(select(Train.id, Train.number)).all())
                platform_labels = {p.id: f"{p.station.code} · Platform {p.number}" for p in session.scalars(select(Platform).join(Station)).all()}
            conflict_rows = [{"Platform": platform_labels.get(c["platform_id"], str(c["platform_id"])),
                              "Train A": train_numbers[c["first_train_id"]], "Train B": train_numbers[c["second_train_id"]],
                              "Overlap starts": c["from"], "Overlap until": c["until"]} for c in conflicts]
            st.dataframe(pd.DataFrame(conflict_rows), hide_index=True, use_container_width=True)
        else:
            st.success("No overlapping platform bookings found in the current sample.")
        with SessionLocal() as session:
            weather = session.execute(select(WeatherRecord.condition, WeatherRecord.visibility_km,
                WeatherRecord.rainfall_mm, WeatherRecord.impact_buffer_minutes, Station.name, Station.code)
                .join(Station, WeatherRecord.station_id == Station.id).order_by(Station.code)).mappings().all()
        weather_df = pd.DataFrame([dict(row) for row in weather])
        st.subheader("Simulated weather")
        st.dataframe(weather_df.rename(columns={"name": "Station", "code": "Code", "condition": "Condition", "visibility_km": "Visibility (km)",
            "rainfall_mm": "Rain (mm)", "impact_buffer_minutes": "Suggested buffer (min)"}), hide_index=True, use_container_width=True)
        st.caption("Weather buffers are decision-support examples. They are not speed or movement instructions.")


def _action(callable_, success="Saved."):
    try:
        result = callable_()
        st.success(success)
        return result
    except OperationError as exc:
        logger.info("Action rejected by validation: %s", exc)
        st.error(str(exc))
    except Exception:
        logger.exception("Unexpected action failure")
        st.error("Action failed unexpectedly. Check the Streamlit terminal or cloud logs for details.")
    return None


def _write_decision(kind, recommendation, decision, notes=""):
    return record_operator_decision(recommendation_type=kind,
        recommendation=recommendation, decision=decision, notes=notes)


def _render_overview():
    metrics = dashboard_metrics()
    cards = [("Active trains", metrics["active_trains"]), ("Sections", metrics["sections"]),
        ("Stations", metrics["stations"]), ("Available platforms", metrics["available_platforms"]),
        ("Occupied sections", metrics["occupied_sections"]), ("Delayed trains", metrics["delayed_trains"]),
        ("Open conflicts", metrics["active_conflicts"]),
        ("Open notifications", metrics["unresolved_notifications"]), ("Average delay (min)", metrics["average_delay"]),
        ("Section exits (last hour)", metrics["section_exits_last_hour"])]
    for start in range(0, len(cards), 3):
        cols = st.columns(3)
        for col, (label, value) in zip(cols, cards[start:start+3]):
            col.metric(label, value)
    trains = list_trains()
    left, right = st.columns([1, 1.5])
    if trains:
        counts = pd.DataFrame(trains).groupby("category", as_index=False).size().rename(columns={"size": "Trains"})
        left.plotly_chart(px.pie(counts, names="category", values="Trains", hole=.5,
            color_discrete_sequence=["#1767a5", "#3b82c4", "#71a9d8", "#f3a847"]), use_container_width=True)
        right.subheader("Train status")
        right.plotly_chart(px.histogram(pd.DataFrame(trains), x="status", color="category", barmode="group"), use_container_width=True)
        st.subheader("Latest train records")
        st.dataframe(pd.DataFrame(trains).drop(columns=["id", "source_station_id"], errors="ignore").head(15), hide_index=True, use_container_width=True)
    if st.button("Refresh conflict and environmental alerts", type="primary"):
        _action(lambda: (detect_conflicts(), refresh_environment_alerts()), "Conflict checks and deduplicated alerts refreshed.")
    st.caption("All data on this demonstration build is simulated. Recommendations do not control railway signalling or train movement.")


def _render_train_monitoring():
    trains = list_trains()
    if not trains:
        st.info("No train records.")
        return
    df = pd.DataFrame(trains)
    statuses = st.multiselect("Status filter", sorted(df.status.unique()), default=sorted(df.status.unique()))
    st.dataframe(df[df.status.isin(statuses)][["number", "name", "category", "source", "destination", "status", "speed_kmph", "delay_minutes", "priority", "is_emergency"]],
        hide_index=True, use_container_width=True)
    options = {f"{r['number']} · {r['name']}": r for r in trains}
    selection = st.selectbox("Inspect train", list(options))
    selected = options[selection]
    st.info(f"{selected['source']} → {selected['destination']} | {selected['status']} | {selected['delay_minutes']} min delay | priority {selected['priority']}")
    stations = list_stations()
    station_map = {f"{s['code']} · {s['name']}": s["id"] for s in stations}
    label_by_id = {s["id"]: f"{s['code']} · {s['name']}" for s in stations}
    with st.expander("Edit train details and schedule state"):
        with st.form("edit_train_form"):
            name = st.text_input("Train name", selected["name"])
            categories = sorted({"Emergency", "Superfast", "Express", "Passenger", "Freight"} |
                {str(train["category"]) for train in trains if train.get("category")})
            category = st.selectbox("Category", categories, index=categories.index(selected["category"]))
            c1,c2,c3 = st.columns(3)
            source = c1.selectbox("Source", list(station_map), index=list(station_map).index(label_by_id[selected["source_station_id"]]))
            destination = c2.selectbox("Destination", list(station_map), index=list(station_map).index(label_by_id[selected["destination_station_id"]]))
            status = c3.selectbox("Status", ["scheduled", "running", "delayed", "completed", "cancelled"], index=["scheduled", "running", "delayed", "completed", "cancelled"].index(selected["status"]) if selected["status"] in ["scheduled", "running", "delayed", "completed", "cancelled"] else 0)
            c4,c5,c6 = st.columns(3)
            priority = c4.selectbox("Priority", [1,2,3,4,5], index=min(4,max(0,selected["priority"]-1)))
            delay = c5.number_input("Delay minutes", min_value=0, value=int(selected["delay_minutes"]))
            speed = c6.number_input("Speed km/h (simulated)", min_value=0.0,
                value=float(selected["speed_kmph"]), step=5.0)
            emergency = st.checkbox("Emergency priority override", value=selected["is_emergency"])
            if st.form_submit_button("Save train changes"):
                _action(lambda: (update_train(selected["id"], name=name, category=category,
                    source_station_id=station_map[source], destination_station_id=station_map[destination],
                    status=status, priority=priority, delay_minutes=delay, speed_kmph=speed,
                    is_emergency=emergency), detect_conflicts(), refresh_environment_alerts()),
                    "Train updated; related alerts refreshed.")
        with st.form("delete_train_form"):
            confirm_delete = st.checkbox(f"Confirm deletion of train {selected['number']} and its attached demo records")
            if st.form_submit_button("Delete selected train"):
                if confirm_delete:
                    _action(lambda: (delete_train(selected["id"]), detect_conflicts(), refresh_environment_alerts()),
                        "Train and attached schedules removed; related alerts refreshed.")
                else:
                    st.warning("Check the confirmation box before deleting.")
    with st.expander("Add a train"):
        with st.form("create_train_form"):
            number = st.text_input("Train number")
            name = st.text_input("New train name")
            c1,c2,c3 = st.columns(3)
            categories = sorted({"Emergency", "Superfast", "Express", "Passenger", "Freight"} |
                {str(train["category"]) for train in trains if train.get("category")})
            category = c1.selectbox("New train category", categories)
            source = c2.selectbox("New train source", list(station_map))
            destination = c3.selectbox("New train destination", list(station_map), index=1 if len(station_map)>1 else 0)
            priority = st.selectbox("Initial priority (1 highest)", [1,2,3,4,5], index=2)
            emergency = st.checkbox("Flag as emergency")
            if st.form_submit_button("Create simulated train"):
                _action(lambda: create_train(number=number,name=name,category=category,
                    source_station_id=station_map[source], destination_station_id=station_map[destination],
                    priority=priority,is_emergency=emergency), "Train added to SQLite.")
    reservations = [r for r in list_section_reservations() if r["train_id"] == selected["id"]]
    if reservations:
        st.dataframe(pd.DataFrame(reservations).drop(columns=["train_id"], errors="ignore"), hide_index=True, use_container_width=True)
        planned = [r for r in reservations if r["status"] == "planned"]
        active = [r for r in reservations if r["status"] == "in_section"]
        c1, c2 = st.columns(2)
        if planned and c1.button("Record simulated section entry"):
            _action(lambda: record_section_entry(planned[0]["id"]), "Simulated entry event recorded.")
        if active and c2.button("Record simulated section exit"):
            _action(lambda: record_section_exit(active[0]["id"]), "Simulated exit event recorded.")
    st.caption("Movement buttons record simulated events only; they are not connected to signalling.")


def _render_section_traffic():
    st.subheader("Declared capacity and reservation load")
    loads = section_loads()
    st.dataframe(pd.DataFrame(loads).rename(columns={"code": "Section", "from_station": "From", "to_station": "To",
        "distance_km": "Distance km", "capacity": "Capacity", "tracks": "Tracks", "headway_minutes": "Headway min",
        "direction": "Direction", "is_available": "Available", "reserved_trains": "Peak concurrent reservations",
        "reservation_count": "Total reservations", "load_ratio": "Peak / capacity",
        "train_numbers": "Trains", "bottleneck": "At declared capacity"}), hide_index=True, use_container_width=True)
    st.subheader("Section reservation requests")
    stations, sections, trains = list_stations(), list_sections(), list_trains()
    reservations = list_section_reservations()
    st.dataframe(pd.DataFrame(reservations), hide_index=True, use_container_width=True)
    current_sections = list_sections()
    if current_sections:
        with st.expander("Update section capacity and availability"):
            section_map = {f"{s['code']} · {s['from_station']} → {s['to_station']}":s for s in current_sections}
            with st.form("section_update_form"):
                selection = st.selectbox("Section to update", list(section_map))
                current = section_map[selection]
                c1,c2,c3,c4 = st.columns(4)
                capacity = c1.number_input("Declared capacity", min_value=1, value=int(current["capacity"]))
                tracks = c2.number_input("Physical track count", min_value=1, value=int(current["tracks"]))
                headway = c3.number_input("Minimum headway min", min_value=1, value=int(current["headway_minutes"]))
                available = c4.checkbox("Available", value=current["is_available"])
                if st.form_submit_button("Save section settings"):
                    _action(lambda: update_section(current["id"],capacity=capacity,tracks=tracks,
                        headway_minutes=headway,is_available=available),
                        "Section settings updated. Re-run conflict and route checks.")
    with st.form("section_reservation_form"):
        train_labels = {f"{t['number']} · {t['name']}": t for t in trains}
        section_labels = {f"{s['code']} · {s['from_station']} → {s['to_station']}": s for s in sections if s["is_available"]}
        train_label = st.selectbox("Train requesting section", list(train_labels))
        section_label = st.selectbox("Available section", list(section_labels))
        c1, c2, c3 = st.columns(3)
        entry = c1.datetime_input("Entry time", value=datetime.now().replace(second=0,microsecond=0))
        exit_time = c2.datetime_input("Exit time", value=(datetime.now()+timedelta(minutes=15)).replace(second=0,microsecond=0))
        track_number = c3.number_input("Physical track number", min_value=1,
            max_value=max(1,section_labels[section_label]["tracks"]), value=1)
        direction = st.selectbox("Direction", ["forward", "reverse"])
        submit = st.form_submit_button("Record simulated request")
        if submit:
            chosen_train, chosen_section = train_labels[train_label], section_labels[section_label]
            reservation_id = _action(lambda: create_section_reservation(train_id=chosen_train["id"],
                section_id=chosen_section["id"], entry_time=entry, exit_time=exit_time,
                direction=direction,track_number=track_number),
                "Section request saved. Re-run conflict detection to check it.")
            if reservation_id:
                detect_conflicts()
    st.divider()
    with st.expander("Create station or section"):
        station_tab, section_tab = st.tabs(["Add station", "Add section"])
        with station_tab:
            with st.form("station_form"):
                code = st.text_input("Station code", max_chars=12)
                name = st.text_input("Station name")
                c1, c2, c3 = st.columns(3)
                latitude = c1.number_input("Latitude", min_value=-90.0, max_value=90.0, value=20.0)
                longitude = c2.number_input("Longitude", min_value=-180.0, max_value=180.0, value=73.0)
                platform_count = c3.number_input("Initial platforms", min_value=1, max_value=30, value=2)
                if st.form_submit_button("Create station"):
                    _action(lambda: create_station(code=code, name=name, latitude=latitude,
                        longitude=longitude, platform_count=platform_count), "Station and starter platforms created.")
        with section_tab:
            station_map = {f"{s['code']} · {s['name']}": s["id"] for s in stations}
            with st.form("section_form"):
                code = st.text_input("Section code")
                c1, c2 = st.columns(2)
                source = c1.selectbox("From", list(station_map))
                destination = c2.selectbox("To", list(station_map), index=1 if len(station_map)>1 else 0)
                c3, c4, c5, c6 = st.columns(4)
                distance = c3.number_input("Distance km", min_value=.1, value=10.0)
                capacity = c4.number_input("Declared capacity", min_value=1, value=1)
                tracks = c5.number_input("Track count", min_value=1, value=1)
                headway = c6.number_input("Minimum headway min", min_value=1, value=5)
                direction = st.selectbox("Allowed direction", ["bidirectional", "forward", "reverse"])
                if st.form_submit_button("Create section"):
                    _action(lambda: create_section(code=code, from_station_id=station_map[source],
                        to_station_id=station_map[destination], distance_km=distance, capacity=capacity,
                        tracks=tracks, direction=direction, headway_minutes=headway), "Section created.")


def _render_map():
    stations, loads = list_stations(), section_loads()
    if not stations:
        st.info("Add stations before viewing the map.")
        return
    by_id = {s["id"]: s for s in stations}
    center = [sum(s["latitude"] for s in stations)/len(stations), sum(s["longitude"] for s in stations)/len(stations)]
    map_view = folium.Map(location=center, zoom_start=6, tiles="OpenStreetMap")
    for section in loads:
        a, b = by_id[section["from_station_id"]], by_id[section["to_station_id"]]
        color = "red" if section["bottleneck"] else "green"
        folium.PolyLine([(a["latitude"],a["longitude"]),(b["latitude"],b["longitude"])],
            color=color, weight=5, tooltip=f"{section['code']} · {section['reserved_trains']}/{section['capacity']} reservations · {section['direction']}").add_to(map_view)
    for station in stations:
        folium.Marker((station["latitude"],station["longitude"]),
            tooltip=f"{station['code']} · {station['name']}", popup=station["name"],
            icon=folium.Icon(color="blue", icon="train", prefix="fa")).add_to(map_view)
    train_colors = {t["number"]:("orange" if t["status"]=="delayed" else "darkgreen") for t in list_trains()}
    for position in list_train_positions():
        folium.CircleMarker((position["latitude"],position["longitude"]),radius=7,
            color=train_colors.get(position["train"],"orange"),fill=True,fill_opacity=.9,
            tooltip=f"Train {position['train']} · {position['section'] or 'station'} · {position['speed_kmph']} km/h · simulated").add_to(map_view)
    map_state = st_folium(map_view, use_container_width=True, height=560, key="railway-map")
    section_options = {f"{s['code']} · {s['from_station']} → {s['to_station']}": s for s in loads}
    selected_section = st.selectbox("Inspect a section", list(section_options), key="map-section-inspect")
    inspected = section_options[selected_section]
    st.write({"Section": inspected["code"], "Capacity": inspected["capacity"],
        "Tracks": inspected["tracks"], "Headway (minutes)": inspected["headway_minutes"],
        "Direction": inspected["direction"], "Available": inspected["is_available"],
        "Reserved trains": inspected["train_numbers"] or "None"})
    clicked = map_state.get("last_object_clicked") if map_state else None
    if clicked:
        nearest = min(stations, key=lambda s: (s["latitude"]-clicked["lat"])**2+(s["longitude"]-clicked["lng"])**2)
        st.info(f"Selected station: {nearest['name']} ({nearest['code']}) · {nearest['latitude']:.3f}, {nearest['longitude']:.3f}")
    st.caption("Map uses the stations, coordinates, sections, and train positions in the active dataset. Red means overlapping reservations reach declared capacity; green means the recorded peak stays below it. Map lines do not imply track interchangeability.")


def _render_platforms():
    platforms, schedules = list_platforms(), list_schedules()
    st.subheader("Platform inventory")
    st.dataframe(pd.DataFrame(platforms), hide_index=True, use_container_width=True)
    station_map = {f"{s['code']} · {s['name']}": s["id"] for s in list_stations()}
    with st.expander("Add platform"):
        with st.form("platform_add"):
            station = st.selectbox("Station", list(station_map))
            number = st.number_input("Platform number", min_value=1, value=4)
            if st.form_submit_button("Add platform"):
                _action(lambda: create_platform(station_map[station], number), "Platform added.")
    with st.expander("Change platform status"):
        labels = {f"{p['station_code']} · Platform {p['number']}": p for p in platforms}
        with st.form("platform_status"):
            selection = st.selectbox("Platform", list(labels))
            status = st.selectbox("Status", ["available", "maintenance", "closed"])
            if st.form_submit_button("Update status"):
                _action(lambda: update_platform_status(labels[selection]["id"], status), "Platform status updated.")
    st.subheader("Schedule platform assignment")
    if schedules:
        schedule_labels = {f"{s['train']} · {s['station']} · {s['arrival']}": s for s in schedules}
        with st.form("platform_assign"):
            schedule_label = st.selectbox("Train schedule", list(schedule_labels))
            selected_schedule = schedule_labels[schedule_label]
            choices = [p for p in platforms if p["station"] == selected_schedule["station"] and p["status"] == "available"]
            platform_labels = {f"Platform {p['number']} · {p['station_code']}": p["id"] for p in choices}
            chosen = st.selectbox("Alternative platform", list(platform_labels) or ["No platform available"])
            arrival = st.datetime_input("Scheduled arrival", value=selected_schedule["arrival"] or datetime.now())
            departure = st.datetime_input("Scheduled departure", value=selected_schedule["departure"] or (datetime.now()+timedelta(minutes=10)))
            if st.form_submit_button("Save schedule and platform"):
                if platform_labels:
                    _action(lambda: update_schedule(selected_schedule["id"], arrival=arrival, departure=departure,
                        platform_id=platform_labels[chosen], change_platform=True), "Schedule and platform assignment saved.")
        platform_headway = st.number_input("Minimum platform headway for the plan (minutes)",
            min_value=0, value=5, key="optimizer-platform-headway")
        if st.button("Calculate OR-Tools platform plan"):
            result = _action(lambda: optimize_platform_schedule(headway_minutes=platform_headway),
                "Constraint plan calculated; it has not been applied.")
            if result:
                st.session_state["platform_plan"] = result
                with SessionLocal.begin() as session:
                    session.add(OptimizationResult(algorithm="OR-Tools CP-SAT",
                        objective_value=sum(1 for item in result.get("assignments",[]) if item.get("platform_id")),
                        recommendations={"feasible":result["feasible"],"status":result["status"],"assignments":result["assignments"]}))
        plan = st.session_state.get("platform_plan")
        if plan:
            st.write(f"Solver status: {plan['status']} · Feasible: {plan['feasible']}")
            st.dataframe(pd.DataFrame(plan["assignments"]), hide_index=True, use_container_width=True)
            st.caption("This what-if assignment is advisory. Use the assignment form above to apply an individual reviewed change.")


def _render_conflicts():
    c1, c2 = st.columns(2)
    headway = c1.number_input("Configurable platform headway (minutes)", min_value=0, value=5)
    if c2.button("Run conflict detection", type="primary"):
        _action(lambda: (detect_conflicts(headway_minutes=headway), refresh_environment_alerts()), "Conflict scan complete; unresolved duplicate alerts are updated in place.")
    conflicts = list_conflicts(unresolved_only=False)
    if conflicts:
        st.dataframe(pd.DataFrame(conflicts), hide_index=True, use_container_width=True)
        open_rows = [row for row in conflicts if not row["resolved"]]
        if open_rows:
            st.subheader("Record a controller decision")
            labels = {f"#{row['id']} · {row['severity']} · {row['resource']} · trains {row['trains']}": row for row in open_rows}
            with st.form("conflict_decision"):
                selection = st.selectbox("Recommendation", list(labels))
                decision = st.radio("Decision", ["accepted", "rejected", "override"], horizontal=True)
                notes = st.text_area("Controller notes")
                if st.form_submit_button("Save decision"):
                    row = labels[selection]
                    _action(lambda: _write_decision("conflict", {"conflict_id": row["id"],
                        "recommendation": row["recommendation"], "resource": row["resource"]}, decision, notes),
                        "Controller decision audited. The recommendation was not applied automatically.")
            conflict_ids = {f"#{row['id']} · {row['resource']} · {row['type']}": row["id"] for row in open_rows}
            close_key = st.selectbox("Resolve reviewed conflict", list(conflict_ids))
            if st.button("Mark conflict resolved"):
                _action(lambda: resolve_conflict(conflict_ids[close_key]), "Conflict marked resolved.")
    else:
        st.info("No conflict records yet. Run the conflict detector to analyze current reservations.")
    st.caption("The detector uses explicitly declared platform windows, section capacity, recorded direction, and configurable headway. It does not authorize routes or movements.")


def _render_congestion():
    dataset_state = get_active_dataset_state(include_training=True)
    model_bundle = None
    if dataset_state and dataset_state.get("training_data"):
        training_json = json.dumps(dataset_state["training_data"], sort_keys=True, separators=(",", ":"), allow_nan=False)
        model_bundle = _fit_uploaded_dataset_model(training_json)
        st.success(f"Using the labeled training CSV from the active dataset: {dataset_state['dataset_name']}.")
        metrics = model_bundle[2]
        st.caption(metrics["data_note"])
        st.subheader("Holdout model evaluation")
        cols = st.columns(4)
        cols[0].metric("Accuracy", f"{metrics['accuracy']:.1%}")
        cols[1].metric("ROC AUC", f"{metrics['roc_auc']:.3f}")
        cols[2].metric("Delay MAE", f"{metrics['delay_mae_minutes']:.1f} min")
        cols[3].metric("Test rows", metrics["test_rows"])
    elif dataset_state:
        st.info(f"Congestion is calculated from the active dataset ({dataset_state['dataset_name']}) using its reservation, schedule, train-delay, section-capacity, and weather records. This transparent estimate has no trained-model accuracy score.")
    else:
        model_bundle = train_and_evaluate()
        metrics = model_bundle[2]
        st.warning("Demonstration ML only: no uploaded operational dataset is active, so this baseline uses generated sample data.")
        st.caption(metrics["data_note"])
        st.subheader("Holdout model evaluation")
        cols = st.columns(4)
        cols[0].metric("Accuracy", f"{metrics['accuracy']:.1%}")
        cols[1].metric("ROC AUC", f"{metrics['roc_auc']:.3f}")
        cols[2].metric("Delay MAE", f"{metrics['delay_mae_minutes']:.1f} min")
        cols[3].metric("Test rows", metrics["test_rows"])

    loads, sections = section_loads(), list_sections()
    schedules = list_schedules()
    records = weather_records()
    reservation_counts = {row["id"]: row["reserved_trains"] for row in loads}
    schedule_hours = [item["arrival"].hour for item in schedules if item.get("arrival")]
    default_hour = max(set(schedule_hours), key=schedule_hours.count) if schedule_hours else datetime.now().hour
    hour = st.slider("Schedule hour to analyze", 0, 23, int(default_hour))
    extra_weather = st.slider("Additional scenario weather buffer (minutes)", 0, 30, 0)

    latest_weather = {}
    for record in records:
        latest_weather.setdefault(record["station_id"], record)
    arrival_counts, departure_counts = {}, {}
    for schedule in schedules:
        station_id = schedule.get("station_id")
        if not station_id:
            continue
        if schedule.get("arrival") and schedule["arrival"].hour == hour:
            arrival_counts[station_id] = arrival_counts.get(station_id, 0) + 1
        if schedule.get("departure") and schedule["departure"].hour == hour:
            departure_counts[station_id] = departure_counts.get(station_id, 0) + 1

    section_train_stats = {}
    with SessionLocal() as session:
        rows = session.execute(select(SectionReservation.section_id, func.avg(Train.priority),
            func.avg(Train.delay_minutes)).join(Train, SectionReservation.train_id == Train.id)
            .where(SectionReservation.status.not_in(["cancelled", "completed"]))
            .group_by(SectionReservation.section_id)).all()
        section_train_stats = {section_id: {"priority": float(priority or 3), "delay": float(delay or 0)}
            for section_id, priority, delay in rows}

    rows = []
    for sec in sections:
        stats = section_train_stats.get(sec["id"], {"priority": 3.0, "delay": 0.0})
        from_weather = latest_weather.get(sec["from_station_id"], {})
        to_weather = latest_weather.get(sec["to_station_id"], {})
        weather_buffer = max(float(from_weather.get("impact_buffer_minutes", 0) or 0),
            float(to_weather.get("impact_buffer_minutes", 0) or 0)) + extra_weather
        arrivals = arrival_counts.get(sec["from_station_id"], 0)
        departures = departure_counts.get(sec["to_station_id"], 0)
        features = {"trains_in_section": reservation_counts.get(sec["id"], 0),
            "arrivals_per_hour": arrivals, "departures_per_hour": departures,
            "historical_delay_minutes": stats["delay"], "capacity": sec["capacity"],
            "hour_of_day": hour, "priority_mean": stats["priority"],
            "weather_impact": weather_buffer}
        if model_bundle:
            prediction = predict_congestion(features, model_bundle=model_bundle)
            probability = prediction["probability"]
            expected_delay = prediction["expected_delay_minutes"]
            label = prediction["label"]
        else:
            prediction = predict_congestion_from_operational_data(features)
            probability = prediction["probability"]
            expected_delay = prediction["expected_delay_minutes"]
            label = prediction["label"]
        rows.append({"Section": sec["code"], "From": sec["from_station"], "To": sec["to_station"],
            "Reservations": features["trains_in_section"], "Capacity": sec["capacity"],
            "Arrivals this hour": arrivals, "Departures this hour": departures,
            "Weather buffer (min)": round(weather_buffer, 1), "Congestion": label,
            "Probability": round(probability, 3), "Expected delay (min)": round(expected_delay, 1)})

    if rows:
        st.dataframe(pd.DataFrame(rows).sort_values("Probability", ascending=False), hide_index=True, use_container_width=True)
    if st.button("Create alerts for high congestion probability"):
        high = [row for row in rows if row["Probability"] >= 0.65]
        model_note = (metrics["data_note"] if model_bundle else
            "Rules-based estimate calculated from the active dataset's operational records; not a trained or validated prediction.")
        for row in high:
            notify_once(dedupe_key=f"congestion:{row['Section']}", severity="high" if row["Probability"] >= .8 else "medium",
                category="congestion_prediction", message=f"Section {row['Section']} has estimated congestion probability {row['Probability']:.0%}.",
                details={"suggested_action":"Review section occupancy and controller-approved sequence.", "model_note":model_note})
        st.success(f"Created or refreshed {len(high)} congestion alerts. No duplicate unresolved alerts were added.")
    st.caption("The active dataset supplies reservation load, section capacity, scheduled endpoint activity, recorded train delay and priority, and latest station weather. The uploaded training CSV is used when one is included.")


def _render_routes():
    stations = list_stations()
    if len(stations) < 2:
        st.info("Create at least two stations first.")
        return
    station_map = {f"{s['code']} · {s['name']}": s for s in stations}
    labels = list(station_map)
    with st.form("route_form"):
        c1, c2, c3 = st.columns(3)
        source_label = c1.selectbox("Origin", labels)
        destination_label = c2.selectbox("Destination", labels, index=1)
        priority = c3.selectbox("Train priority (1 highest)", [1,2,3,4,5], index=2)
        algorithm = st.selectbox("Algorithm", ["Dijkstra", "Ant Colony Optimization"])
        submitted = st.form_submit_button("Find feasible route")
    if submitted:
        source, destination = station_map[source_label], station_map[destination_label]
        if source["id"] == destination["id"]:
            st.error("Choose different origin and destination stations.")
        else:
            result = _action(lambda: route_recommendation(source["id"], destination["id"],
                train_priority=priority, algorithm=algorithm), "Route recommendation calculated.")
            if result:
                st.session_state["last_route"] = result
                with SessionLocal.begin() as session:
                    session.add(OptimizationResult(algorithm=result["algorithm"],
                        objective_value=result["cost"] or 0,
                        recommendations={"source": source_label, "destination": destination_label,
                            "feasible": result["feasible"], "sections": result["sections"], "reason": result["reason"]}))
    result = st.session_state.get("last_route")
    if result:
        if result["feasible"]:
            st.metric("Route weight (distance + operational penalties)", result["cost"])
            st.dataframe(pd.DataFrame(result["sections"])[["code", "from_station", "to_station", "distance_km", "direction", "capacity", "weight"]], hide_index=True, use_container_width=True)
            st.info(result["human_review"])
            if st.button("Log route recommendation as accepted"):
                _action(lambda: _write_decision("route", {"algorithm": result["algorithm"], "sections": result["sections"]}, "accepted"), "Decision saved. No timetable or movement was changed.")
        else:
            st.warning(result["reason"])
    st.caption("Closed sections are excluded, section direction is respected, and declared reservation load adds a penalty. A recommendation is not operational authorization.")


def _render_priority():
    trains = list_trains()
    ranked = rank_trains(trains)
    st.dataframe(pd.DataFrame(ranked)[["rank", "number", "name", "category", "is_emergency", "delay_minutes", "score", "reason"]],
        hide_index=True, use_container_width=True)
    st.info("Priority ranking is advisory. It never overrides capacity, headway, safety, or mandatory policies.")
    if trains:
        options = {f"{t['number']} · {t['name']}": t for t in trains}
        with st.form("priority_form"):
            label = st.selectbox("Train to update", list(options))
            priority = st.selectbox("Manual priority rank", [1,2,3,4,5], index=min(4, options[label]["priority"]-1))
            emergency = st.checkbox("Mark as emergency (use only for valid simulated scenario)", value=options[label]["is_emergency"])
            if st.form_submit_button("Save priority"):
                train = options[label]
                _action(lambda: update_train(train["id"], priority=priority, is_emergency=emergency), "Train priority updated.")
                _write_decision("priority_override", {"train": train["number"], "priority": priority, "emergency": emergency}, "override")


def _render_weather():
    records = weather_records()
    if records:
        st.dataframe(pd.DataFrame(records)[["station", "code", "condition", "visibility_km", "rainfall_mm", "impact_buffer_minutes", "recorded_at"]], hide_index=True, use_container_width=True)
    station_map = {f"{s['code']} · {s['name']}": s["id"] for s in list_stations()}
    with st.form("weather_form"):
        station = st.selectbox("Station", list(station_map))
        conditions = sorted({"clear", "cloudy", "rain", "fog", "storm"} |
            {str(record["condition"]) for record in records if record.get("condition")})
        condition = st.selectbox("Simulated condition", conditions)
        c1, c2 = st.columns(2)
        visibility = c1.number_input("Visibility km", min_value=0.0, value=10.0)
        rainfall = c2.number_input("Rainfall mm", min_value=0.0, value=0.0)
        if st.form_submit_button("Record simulated weather"):
            impact = weather_impact(condition, visibility, rainfall)
            _action(lambda: update_weather(station_map[station], condition=condition,
                visibility_km=visibility, rainfall_mm=rainfall, buffer_minutes=impact["buffer_minutes"]),
                f"Weather saved. Advisory buffer: {impact['buffer_minutes']} minutes.")
            refresh_environment_alerts()
    st.warning("Weather buffers are decision support only. Follow authorized local operating rules; no speed instruction is generated.")


def _render_dwell():
    rows = dwell_metrics()
    st.subheader("Station dwell summaries")
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    schedules = list_schedules()
    if schedules:
        choices = {f"{s['train']} · {s['station']} · {s['arrival']}": s for s in schedules}
        with st.form("dwell_form"):
            label = st.selectbox("Schedule stop", list(choices))
            current_dwell = int(choices[label]["dwell_minutes"])
            dwell = st.number_input("Proposed dwell minutes", min_value=0, value=current_dwell)
            if st.form_submit_button("Apply dwell change"):
                _action(lambda: change_schedule_dwell(choices[label]["id"], dwell), "Dwell schedule updated.")
                _write_decision("dwell_update", {"schedule_id": choices[label]["id"], "dwell_minutes": dwell}, "accepted")
    st.caption("Dwell changes update the simulated timetable and are auditable. Verify platform and section conflicts after editing.")


def _render_simulation():
    st.warning("What-if changes stay in memory until you save a simulation record. They do not modify the timetable or section reservations.")
    schedules = what_if_data()
    if not schedules:
        st.info("No schedules are available to simulate.")
        return
    options = {f"{s['train']} · {s['arrival']} · schedule {s['id']}": s for s in schedules}
    platforms = list_platforms()
    with st.form("simulation_form"):
        label = st.selectbox("Train stop to change", list(options))
        row = options[label]
        delay = st.slider("Additional train delay minutes", 0, 120, 15)
        simulated_arrival = st.datetime_input("Scenario arrival time", value=row["arrival"] or datetime.now())
        simulated_departure = st.datetime_input("Scenario departure time", value=row["departure"] or (datetime.now()+timedelta(minutes=10)))
        priority = st.selectbox("Scenario train priority (1 highest)", [1,2,3,4,5],
            index=min(4,max(0,row["priority"]-1)))
        station_platforms = [p for p in platforms if p["station_id"] == row["station_id"] and p["status"] == "available"]
        platform_options = {f"Keep current (platform {row['platform_id']})": row["platform_id"]}
        platform_options.update({f"{p['station_code']} · platform {p['number']}": p["id"] for p in station_platforms})
        platform_label = st.selectbox("Platform", list(platform_options))
        latest_weather = {}
        for record in weather_records():
            latest_weather.setdefault(record["station_id"], record)
        recorded_weather_buffer = int(latest_weather.get(row["station_id"], {}).get("impact_buffer_minutes", 0) or 0)
        extra_weather_buffer = st.slider("Additional scenario weather buffer (minutes)", 0, 30, 0)
        weather_buffer = recorded_weather_buffer + extra_weather_buffer
        st.caption(f"Recorded weather at {row['station']}: {recorded_weather_buffer} minute advisory buffer; scenario total: {weather_buffer} minutes.")
        disabled = st.multiselect("Sections assumed unavailable", [s["code"] for s in list_sections()])
        section_rows = list_sections()
        selected_section = st.selectbox("Section to congest", ["No extra congestion"]+[s["code"] for s in section_rows])
        extra_load = st.slider("Additional simulated trains requesting this section", 0, 4, 0)
        if st.form_submit_button("Run what-if simulation", type="primary"):
            if simulated_departure <= simulated_arrival:
                st.session_state.pop("simulation_result", None)
                st.error("Scenario departure must be after scenario arrival.")
            else:
                disabled_ids = [s["id"] for s in list_sections() if s["code"] in disabled]
                added_load = {s["id"]:{"count":extra_load,"capacity":s["capacity"],"code":s["code"]}
                    for s in section_rows if s["code"]==selected_section and extra_load>0}
                result = simulate_schedule(schedules, delay_by_train={row["train_id"]: delay},
                    arrival_by_schedule={row["id"]: simulated_arrival},
                    departure_by_schedule={row["id"]: simulated_departure},
                    priority_by_train={row["train_id"]: priority},
                    platform_by_schedule={row["id"]: platform_options[platform_label]},
                    disabled_section_ids=disabled_ids, weather_buffer_minutes=weather_buffer,
                    section_reservations=what_if_section_reservations(), added_section_load=added_load)
                st.session_state["simulation_result"] = result
                st.session_state["simulation_schedule_id"] = row["id"]
                st.session_state["simulation_train_id"] = row["train_id"]
                st.session_state["simulation_name"] = f"What-if train {row['train']}"
    result = st.session_state.get("simulation_result")
    if result:
        st.subheader("Original versus simulated scenario")
        scenario_id = st.session_state.get("simulation_schedule_id")
        original = next((item for item in schedules if item["id"] == scenario_id), None)
        simulated = next((item for item in result["schedule_preview"] if item["id"] == scenario_id), None)
        if original and simulated:
            st.dataframe(pd.DataFrame([
                {"Field":"Arrival", "Original":original["arrival"], "Scenario":simulated["arrival"]},
                {"Field":"Departure", "Original":original["departure"], "Scenario":simulated["departure"]},
                {"Field":"Platform ID", "Original":original["platform_id"], "Scenario":simulated["platform_id"]},
                {"Field":"Priority", "Original":original["priority"], "Scenario":simulated["priority"]},
            ]), hide_index=True, use_container_width=True)
        c1,c2,c3,c4 = st.columns(4)
        c1.metric("Predicted total delay", f"{result['predicted_total_delay_minutes']} min", delta=f"{result['delay_change_minutes']} min")
        c2.metric("Platform conflicts", result["predicted_platform_conflicts"], delta=result["predicted_platform_conflicts"]-result["original_platform_conflicts"])
        c3.metric("Estimated throughput", result["throughput_trains_per_hour"], help="Simple scenario estimate, not an operational capacity commitment.")
        c4.metric("Platform utilization measures", len(result["platform_utilization_percent"]))
        st.metric("Sections over declared capacity", result["predicted_section_capacity_conflicts"],
            delta=result["predicted_section_capacity_conflicts"]-result["original_section_capacity_conflicts"])
        if result["section_occupancy"]:
            st.dataframe(pd.DataFrame(result["section_occupancy"]), hide_index=True, use_container_width=True)
        st.dataframe(pd.DataFrame([{"Platform ID":k,"Estimated utilization %":v} for k,v in result["platform_utilization_percent"].items()]), hide_index=True)
        scenario_trains = list_trains()
        for train in scenario_trains:
            if train["id"] == st.session_state.get("simulation_train_id") and simulated:
                train["priority"] = simulated["priority"]
        scenario_ranking = rank_trains(scenario_trains)
        st.subheader("Advisory train priority order in this scenario")
        st.dataframe(pd.DataFrame(scenario_ranking)[["rank", "number", "category", "is_emergency", "priority", "score", "reason"]],
            hide_index=True, use_container_width=True)
        st.write("Sections marked unavailable:", ", ".join(result["unavailable_sections"]) or "None")
        if st.button("Save this simulation run"):
            import json
            payload = json.loads(json.dumps(result, default=lambda value: value.isoformat() if hasattr(value,"isoformat") else str(value)))
            with SessionLocal.begin() as session:
                session.add(SimulationRun(name=st.session_state.get("simulation_name", "What-if simulation"),
                    input_changes={"scenario": st.session_state.get("simulation_name")}, results=payload))
            st.success("Scenario saved. Actual schedules were not changed.")


def _render_notifications():
    c1,c2 = st.columns(2)
    if c1.button("Refresh notifications"):
        _action(lambda: (detect_conflicts(), refresh_environment_alerts()), "Current alerts refreshed.")
    include = c2.toggle("Show resolved", value=False)
    notifications = list_notifications(include_resolved=include)
    if not notifications:
        st.success("No unresolved notifications.")
        return
    st.dataframe(pd.DataFrame(notifications), hide_index=True, use_container_width=True)
    unresolved = [item for item in notifications if not item["resolved"]]
    if unresolved:
        choices = {f"#{n['id']} · {n['severity']} · {n['category']} · {n['message'][:80]}":n["id"] for n in unresolved}
        selected = st.selectbox("Resolve notification", list(choices))
        if st.button("Mark notification resolved"):
            _action(lambda: resolve_notification(choices[selected]), "Notification resolved.")


def _render_reports():
    trains = list_trains()
    schedules = list_schedules()
    conflicts = list_conflicts(unresolved_only=False)
    decisions = []
    with SessionLocal() as session:
        decisions = [{"id":d.id,"type":d.recommendation_type,"decision":d.decision,
            "notes":d.notes,"created_at":d.created_at,"recommendation":d.recommendation}
            for d in session.scalars(select(OperatorDecision).order_by(OperatorDecision.created_at.desc())).all()]
        simulations = [{"id":r.id,"name":r.name,"created_at":r.created_at,"results":r.results}
            for r in session.scalars(select(SimulationRun).order_by(SimulationRun.created_at.desc())).all()]
        optimizations = [{"id":r.id,"algorithm":r.algorithm,"objective":r.objective_value,"created_at":r.created_at}
            for r in session.scalars(select(OptimizationResult).order_by(OptimizationResult.created_at.desc())).all()]
    st.subheader("Operational summary")
    st.json(dashboard_metrics())
    st.subheader("Station dwell")
    st.dataframe(pd.DataFrame(dwell_metrics()), hide_index=True, use_container_width=True)
    tabs = st.tabs(["Trains", "Schedules", "Conflicts", "Operator decisions", "Optimizations", "Simulations"])
    datasets = [trains,schedules,conflicts,decisions,optimizations,simulations]
    names = ["trains.csv","schedules.csv","conflicts.csv","operator_decisions.csv","optimizations.csv","simulation_runs.csv"]
    for tab, data, filename in zip(tabs,datasets,names):
        with tab:
            frame = pd.DataFrame(data)
            if not frame.empty:
                st.dataframe(frame, hide_index=True, use_container_width=True)
                st.download_button(f"Download {filename}", frame.to_csv(index=False), file_name=filename, mime="text/csv", key=f"report-{filename}")
            else:
                st.info("No records yet.")


def _render_datasets():
    st.subheader("Active application data")
    active_state = get_active_dataset_state()
    if active_state:
        st.success(f"Active dataset: {active_state['dataset_name']} · imported {active_state['imported_at']:%Y-%m-%d %H:%M}")
        st.dataframe(pd.DataFrame([{"File":name,"Rows":rows} for name,rows in active_state["counts"].items()]),
            hide_index=True, width="stretch")
    else:
        st.info("The application is using its seeded sample railway network.")
    st.download_button("Download current application data (.zip)",
        data=dataset_bundle(export_current_dataset_frames()),
        file_name="railway_active_dataset.zip", mime="application/zip", type="primary")

    with st.expander("Download sample templates"):
        st.caption("Keep the filenames and column headers when preparing a full upload.")
        datasets = generate_sample_datasets()
        summary = pd.DataFrame([{"Dataset":name,"Rows":len(frame),"Columns":len(frame.columns)}
            for name,frame in datasets.items()])
        st.dataframe(summary, hide_index=True, width="stretch")
        c1,c2 = st.columns(2)
        c1.download_button("Download sample bundle (.zip)", data=dataset_bundle(datasets),
            file_name="railway_sample_datasets.zip", mime="application/zip")
        selected = st.selectbox("Preview a sample dataset", list(datasets))
        frame = datasets[selected]
        st.dataframe(frame.head(25), hide_index=True, width="stretch")
        c2.download_button("Download selected sample CSV", data=frame.to_csv(index=False),
            file_name=selected, mime="text/csv", key="dataset-csv-download")
        if st.button("Save sample CSVs into this project's data/sample_data folder"):
            try:
                saved_paths = save_sample_datasets()
                st.success(f"Saved {len(saved_paths)} sample CSV files to {saved_paths[0].parent}")
            except OSError:
                logger.exception("Unable to save sample dataset files")
                st.error("Could not write dataset files here. Use the download buttons to save them to your computer.")

    st.divider()
    st.subheader("Upload a full dataset bundle")
    st.write("Upload the ZIP downloaded from this page after replacing its CSV contents. The app validates the linked tables before applying the data.")
    st.warning("Applying a bundle replaces stations, sections, trains, schedules, reservations, and weather. It also clears old conflicts, alerts, optimization results, decisions, and simulation history. Hosted demo data are shared.")
    uploaded = st.file_uploader("Railway dataset ZIP", type=["zip"], key="dataset-bundle-upload")
    if uploaded is None:
        return
    payload = uploaded.getvalue()
    try:
        preview = preview_dataset_bundle(payload)
    except DatasetImportError as exc:
        st.error(str(exc))
        return
    st.success("Bundle is valid. Review the row counts, then confirm to apply it.")
    st.dataframe(pd.DataFrame([{"File":name,"Rows":rows} for name,rows in preview["counts"].items()]),
        hide_index=True, width="stretch")
    st.dataframe(preview["frames"]["trains.csv"].head(10), hide_index=True, width="stretch")
    if "synthetic_congestion_training.csv" not in preview["frames"]:
        st.info("No model-training CSV was included. Congestion will be estimated from the uploaded reservations, schedules, train delays, section capacities, and weather records.")
    confirmation_key = hashlib.sha256(payload).hexdigest()[:16]
    confirmed = st.checkbox("I understand this replaces the active application dataset.", key=f"confirm-dataset-replacement-{confirmation_key}")
    if st.button("Apply dataset to all pages", type="primary", disabled=not confirmed):
        try:
            result = import_dataset_bundle(payload, uploaded.name)
            try:
                detect_conflicts()
                refresh_environment_alerts()
                suffix = " Conflicts and alerts were recalculated."
            except Exception:
                logger.exception("Imported data, but derived conflict refresh failed")
                suffix = " Records were imported; use Conflict Detection to recalculate."
            for key in ("platform_plan","last_route","simulation_result"):
                st.session_state.pop(key, None)
            st.session_state["dataset_import_flash"] = (
                f"Imported {result['dataset_name']}: {result['counts'].get('trains.csv',0)} trains, "
                f"{result['counts'].get('stations.csv',0)} stations, and "
                f"{result['counts'].get('sections.csv',0)} sections.{suffix}"
            )
            st.rerun()
        except DatasetImportError as exc:
            st.error(str(exc))
        except Exception as exc:
            logger.exception("Dataset import failed")
            st.error(f"Import failed; the previous dataset was kept. Details: {exc}")

def _render_admin_summary():
    st.info("Local demo build: forms write to SQLite. Streamlit Community Cloud does not guarantee persistence of local files; use a managed database before relying on saved operational records.")


def full_main():
    pages = ["Overview", "Live Train Monitoring", "Railway Network Map", "Section Traffic Monitoring",
        "Platform Management", "Conflict Detection", "AI Congestion Prediction", "Optimal Route Recommendations",
        "Train Priority Management", "Weather Monitoring", "Dwell Time Analytics", "What-if Simulation",
        "Notification Center", "Reports and Analytics", "Datasets and Downloads"]
    st.sidebar.title("🚆 Rail Control")
    st.sidebar.caption("SIH25022 · Simulated decision-support environment")
    page = st.sidebar.radio("Control-room pages", pages)
    st.sidebar.divider()
    st.sidebar.markdown(
        '<div class="sidebar-notice"><strong>SIMULATION ONLY</strong><br>'
        'No signalling or real train movement control.</div>',
        unsafe_allow_html=True,
    )
    active_dataset = get_active_dataset_state()
    active_name = active_dataset["dataset_name"] if active_dataset else "Built-in sample network"
    st.sidebar.caption(f"Active dataset: {active_name}")
    st.sidebar.caption(f"SQLite file: {__import__('config.settings', fromlist=['PROJECT_ROOT']).PROJECT_ROOT / 'data' / 'railway.db'}")
    st.markdown(
        f'<div class="hero"><div class="hero-top"><span class="hero-kicker">RAILWAY OPERATIONS CENTER</span>'
        '<span class="hero-badge">SIMULATED DEMO</span></div>'
        f'<h1>{page}</h1><p>Traffic management · Decision support for a simulated network</p></div>',
        unsafe_allow_html=True,
    )
    dataset_flash = st.session_state.pop("dataset_import_flash", None)
    if dataset_flash:
        st.success(dataset_flash)
    dispatch = {
        "Overview": _render_overview, "Live Train Monitoring": _render_train_monitoring,
        "Railway Network Map": _render_map, "Section Traffic Monitoring": _render_section_traffic,
        "Platform Management": _render_platforms, "Conflict Detection": _render_conflicts,
        "AI Congestion Prediction": _render_congestion, "Optimal Route Recommendations": _render_routes,
        "Train Priority Management": _render_priority, "Weather Monitoring": _render_weather,
        "Dwell Time Analytics": _render_dwell, "What-if Simulation": _render_simulation,
        "Notification Center": _render_notifications, "Reports and Analytics": _render_reports,
        "Datasets and Downloads": _render_datasets}
    dispatch[page]()
    _render_admin_summary()


if __name__ == "__main__":
    full_main()
