"""Streamlit control-room dashboard for the simulated railway network."""
import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import func, select

from database.db import SessionLocal
from database.init_db import initialize_database
from database.models import Platform, RailwaySection, Schedule, Station, Train, WeatherRecord
from database.seed_data import seed_database


st.set_page_config(page_title="Railway Traffic Control", page_icon="🚆", layout="wide")
st.markdown("""
<style>
  .stApp { background: #f3f6fb; }
  [data-testid="stSidebar"] { background: #10233f; }
  [data-testid="stSidebar"] * { color: #f4f7fb; }
  .hero { background: linear-gradient(110deg,#10233f,#1767a5); color:white;
          padding:1.4rem 1.7rem; border-radius:14px; margin-bottom:1rem; }
  .hero h1 { margin:0; font-size:1.8rem; }
  .hero p { margin:.4rem 0 0 0; opacity:.86; }
  div[data-testid="stMetric"] { background:#fff; border:1px solid #e3eaf3;
      padding:14px 16px; border-radius:12px; }
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def prepare_database():
    """Create and seed a fresh local/cloud instance once per app process."""
    initialize_database()
    seed_database()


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


if __name__ == "__main__":
    main()
