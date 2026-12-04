"""Validate and atomically apply a complete uploaded railway dataset bundle."""
from io import BytesIO
from datetime import datetime
import json
from zipfile import BadZipFile, ZipFile

import numpy as np
import pandas as pd
from sqlalchemy import delete, select

from database.db import SessionLocal
from database.dataset_models import DatasetImportState
from database.models import (
    Conflict, Notification, OperatorDecision, OptimizationResult, Platform,
    RailwaySection, Schedule, SectionReservation, SimulationRun, Station, Train,
    TrainPosition, WeatherRecord,
)

REQUIRED_FILES = {
    "stations.csv", "sections.csv", "trains.csv", "schedules.csv",
    "section_reservations.csv", "weather_records.csv",
}
TRAINING_FILE = "synthetic_congestion_training.csv"
MAX_BUNDLE_BYTES = 30 * 1024 * 1024
MAX_CSV_BYTES = 15 * 1024 * 1024

COLUMNS = {
    "stations.csv": {"station_id","code","name","latitude","longitude","platform_count"},
    "sections.csv": {"section_id","code","from_station_id","to_station_id","distance_km",
        "capacity","tracks","headway_minutes","direction","is_available"},
    "trains.csv": {"train_id","number","name","category","source_station_id",
        "destination_station_id","status","priority","is_emergency","speed_kmph",
        "delay_minutes","simulated"},
    "schedules.csv": {"schedule_id","train_id","station_id","platform_number",
        "scheduled_arrival","scheduled_departure","dwell_minutes"},
    "section_reservations.csv": {"reservation_id","train_id","section_id","track_number",
        "entry_time","exit_time","direction","status"},
    "weather_records.csv": {"station_id","condition","visibility_km","rainfall_mm",
        "impact_buffer_minutes","recorded_at"},
}
from ai_models.congestion_model import FEATURES

class DatasetImportError(ValueError):
    """Raised when an uploaded bundle is incomplete or inconsistent."""


def _integer(frame, column, *, minimum=None):
    values = pd.to_numeric(frame[column], errors="coerce")
    if values.isna().any() or not np.isfinite(values.to_numpy(dtype=float)).all() or (values % 1 != 0).any():
        raise DatasetImportError(f"{column} must contain finite whole numbers.")
    values = values.astype(int)
    if minimum is not None and (values < minimum).any():
        raise DatasetImportError(f"{column} must be at least {minimum}.")
    frame[column] = values


def _number(frame, column, *, minimum=None, maximum=None):
    values = pd.to_numeric(frame[column], errors="coerce")
    if values.isna().any() or not np.isfinite(values.to_numpy(dtype=float)).all():
        raise DatasetImportError(f"{column} must contain finite numeric values.")
    if minimum is not None and (values < minimum).any():
        raise DatasetImportError(f"{column} must be at least {minimum}.")
    if maximum is not None and (values > maximum).any():
        raise DatasetImportError(f"{column} must not exceed {maximum}.")
    frame[column] = values.astype(float)


def _boolean(frame, column):
    truth = {"true": True, "1": True, "yes": True, "false": False, "0": False, "no": False}
    values = frame[column].map(lambda value: value if isinstance(value, bool) else truth.get(str(value).strip().lower()))
    if values.isna().any():
        raise DatasetImportError(f"{column} must use true/false, yes/no, or 1/0.")
    frame[column] = values.astype(bool)


def _datetimes(frame, columns):
    for column in columns:
        values = pd.to_datetime(frame[column], errors="coerce", utc=True)
        if values.isna().any():
            raise DatasetImportError(f"{column} contains an invalid date/time.")
        frame[column] = values.dt.tz_convert(None)


def _unique(frame, column, label):
    if frame[column].isna().any() or frame[column].astype(str).str.strip().eq("").any():
        raise DatasetImportError(f"{label} cannot be blank.")
    if frame[column].astype(str).duplicated().any():
        raise DatasetImportError(f"{label} values must be unique.")


