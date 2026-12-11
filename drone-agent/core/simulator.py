from datetime import datetime, time, timedelta

from .config import ZONES, resolve_zone

BASE_DATE = datetime(2026, 12, 9)
DAY_START_HOUR = 6  # times before 06:00 belong to the next calendar day

# (time, drone zone, frame description, battery %, video link)
DAY_SCRIPT = [
    ("07:00", "dock", "Drone launched from dock. Driveway and main gate are clear.", 100, "ok"),
    ("08:15", "main gate", "Blue Ford F150 pickup truck entering through the main gate.", 96, "ok"),
    ("08:17", "garage", "Blue Ford F150 pickup truck parked at the garage. One person walking to the front door.", 94, "ok"),
    ("10:30", "back yard", "Back yard clear. Garden hose on the lawn.", 90, "ok"),
    ("12:00", "garage", "Blue Ford F150 pickup truck parked at the garage.", 88, "ok"),
    ("13:30", "main gate", "White delivery van stopped at the main gate. Person carrying a package.", 85, "ok"),
    ("13:32", "front door", "Person carrying a package walking to the front door.", 84, "ok"),
    ("13:36", "main gate", "White delivery van leaving through the main gate.", 83, "ok"),
    ("17:40", "main gate", "Blue Ford F150 pickup truck leaving through the main gate.", 80, "ok"),
    ("18:20", "main gate", "Blue Ford F150 pickup truck entering through the main gate.", 78, "ok"),
    ("21:00", "dock", "Drone docked for charging. Property quiet.", 100, "ok"),
    ("23:58", "main gate", "Person in a dark hoodie standing near the main gate.", 97, "ok"),
    ("00:00", "main gate", "Person in a dark hoodie standing near the main gate, looking at the lock.", 96, "ok"),
    ("00:01", "main gate", "Person in a dark hoodie standing near the main gate.", 96, "ok"),
    ("00:03", "main gate", "Person in a dark hoodie still standing near the main gate.", 95, "ok"),
    ("00:06", "east fence", "Person in a dark hoodie climbing over the east fence.", 94, "ok"),
    ("00:07", "east fence", "Video feed interrupted.", 94, "lost"),
    ("02:10", "back yard", "Back yard clear.", 19, "ok"),
    ("03:00", "shed", "Smoke rising from the shed roof.", 17, "ok"),
]


def _to_dt(hhmm, after=None):
    h, m = map(int, hhmm.split(":"))
    if after is None:
        dt = BASE_DATE.replace(hour=h, minute=m)
        return dt + timedelta(days=1) if h < DAY_START_HOUR else dt
    dt = datetime.combine(after.date(), time(h, m))
    return dt + timedelta(days=1) if dt < after else dt


def make_frame(frame_id, hhmm, zone, description, battery=90, link="ok", after=None):
    x, y = ZONES[zone]
    jitter = (frame_id * 7) % 5 - 2  # small GPS noise
    return {
        "frame_id": frame_id,
        "ts": _to_dt(hhmm, after).isoformat(),
        "description": description,
        "telemetry": {
            "x": x + jitter, "y": y - jitter,
            "alt": 0 if zone == "dock" else 40,
            "battery": battery, "link": link,
        },
    }


def day_scenario():
    return [make_frame(i + 1, *row) for i, row in enumerate(DAY_SCRIPT)]


def as_text(frame):
    """The brief's raw format: 'Frame 1: ...' and 'Time 00:01, location: gate'."""
    t = frame["telemetry"]
    return (f"Frame {frame['frame_id']}: {frame['description']}\n"
            f"Time {frame['ts'][11:16]}, location: {resolve_zone(t['x'], t['y'])}, "
            f"alt {t['alt']} m, battery {t['battery']}%")
