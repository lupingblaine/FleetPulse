"""Synthetic depot telemetry and SQLite storage. Times are UTC."""
import math
import os
import sqlite3
from datetime import datetime, timedelta, timezone

DEPOTS = [
    ("Oakland, CA", 37.80, -122.27), ("Reno, NV", 39.53, -119.81),
    ("Fresno, CA", 36.74, -119.79), ("Sacramento, CA", 38.58, -121.49),
    ("Stockton, CA", 37.95, -121.29), ("San Jose, CA", 37.34, -121.89),
]
CODES = {
    "B101": ("Critical", "Battery isolation fault"),
    "T204": ("Warning", "Cooling fan fault"),
    "C303": ("Warning", "Sensor timeout"),
}
LEVELS = ["Critical", "Warning", "Healthy"]


def alerts(row):
    issues = []
    if row["soc"] < 20:
        issues.append(("Critical" if row["soc"] < 10 else "Warning", "Low charge"))
    if row["temp"] >= 45:
        issues.append(("Critical" if row["temp"] >= 55 else "Warning", "High temperature"))
    if code := row["fault"]:
        level, label = CODES.get(code, ("Warning", "Unknown fault"))
        issues.append((level, f"{label} ({code})"))
    return sorted(issues, key=lambda issue: LEVELS.index(issue[0]))


def sample(i, step, timestamp):
    city, lat, lon = DEPOTS[(i - 1) % len(DEPOTS)]
    phase = (step + i * 6) / 9
    soc = {4: 7, 12: 16}.get(i, 65 + 22 * math.sin(phase))
    temp = {7: 58, 16: 48}.get(i, 29 + 6 * math.cos(phase))
    fault = {7: "T204", 19: "C303"}.get(i, "")
    if step < 42:
        soc, temp = 72 + 15 * math.sin(phase), 28 + 5 * math.cos(phase)
        fault = "C303" if i % 3 == 1 and step in (12, 13, 32) else ""
    elif i in (4, 12):
        soc += max(0, 47 - step) * 7 + math.sin(phase)
    elif i in (7, 16):
        temp += math.cos(phase) - max(0, 47 - step) * 4
    return (f"ET-{i:03}", step, timestamp, round(soc, 1), round(temp, 1),
            fault, city, round(lat + i / 10000, 4), round(lon - i / 10000, 4))


def advance(db, seed=False):
    with db:
        db.execute("BEGIN IMMEDIATE")
        last = db.execute("SELECT step, ts FROM readings ORDER BY step DESC LIMIT 1").fetchone()
        if last and seed:
            return
        end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        steps = range(48)
        if last:
            steps = [last["step"] + 1]
            end = datetime.fromisoformat(last["ts"]) + timedelta(minutes=15)
        for step in steps:
            ts = (end - timedelta(minutes=15 * (steps[-1] - step))).isoformat()
            db.executemany("INSERT INTO readings VALUES (?,?,?,?,?,?,?,?,?)",
                           (sample(i, step, ts) for i in range(1, 21)))


def connect(path=None):
    db = sqlite3.connect(path or os.getenv("FLEET_DB", "fleet.sqlite3"))
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS readings (
            trailer TEXT, step INTEGER, ts TEXT, soc REAL, temp REAL,
            fault TEXT, city TEXT, lat REAL, lon REAL, PRIMARY KEY(trailer, step)
        );
        CREATE INDEX IF NOT EXISTS by_step ON readings(step);
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY, trailer TEXT, step INTEGER, report TEXT,
            created TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(trailer, step)
        );
    """)
    advance(db, seed=True)
    return db


def fleet(db):
    rows = db.execute("SELECT * FROM readings WHERE step=(SELECT MAX(step) FROM readings)")
    return sorted(map(dict, rows), key=lambda r: (LEVELS.index(health(r)), r["trailer"]))


def health(row):
    return next((level for level, _ in alerts(row)), "Healthy")


def history(db, trailer):
    return list(reversed([dict(r) for r in db.execute(
        "SELECT * FROM readings WHERE trailer=? ORDER BY step DESC LIMIT 48", (trailer,)
    )]))