def _read_bundle(payload):
    if not payload:
        raise DatasetImportError("Choose a ZIP file first.")
    if len(payload) > MAX_BUNDLE_BYTES:
        raise DatasetImportError("The ZIP is too large. The maximum upload size is 30 MB.")
    try:
        archive = ZipFile(BytesIO(payload))
    except BadZipFile as exc:
        raise DatasetImportError("Upload a valid ZIP containing the railway CSV files.") from exc
    known = REQUIRED_FILES | {TRAINING_FILE}
    contents = {}
    total_size = 0
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/").rsplit("/", 1)[-1].lower()
            if name not in known:
                continue
            if name in contents:
                raise DatasetImportError(f"The ZIP contains more than one file named {name}.")
            if info.file_size > MAX_CSV_BYTES:
                raise DatasetImportError(f"{name} is larger than the 15 MB per-file limit.")
            total_size += info.file_size
            contents[name] = archive.read(info)
    missing = sorted(REQUIRED_FILES - contents.keys())
    if missing:
        raise DatasetImportError("ZIP is missing required files: " + ", ".join(missing))
    if total_size > MAX_BUNDLE_BYTES:
        raise DatasetImportError("The uncompressed CSV files exceed the 30 MB limit.")
    frames = {}
    for name, raw in contents.items():
        try:
            frames[name] = pd.read_csv(BytesIO(raw), keep_default_na=False)
        except (ValueError, pd.errors.ParserError, UnicodeDecodeError) as exc:
            raise DatasetImportError(f"Could not read {name}: {exc}") from exc
    return _validate_frames(frames)


