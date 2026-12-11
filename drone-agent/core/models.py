from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime


@dataclass
class Detection:
    kind: str                 # vehicle | person | hazard
    label: str                # truck, van, car, person, smoke, fire ...
    color: str | None = None
    make: str | None = None
    model: str | None = None
    attrs: tuple = ()         # e.g. ("dark hoodie", "carrying package")
    action: str = "present"   # entering, leaving, parked, standing, climbing ...
    zone: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> "Detection":
        model = d.get("model") or None
        return cls(
            kind=d["kind"],
            label=(d.get("label") or d["kind"]).lower(),
            color=(d.get("color") or None) and d["color"].lower(),
            make=(d.get("make") or None) and d["make"].lower(),
            model=model.lower().replace("-", "") if model else None,
            attrs=tuple(a.lower() for a in (d.get("attrs") or [])),
            action=(d.get("action") or "present").lower(),
            zone=d.get("zone") or "",
        )


@dataclass
class Alert:
    alert_id: str
    ts: datetime
    rule: str
    severity: str      # info | low | medium | high | critical
    category: str      # security | safety | system
    message: str
    recommendation: str
    frame_id: int
    entity_id: str | None
    zone: str

    def to_row(self) -> dict:
        d = asdict(self)
        d["ts"] = self.ts.isoformat()
        d["time"] = self.ts.strftime("%H:%M")
        return d
