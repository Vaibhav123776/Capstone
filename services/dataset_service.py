"""Deterministic simulated datasets for downloads and local project exports."""
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pandas as pd

from ai_models.congestion_model import FEATURES, make_synthetic_training_data
from database.seed_data import BASE_TIME, CATEGORIES, EDGES, STATIONS


DATASET_DIRECTORY = Path(__file__).resolve().parents[1] / "data" / "sample_data"


def generate_sample_datasets():
    """Return reproducible sample records without reading or changing the app database."""
    stations = [{"station_id":i+1, "code":code, "name":name, "latitude":latitude,
        "longitude":longitude, "platform_count":3 if i in (0,3,4,6) else 2}
        for i,(code,name,latitude,longitude) in enumerate(STATIONS)]
    sections = []
    for index,(from_index,to_index,distance) in enumerate(EDGES, start=1):
        sections.append({"section_id":index,"code":f"SEC-{index:02d}",
            "from_station_id":from_index+1,"from_station":STATIONS[from_index][0],
            "to_station_id":to_index+1,"to_station":STATIONS[to_index][0],
            "distance_km":distance,"capacity":1 if index%4 else 2,
            "tracks":1 if index%4 else 2,"headway_minutes":5,
            "direction":"both" if index%4 else "bidirectional","is_available":True})
    trains, schedules, reservations = [], [], []
    for index in range(25):
        source_index = index%8
        destination_index = source_index+2
        category = CATEGORIES[index%len(CATEGORIES)]
        delay = [0,0,4,12,25][index%5]
        status = "delayed" if delay>=10 else ("running" if index%3==0 else "scheduled")
        priority = {"Superfast":1,"Express":2,"Passenger":3,"Freight":4}[category]
        train_id = index+1
        trains.append({"train_id":train_id,"number":f"{12900+index}",
            "name":f"Simulated {category} {index+1:02d}","category":category,
            "source_station_id":source_index+1,"source":STATIONS[source_index][0],
            "destination_station_id":destination_index+1,"destination":STATIONS[destination_index][0],
            "status":status,"priority":priority,"is_emergency":False,
            "speed_kmph":72+(index*7%55) if index%3==0 else 0,
            "delay_minutes":delay,"simulated":True})
        station_index = 1 if index<2 else (source_index+1)%len(STATIONS)
        station = STATIONS[station_index]
        platform_count = 3 if station_index in (0,3,4,6) else 2
        platform_number = 1 if index<2 else (index%platform_count)+1
        arrival = BASE_TIME+timedelta(minutes=(index//2)*8+(0 if index<2 else index%4))
        dwell = 6+index%8
        schedules.append({"schedule_id":train_id,"train_id":train_id,"train_number":f"{12900+index}",
            "station_id":station_index+1,"station_code":station[0],"platform_number":platform_number,
            "scheduled_arrival":arrival,"scheduled_departure":arrival+timedelta(minutes=dwell),
            "dwell_minutes":dwell})
        section_index = 0 if index<2 else (index-2)%len(EDGES)
        entry = BASE_TIME+timedelta(minutes=0 if index<2 else (index-2)*3)
        duration = 22 if index==0 else 18
        reservations.append({"reservation_id":train_id,"train_id":train_id,
            "train_number":f"{12900+index}","section_id":section_index+1,
            "section_code":f"SEC-{section_index+1:02d}","track_number":1,
            "entry_time":entry,"exit_time":entry+timedelta(minutes=duration),
            "direction":"forward" if index%2==0 else "reverse","status":"planned"})
    weather_values = [
        ("clear",10,0,0),("fog",1.2,0,8),("rain",4,7,5),("clear",10,0,0),
        ("storm",2,18,15),("cloudy",8,0,0),("fog",1.8,0,6),("clear",10,0,0),
        ("rain",3,5,5),("clear",10,0,0)]
    weather = [{"station_id":index+1,"station_code":STATIONS[index][0],
        "condition":condition,"visibility_km":visibility,"rainfall_mm":rain,
        "impact_buffer_minutes":buffer,"recorded_at":BASE_TIME}
        for index,(condition,visibility,rain,buffer) in enumerate(weather_values)]
    features, congestion, delay = make_synthetic_training_data(n_samples=2400)
    training = pd.DataFrame(features,columns=FEATURES)
    training["congestion_label"] = congestion
    training["expected_delay_minutes"] = delay.round(1)
    return {
        "stations.csv":pd.DataFrame(stations),
        "sections.csv":pd.DataFrame(sections),
        "trains.csv":pd.DataFrame(trains),
        "schedules.csv":pd.DataFrame(schedules),
        "section_reservations.csv":pd.DataFrame(reservations),
        "weather_records.csv":pd.DataFrame(weather),
        "synthetic_congestion_training.csv":training,
    }


def dataset_bundle(frames=None):
    frames = frames or generate_sample_datasets()
    buffer = BytesIO()
    with ZipFile(buffer,"w",ZIP_DEFLATED) as archive:
        for filename,frame in frames.items():
            archive.writestr(filename,frame.to_csv(index=False))
        archive.writestr("README.txt", "Bundle contents reflect the records in the included CSV files. The built-in sample bundle contains simulated examples.\nFor upload, keep the six operational CSV filenames and headers unchanged. The optional synthetic_congestion_training.csv supplies labeled data for the congestion model; without it, congestion is estimated from the uploaded reservation, schedule, train-delay, capacity, and weather records.\n")
    return buffer.getvalue()


def save_sample_datasets(directory=DATASET_DIRECTORY):
    directory = Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    frames = generate_sample_datasets()
    paths = []
    for filename,frame in frames.items():
        path = directory / filename
        frame.to_csv(path,index=False)
        paths.append(path)
    return paths


if __name__ == "__main__":
    for saved_path in save_sample_datasets():
        print(saved_path)
