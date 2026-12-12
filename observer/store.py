from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
import sqlite3

from .domain import Detection, KST, timestamp


LIVE_SENSOR_WINDOW = 40


SCHEMA = """
CREATE TABLE IF NOT EXISTS sensor_readings (
    sensor_readings_id INTEGER PRIMARY KEY,
    measured_at TEXT NOT NULL,
    temperature_c REAL,
    humidity_pct REAL CHECK (humidity_pct BETWEEN 0 AND 100),
    light_raw INTEGER CHECK (light_raw BETWEEN 0 AND 4095)
);
CREATE TABLE IF NOT EXISTS observation_events (
    observation_events_id INTEGER PRIMARY KEY,
    sensor_readings_id INTEGER REFERENCES sensor_readings ON DELETE RESTRICT,
    run_id TEXT NOT NULL,
    track_id INTEGER NOT NULL,
    species TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL CHECK (last_seen_at >= first_seen_at),
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    jpeg_path TEXT,
    UNIQUE (run_id, track_id)
);
CREATE TABLE IF NOT EXISTS auto_tracking_details (
    auto_tracking_details_id INTEGER PRIMARY KEY,
    observation_events_id INTEGER NOT NULL UNIQUE REFERENCES observation_events ON DELETE CASCADE,
    first_tracked_at TEXT NOT NULL,
    pan_deg REAL,
    tilt_deg REAL,
    pan_us INTEGER,
    tilt_us INTEGER
);
CREATE INDEX IF NOT EXISTS sensor_time ON sensor_readings (measured_at);
CREATE INDEX IF NOT EXISTS observation_time ON observation_events (first_seen_at);
CREATE INDEX IF NOT EXISTS observation_species_time ON observation_events (species, first_seen_at);
CREATE TABLE IF NOT EXISTS alert_rules (species TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS interest_species (
    position INTEGER PRIMARY KEY,
    species TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS rejected_observations (
    observation_events_id INTEGER PRIMARY KEY REFERENCES observation_events ON DELETE CASCADE,
    reason TEXT NOT NULL
);
CREATE VIEW IF NOT EXISTS accepted_observations AS
    SELECT e.* FROM observation_events AS e
    WHERE NOT EXISTS (
        SELECT 1 FROM rejected_observations AS r
        WHERE r.observation_events_id = e.observation_events_id
    );
"""


def _midnight(day: date) -> str:
    return timestamp(datetime.combine(day, time.min, KST))


def _month_offset(day: date, offset: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, month + 1, 1)