def _validate_frames(frames):
    for name, required in COLUMNS.items():
        frame = frames[name]
        missing = sorted(required - set(frame.columns))
        if missing:
            raise DatasetImportError(f"{name} is missing columns: " + ", ".join(missing))
        if name in {"stations.csv","sections.csv","trains.csv"} and frame.empty:
            raise DatasetImportError(f"{name} must contain at least one row.")
        if len(frame) > 100000:
            raise DatasetImportError(f"{name} has too many rows (maximum 100,000).")

    s, e, t = frames["stations.csv"], frames["sections.csv"], frames["trains.csv"]
    q, r, w = frames["schedules.csv"], frames["section_reservations.csv"], frames["weather_records.csv"]

    for frame,col,label in [
        (s,"station_id","station_id"),(e,"section_id","section_id"),
        (t,"train_id","train_id"),(q,"schedule_id","schedule_id"),
        (r,"reservation_id","reservation_id"),
    ]:
        _integer(frame,col,minimum=1); _unique(frame,col,label)
    for frame,col,label in [(s,"code","station code"),(e,"code","section code"),(t,"number","train number")]:
        frame[col]=frame[col].astype(str).str.strip()
        _unique(frame,col,label)
    for name,columns in [
        ("stations.csv",["name","code"]),("sections.csv",["code","direction"]),
        ("trains.csv",["name","category","status"]),("schedules.csv",[]),
        ("section_reservations.csv",["direction","status"]),("weather_records.csv",["condition"]),
    ]:
        for col in columns:
            if col in frames[name]:
                frames[name][col]=frames[name][col].astype(str).str.strip()
                if frames[name][col].eq("").any():
                    raise DatasetImportError(f"{name}: {col} cannot be blank.")

    for col in ["latitude","longitude"]:
        _number(s,col,minimum=-90 if col=="latitude" else -180,maximum=90 if col=="latitude" else 180)
    _integer(s,"platform_count",minimum=1)
    if (s["platform_count"] > 100).any() or s["platform_count"].sum() > 10000:
        raise DatasetImportError("stations.csv allows at most 100 platforms per station and 10,000 total.")
    _integer(e,"from_station_id",minimum=1); _integer(e,"to_station_id",minimum=1)
    _number(e,"distance_km",minimum=0)
    if (e["distance_km"] <= 0).any():
        raise DatasetImportError("sections.csv distance_km must be greater than zero.")
    for col in ["capacity","tracks","headway_minutes"]:
        _integer(e,col,minimum=1)
    if not set(e["direction"].str.lower()) <= {"both","bidirectional","two-way","forward","reverse"}:
        raise DatasetImportError("sections.csv direction must be both, bidirectional, forward, or reverse.")
    e["direction"]=e["direction"].str.lower(); _boolean(e,"is_available")

    for col in ["source_station_id","destination_station_id"]:
        _integer(t,col,minimum=1)
    for col in ["priority","delay_minutes"]:
        _integer(t,col,minimum=0)
    _number(t,"speed_kmph",minimum=0)
    t["status"] = t["status"].str.lower()
    if not set(t["status"]) <= {"scheduled", "running", "delayed", "completed", "cancelled"}:
        raise DatasetImportError("trains.csv status must be scheduled, running, delayed, completed, or cancelled.")
    _boolean(t,"is_emergency")
    if "simulated" not in t.columns: t["simulated"]=True
    else: _boolean(t,"simulated")
    if (t["priority"] < 1).any() or (t["priority"] > 5).any():
        raise DatasetImportError("trains.csv priority must be between 1 and 5.")

    for col in ["train_id","station_id","platform_number","dwell_minutes"]:
        _integer(q,col,minimum=1 if col!="dwell_minutes" else 0)
    _datetimes(q,["scheduled_arrival","scheduled_departure"])
    if (q["scheduled_departure"] <= q["scheduled_arrival"]).any():
        raise DatasetImportError("Every schedule departure must be later than its arrival.")
    for col in ["train_id","section_id","track_number"]:
        _integer(r,col,minimum=1)
    r["direction"] = r["direction"].str.lower()
    r["status"] = r["status"].str.lower()
    if not set(r["direction"]) <= {"forward", "reverse", "both", "bidirectional"}:
        raise DatasetImportError("section_reservations.csv direction must be forward, reverse, or both.")
    if not set(r["status"]) <= {"planned", "in_section", "completed", "cancelled"}:
        raise DatasetImportError("section_reservations.csv status must be planned, in_section, completed, or cancelled.")
    _datetimes(r,["entry_time","exit_time"])
    if (r["exit_time"] <= r["entry_time"]).any():
        raise DatasetImportError("Every reservation exit must be later than its entry.")
    _integer(w,"station_id",minimum=1); _number(w,"visibility_km",minimum=0)
    _number(w,"rainfall_mm",minimum=0); _integer(w,"impact_buffer_minutes",minimum=0)
    _datetimes(w,["recorded_at"])

    station_ids=set(s["station_id"]); train_ids=set(t["train_id"]); section_ids=set(e["section_id"])
    if not (set(e["from_station_id"]) | set(e["to_station_id"])) <= station_ids:
        raise DatasetImportError("sections.csv refers to a station_id that is not in stations.csv.")
    if (e["from_station_id"] == e["to_station_id"]).any():
        raise DatasetImportError("A railway section must connect two different stations.")
    if not (set(t["source_station_id"])|set(t["destination_station_id"])) <= station_ids:
        raise DatasetImportError("trains.csv refers to a station_id that is not in stations.csv.")
    if (t["source_station_id"] == t["destination_station_id"]).any():
        raise DatasetImportError("A train's source and destination must be different.")
    if not set(q["train_id"]) <= train_ids or not set(q["station_id"]) <= station_ids:
        raise DatasetImportError("schedules.csv refers to a missing train or station.")
    platform_counts=dict(zip(s["station_id"],s["platform_count"]))
    if any(row.platform_number > platform_counts[row.station_id] for row in q.itertuples()):
        raise DatasetImportError("A schedule platform_number exceeds that station's platform_count.")
    if not set(r["train_id"]) <= train_ids or not set(r["section_id"]) <= section_ids:
        raise DatasetImportError("section_reservations.csv refers to a missing train or section.")
    track_counts=dict(zip(e["section_id"],e["tracks"]))
    if any(row.track_number > track_counts[row.section_id] for row in r.itertuples()):
        raise DatasetImportError("A reservation track_number exceeds that section's track count.")
    if not set(w["station_id"]) <= station_ids:
        raise DatasetImportError("weather_records.csv refers to a station_id that is not in stations.csv.")

    if TRAINING_FILE in frames:
        m=frames[TRAINING_FILE]
        required=set(FEATURES)|{"congestion_label","expected_delay_minutes"}
        missing=sorted(required-set(m.columns))
        if missing: raise DatasetImportError(f"{TRAINING_FILE} is missing columns: "+", ".join(missing))
        if len(m)<20: raise DatasetImportError(f"{TRAINING_FILE} must have at least 20 rows.")
        for col in FEATURES+["expected_delay_minutes"]:
            _number(m,col,minimum=0)
        if (m["capacity"] < 1).any():
            raise DatasetImportError("Training capacity must be at least 1.")
        if ((m["priority_mean"] < 1) | (m["priority_mean"] > 5)).any():
            raise DatasetImportError("Training priority_mean must be between 1 and 5.")
        _integer(m,"congestion_label",minimum=0)
        if not set(m["congestion_label"]) <= {0,1}:
            raise DatasetImportError("congestion_label must contain only 0 or 1.")
        if min((m["congestion_label"]==0).sum(),(m["congestion_label"]==1).sum()) < 4:
            raise DatasetImportError("Training data must contain at least four rows for each congestion label.")
        if (m["hour_of_day"]>23).any():
            raise DatasetImportError("hour_of_day must be between 0 and 23.")
    return frames


def preview_dataset_bundle(payload):
    frames=_read_bundle(payload)
    return {"frames":frames,"counts":{name:len(frame) for name,frame in frames.items()}}


