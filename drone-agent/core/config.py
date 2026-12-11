from datetime import time

# Site map in metres relative to the dock (x = east, y = north).
ZONES = {
    "dock": (0, 0),
    "main gate": (60, 0),
    "driveway": (45, 15),
    "garage": (30, 30),
    "front door": (15, 40),
    "back yard": (-20, 50),
    "shed": (-30, 20),
    "east fence": (70, 40),
}

# Phrases in a frame description that name a zone (longest first).
ZONE_ALIASES = [
    ("main gate", "main gate"), ("front door", "front door"),
    ("back yard", "back yard"),
    ("backyard", "back yard"), ("east fence", "east fence"),
    ("driveway", "driveway"),
    ("garage", "garage"), ("shed", "shed"), ("fence", "east fence"),
    ("gate", "main gate"),
    ("dock", "dock"),
]

WATCHED_ZONES = set(ZONES) - {"dock"}
NIGHT_START = time(22, 0)
NIGHT_END = time(5, 0)

# Vehicles the owner has registered. Anything else is "unrecognised".
KNOWN_VEHICLES = [
    {"color": "blue", "make": "ford", "model": "f150", "label": "truck"},
]

LOITER_MINUTES = 3          # same person, same zone, this long -> loitering
PERSON_TRACK_GAP_MIN = 10   # longer gap than this -> treat as a new person
ENTRY_DEDUPE_MIN = 10       # two "entering" frames within this = one entry
LOW_BATTERY_PCT = 25
ESCALATION_WINDOW_MIN = 30  # link loss after a critical alert -> escalate
DEFAULT_COOLDOWN_MIN = 10
COOLDOWN_MIN = {"low_battery": 60, "unknown_vehicle": 60}


def resolve_zone(x, y):
    """Map drone position from telemetry to the nearest named zone."""
    return min(ZONES, key=lambda z: (ZONES[z][0] - x) ** 2 + (ZONES[z][1] - y) ** 2)
