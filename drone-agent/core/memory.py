from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .config import PERSON_TRACK_GAP_MIN, ENTRY_DEDUPE_MIN
from .models import Detection


@dataclass
class Entity:
    entity_id: str
    kind: str
    label: str
    signature: tuple
    color: str | None
    make: str | None
    model: str | None
    attrs: tuple
    first_seen: datetime
    last_seen: datetime
    zone: str
    zone_since: datetime
    sightings: int = 1
    entries: int = 0
    exits: int = 0
    last_entry: datetime | None = None
    last_exit: datetime | None = None
    zones: list = field(default_factory=list)

    @property
    def name(self) -> str:
        if self.kind == "vehicle":
            if self.make or self.model:
                return " ".join(p.title() for p in (self.color, self.make, self.model) if p)
            return f"{self.color or ''} {self.label}".strip().capitalize()
        if self.kind == "person":
            return "Person" + (f" ({', '.join(self.attrs)})" if self.attrs else "")
        return self.label.capitalize()


class EntityMemory:
    """Links detections across frames so the agent can reason over the whole video."""

    def __init__(self):
        self.entities: dict[str, Entity] = {}
        self._count = {"vehicle": 0, "person": 0, "hazard": 0}

    @staticmethod
    def signature(d: Detection) -> tuple:
        if d.kind == "vehicle":
            return ("vehicle", d.color, d.make, d.model, d.label)
        if d.kind == "person":
            return ("person", tuple(sorted(d.attrs)))
        return ("hazard", d.label, d.zone)

    def _match(self, d, sig, ts):
        for e in reversed(list(self.entities.values())):
            if e.signature != sig:
                continue
            if d.kind == "vehicle":  # vehicles: same signature all day
                return e
            gap = PERSON_TRACK_GAP_MIN if d.kind == "person" else 30
            if ts - e.last_seen <= timedelta(minutes=gap):
                return e
        return None

    def observe(self, d: Detection, ts: datetime) -> tuple[Entity, bool]:
        sig = self.signature(d)
        e = self._match(d, sig, ts)
        is_new = e is None
        if is_new:
            self._count[d.kind] += 1
            eid = f"{d.kind[0].upper()}{self._count[d.kind]:03d}"
            e = Entity(eid, d.kind, d.label, sig, d.color, d.make, d.model, d.attrs,
                       ts, ts, d.zone, ts, zones=[d.zone])
            self.entities[eid] = e
        else:
            e.sightings += 1
            e.last_seen = ts
            if d.zone != e.zone:
                e.zone, e.zone_since = d.zone, ts
            if d.zone not in e.zones:
                e.zones.append(d.zone)
        window = timedelta(minutes=ENTRY_DEDUPE_MIN)
        if d.action == "entering" and (e.last_entry is None or ts - e.last_entry > window):
            e.entries += 1
            e.last_entry = ts
        if d.action == "leaving" and (e.last_exit is None or ts - e.last_exit > window):
            e.exits += 1
            e.last_exit = ts
        return e, is_new

    @staticmethod
    def dwell_minutes(e: Entity, ts: datetime) -> float:
        return (ts - e.zone_since).total_seconds() / 60