def import_dataset_bundle(payload, dataset_name="uploaded_bundle.zip"):
    frames=_read_bundle(payload)
    stations=frames["stations.csv"]; sections=frames["sections.csv"]
    trains=frames["trains.csv"]; schedules=frames["schedules.csv"]
    reservations=frames["section_reservations.csv"]; weather=frames["weather_records.csv"]
    counts={name:len(frame) for name,frame in frames.items()}
    training=frames.get(TRAINING_FILE)
    training_data=json.loads(training.to_json(orient="records")) if training is not None else None

    with SessionLocal.begin() as session:
        # Clear dependent and derived records first; one transaction protects the previous dataset.
        for model in (Conflict,Notification,OptimizationResult,OperatorDecision,SimulationRun,
                      TrainPosition,SectionReservation,Schedule,WeatherRecord,Platform,Train,
                      RailwaySection,Station,DatasetImportState):
            session.execute(delete(model))
        station_rows=stations.to_dict("records")
        for row in station_rows:
            session.add(Station(id=int(row["station_id"]),code=row["code"],name=row["name"],
                latitude=float(row["latitude"]),longitude=float(row["longitude"])))
        session.flush()
        platform_map={}
        next_platform_id=1
        for row in station_rows:
            for number in range(1,int(row["platform_count"])+1):
                platform=Platform(id=next_platform_id,station_id=int(row["station_id"]),number=number,status="available")
                session.add(platform); platform_map[(int(row["station_id"]),number)]=next_platform_id
                next_platform_id+=1
        session.flush()
        for row in sections.to_dict("records"):
            session.add(RailwaySection(id=int(row["section_id"]),code=row["code"],
                from_station_id=int(row["from_station_id"]),to_station_id=int(row["to_station_id"]),
                distance_km=float(row["distance_km"]),capacity=int(row["capacity"]),tracks=int(row["tracks"]),
                headway_minutes=int(row["headway_minutes"]),direction=row["direction"],is_available=bool(row["is_available"])))
        for row in trains.to_dict("records"):
            session.add(Train(id=int(row["train_id"]),number=row["number"],name=row["name"],category=row["category"],
                source_station_id=int(row["source_station_id"]),destination_station_id=int(row["destination_station_id"]),
                status=row["status"],priority=int(row["priority"]),is_emergency=bool(row["is_emergency"]),
                speed_kmph=float(row["speed_kmph"]),delay_minutes=int(row["delay_minutes"]),
                simulated=bool(row["simulated"])))
        session.flush()
        for row in schedules.to_dict("records"):
            station_id=int(row["station_id"]); number=int(row["platform_number"])
            session.add(Schedule(id=int(row["schedule_id"]),train_id=int(row["train_id"]),station_id=station_id,
                platform_id=platform_map[(station_id,number)],scheduled_arrival=row["scheduled_arrival"].to_pydatetime(),
                scheduled_departure=row["scheduled_departure"].to_pydatetime(),
                dwell_minutes=int(row["dwell_minutes"])))
        for row in reservations.to_dict("records"):
            session.add(SectionReservation(id=int(row["reservation_id"]),train_id=int(row["train_id"]),
                section_id=int(row["section_id"]),track_number=int(row["track_number"]),
                entry_time=row["entry_time"].to_pydatetime(),exit_time=row["exit_time"].to_pydatetime(),
                direction=row["direction"],status=row["status"]))
        for row in weather.to_dict("records"):
            session.add(WeatherRecord(station_id=int(row["station_id"]),condition=row["condition"],
                visibility_km=float(row["visibility_km"]),rainfall_mm=float(row["rainfall_mm"]),
                impact_buffer_minutes=int(row["impact_buffer_minutes"]),
                recorded_at=row["recorded_at"].to_pydatetime()))
        session.flush()
        station_map={int(row["station_id"]):row for row in station_rows}
        section_map={int(row["section_id"]):row for row in sections.to_dict("records")}
        reservation_by_train={}
        for row in reservations.to_dict("records"):
            reservation_by_train.setdefault(int(row["train_id"]),row)
        train_map={int(row["train_id"]):row for row in trains.to_dict("records")}
        for train_id,train in train_map.items():
            reservation=reservation_by_train.get(train_id)
            if train["status"]=="running" and reservation:
                sec=section_map[int(reservation["section_id"])]
                a=station_map[int(sec["from_station_id"])]; b=station_map[int(sec["to_station_id"])]
                session.add(TrainPosition(train_id=train_id,section_id=int(sec["section_id"]),
                    latitude=(float(a["latitude"])+float(b["latitude"]))/2,
                    longitude=(float(a["longitude"])+float(b["longitude"]))/2,
                    speed_kmph=float(train["speed_kmph"])))
        session.add(DatasetImportState(id=1,dataset_name=str(dataset_name)[:255],
            imported_at=datetime.utcnow(),counts=counts,training_data=training_data))
    return {"dataset_name":dataset_name,"counts":counts,"training_rows":len(training) if training is not None else 0}