class Store:
    def __init__(self, directory: Path):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.photos = self.directory / "photos"
        self.photos.mkdir(exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(auto_tracking_details)")}
            if "pan_us" not in columns:
                db.execute("ALTER TABLE auto_tracking_details ADD COLUMN pan_us INTEGER")
            if "tilt_us" not in columns:
                db.execute("ALTER TABLE auto_tracking_details ADD COLUMN tilt_us INTEGER")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.directory / "observations.sqlite3")
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def add_sample(self, at, temperature, humidity, light):
        with self.connect() as db:
            db.execute(
                "INSERT INTO sensor_readings (measured_at, temperature_c, humidity_pct, light_raw) "
                "VALUES (?, ?, ?, ?)", (timestamp(at), temperature, humidity, light),
            )

    def latest_samples(self, limit=LIVE_SENSOR_WINDOW):
        with self.connect() as db:
            rows = db.execute(
                "SELECT measured_at AS sampled_at, temperature_c, humidity_pct, light_raw AS light_adc "
                "FROM sensor_readings ORDER BY measured_at DESC, sensor_readings_id DESC LIMIT ?", (limit,),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def record_frame(self, run_id: str, at: datetime, detections: list[Detection],
                     jpeg: bytes, tracked: tuple[int, float, float] | None, *, use_pulses=False):
        seen = timestamp(at)
        new_events = []
        if not detections:
            return new_events
        written = []
        try:
            with self.connect() as db:
                for detection in detections:
                    event = db.execute(
                        """SELECT e.observation_events_id, r.reason AS rejected
                           FROM observation_events AS e
                           LEFT JOIN rejected_observations AS r USING (observation_events_id)
                           WHERE e.run_id = ? AND e.track_id = ?""",
                        (run_id, detection.track_id),
                    ).fetchone()
                    if event:
                        if event["rejected"] is not None:
                            continue
                        event_id = event["observation_events_id"]
                        db.execute(
                            "UPDATE observation_events SET last_seen_at = ?, confidence = ? "
                            "WHERE observation_events_id = ? AND last_seen_at <= ?",
                            (seen, detection.confidence, event_id, seen),
                        )
                    else:
                        filename = f"{run_id}-{detection.track_id}.jpg" if jpeg else None
                        if filename:
                            image_path = self.photos / filename
                            written.append(image_path)
                            image_path.write_bytes(jpeg)
                        event_id = db.execute(
                            """INSERT INTO observation_events
                               (run_id, track_id, species, first_seen_at, last_seen_at, confidence,
                                jpeg_path, sensor_readings_id)
                               VALUES (?, ?, ?, ?, ?, ?, ?, (SELECT sensor_readings_id FROM sensor_readings
                                   WHERE measured_at <= ? ORDER BY measured_at DESC, sensor_readings_id DESC LIMIT 1))""",
                            (run_id, detection.track_id, detection.species, seen, seen,
                             detection.confidence, filename, seen),
                        ).lastrowid
                        if db.execute("SELECT 1 FROM alert_rules WHERE species = ?", (detection.species,)).fetchone():
                            new_events.append({
                                "event_id": event_id, "species": detection.species, "observed_at": seen,
                                "image_url": f"/observations/images/{filename}" if filename else None,
                            })
                    if tracked is not None and tracked[0] == detection.track_id:
                        pan, tilt = tracked[1:]
                        positions = (None, None, pan, tilt) if use_pulses else (pan, tilt, None, None)
                        db.execute(
                            """INSERT INTO auto_tracking_details
                               (observation_events_id, first_tracked_at, pan_deg, tilt_deg, pan_us, tilt_us)
                               VALUES (?, ?, ?, ?, ?, ?)
                               ON CONFLICT(observation_events_id) DO UPDATE
                               SET pan_deg = excluded.pan_deg, tilt_deg = excluded.tilt_deg,
                                   pan_us = excluded.pan_us, tilt_us = excluded.tilt_us""",
                            (event_id, seen, *positions),
                        )
        except (OSError, sqlite3.Error):
            for path in written:
                path.unlink(missing_ok=True)
            raise
        return new_events

    def set_alert(self, species, enabled):
        with self.connect() as db:
            if enabled:
                db.execute("INSERT OR IGNORE INTO alert_rules VALUES (?)", (species,))
            else:
                db.execute("DELETE FROM alert_rules WHERE species = ?", (species,))

    def interest_species(self):
        with self.connect() as db:
            return tuple(row["species"] for row in db.execute("SELECT species FROM interest_species ORDER BY position"))

    def save_interest_species(self, species):
        with self.connect() as db:
            db.execute("DELETE FROM interest_species")
            db.executemany("INSERT INTO interest_species VALUES (?, ?)", enumerate(species))

    def alerts(self):
        with self.connect() as db:
            return [row["species"] for row in db.execute("SELECT species FROM alert_rules ORDER BY species")]

    def observations(self, day: date, species: str | None):
        with self.connect() as db:
            rows = db.execute(
                """SELECT e.*, s.temperature_c, s.humidity_pct, s.light_raw,
                          a.first_tracked_at, a.pan_deg, a.tilt_deg, a.pan_us, a.tilt_us
                   FROM accepted_observations AS e
                   LEFT JOIN sensor_readings AS s USING (sensor_readings_id)
                   LEFT JOIN auto_tracking_details AS a USING (observation_events_id)
                   WHERE e.first_seen_at >= :start AND e.first_seen_at < :end
                   AND (:species IS NULL OR e.species = :species)
                   ORDER BY e.first_seen_at DESC""",
                {"start": _midnight(day), "end": _midnight(day + timedelta(days=1)), "species": species},
            ).fetchall()
        return [dict(row) for row in rows]

    def daily_summary(self, day: date, species: str | None):
        with self.connect() as db:
            row = db.execute(
                """SELECT COUNT(*) AS count, MAX(last_seen_at) AS last_seen_at
                   FROM accepted_observations WHERE first_seen_at >= :start AND first_seen_at < :end
                   AND (:species IS NULL OR species = :species)""",
                {"start": _midnight(day), "end": _midnight(day + timedelta(days=1)), "species": species},
            ).fetchone()
        return {"date": day.isoformat(), "species": species, **dict(row)}

    def sensor_history(self, period: str, today: date):
        if period == "month":
            edges = [_month_offset(today, offset) for offset in range(-11, 2)]
        else:
            step = timedelta(days=1 if period == "day" else 7)
            anchor = today if period == "day" else today - timedelta(days=today.weekday())
            count = 30 if period == "day" else 12
            edges = [anchor + index * step for index in range(1 - count, 2)]
        results = []
        with self.connect() as db:
            for start, end in zip(edges, edges[1:]):
                row = db.execute(
                    """SELECT AVG(temperature_c), MIN(temperature_c), MAX(temperature_c),
                              AVG(humidity_pct), MIN(humidity_pct), MAX(humidity_pct),
                              AVG(light_raw), MIN(light_raw), MAX(light_raw)
                       FROM sensor_readings WHERE measured_at >= ? AND measured_at < ?""",
                    (_midnight(start), _midnight(end)),
                ).fetchone()
                bucket = {"start": start.isoformat()}
                for index, key in enumerate(("temperature_c", "humidity_pct", "light_adc")):
                    bucket[key] = dict(zip(("avg", "min", "max"), row[index * 3:index * 3 + 3]))
                results.append(bucket)
        return results