def get_active_dataset_state(include_training=False):
    with SessionLocal() as session:
        state=session.get(DatasetImportState,1)
        if state is None: return None
        result={"dataset_name":state.dataset_name,"imported_at":state.imported_at,"counts":state.counts or {}}
        if include_training: result["training_data"]=state.training_data
        return result


def export_current_dataset_frames():
    with SessionLocal() as session:
        stations=session.scalars(select(Station).order_by(Station.id)).all()
        sections=session.scalars(select(RailwaySection).order_by(RailwaySection.id)).all()
        trains=session.scalars(select(Train).order_by(Train.id)).all()
        platforms=session.scalars(select(Platform).order_by(Platform.id)).all()
        schedules=session.scalars(select(Schedule).order_by(Schedule.id)).all()
        reservations=session.scalars(select(SectionReservation).order_by(SectionReservation.id)).all()
        weather=session.scalars(select(WeatherRecord).order_by(WeatherRecord.id)).all()
        state=session.get(DatasetImportState,1)
        training=state.training_data if state else None
        station_map={x.id:x for x in stations}
        platform_map={x.id:x for x in platforms}
        train_map={x.id:x for x in trains}
        section_map={x.id:x for x in sections}
        def frame(rows,columns): return pd.DataFrame(rows,columns=columns)
        out={
          "stations.csv":frame([{"station_id":x.id,"code":x.code,"name":x.name,"latitude":x.latitude,"longitude":x.longitude,"platform_count":sum(p.station_id==x.id for p in platforms)} for x in stations],
            ["station_id","code","name","latitude","longitude","platform_count"]),
          "sections.csv":frame([{"section_id":x.id,"code":x.code,"from_station_id":x.from_station_id,"from_station":station_map[x.from_station_id].code,"to_station_id":x.to_station_id,"to_station":station_map[x.to_station_id].code,"distance_km":x.distance_km,"capacity":x.capacity,"tracks":x.tracks,"headway_minutes":x.headway_minutes,"direction":x.direction,"is_available":x.is_available} for x in sections],
            ["section_id","code","from_station_id","from_station","to_station_id","to_station","distance_km","capacity","tracks","headway_minutes","direction","is_available"]),
          "trains.csv":frame([{"train_id":x.id,"number":x.number,"name":x.name,"category":x.category,"source_station_id":x.source_station_id,"source":station_map[x.source_station_id].code,"destination_station_id":x.destination_station_id,"destination":station_map[x.destination_station_id].code,"status":x.status,"priority":x.priority,"is_emergency":x.is_emergency,"speed_kmph":x.speed_kmph,"delay_minutes":x.delay_minutes,"simulated":x.simulated} for x in trains],
            ["train_id","number","name","category","source_station_id","source","destination_station_id","destination","status","priority","is_emergency","speed_kmph","delay_minutes","simulated"]),
          "schedules.csv":frame([{"schedule_id":x.id,"train_id":x.train_id,"train_number":train_map[x.train_id].number,"station_id":x.station_id,"station_code":station_map[x.station_id].code,"platform_number":platform_map[x.platform_id].number if x.platform_id in platform_map else 1,"scheduled_arrival":x.scheduled_arrival,"scheduled_departure":x.scheduled_departure,"dwell_minutes":x.dwell_minutes} for x in schedules],
            ["schedule_id","train_id","train_number","station_id","station_code","platform_number","scheduled_arrival","scheduled_departure","dwell_minutes"]),
          "section_reservations.csv":frame([{"reservation_id":x.id,"train_id":x.train_id,"train_number":train_map[x.train_id].number,"section_id":x.section_id,"section_code":section_map[x.section_id].code,"track_number":x.track_number,"entry_time":x.entry_time,"exit_time":x.exit_time,"direction":x.direction,"status":x.status} for x in reservations],
            ["reservation_id","train_id","train_number","section_id","section_code","track_number","entry_time","exit_time","direction","status"]),
          "weather_records.csv":frame([{"station_id":x.station_id,"station_code":station_map[x.station_id].code,"condition":x.condition,"visibility_km":x.visibility_km,"rainfall_mm":x.rainfall_mm,"impact_buffer_minutes":x.impact_buffer_minutes,"recorded_at":x.recorded_at} for x in weather],
            ["station_id","station_code","condition","visibility_km","rainfall_mm","impact_buffer_minutes","recorded_at"]),
        }
        if training: out[TRAINING_FILE]=pd.DataFrame(training)
        return out