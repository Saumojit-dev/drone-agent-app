from __future__ import annotations

from datetime import datetime, timedelta

from .config import (NIGHT_START, NIGHT_END, WATCHED_ZONES, KNOWN_VEHICLES, LOITER_MINUTES,
                     LOW_BATTERY_PCT, ESCALATION_WINDOW_MIN,
                     DEFAULT_COOLDOWN_MIN, COOLDOWN_MIN)
from .models import Alert

SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


def is_night(ts: datetime) -> bool:
    t = ts.time()
    return t >= NIGHT_START or t < NIGHT_END


def is_known_vehicle(e) -> bool:
    return any(all(getattr(e, k) == v for k, v in kv.items()) for kv in KNOWN_VEHICLES)


class RuleEngine:
    def __init__(self):
        self.last_fired: dict = {}
        self.history: list[Alert] = []
        self._n = 0

    def _fire(self, rule, key, ts, severity, category, message, recommendation,
              frame_id, entity_id=None, zone=""):
        cooldown = timedelta(minutes=COOLDOWN_MIN.get(rule, DEFAULT_COOLDOWN_MIN))
        k = (rule, key)
        if k in self.last_fired and ts - self.last_fired[k] < cooldown:
            return None
        self.last_fired[k] = ts
        self._n += 1
        a = Alert(f"A{self._n:03d}", ts, rule, severity, category, message,
                  recommendation, frame_id, entity_id, zone)
        self.history.append(a)
        return a

    def _recent_critical(self, ts):
        w = timedelta(minutes=ESCALATION_WINDOW_MIN)
        return [a for a in self.history if a.severity == "critical" and ts - a.ts <= w]

    def evaluate(self, ts, frame_id, zone, telemetry, observations, memory) -> list[Alert]:
        hhmm, night, out = ts.strftime("%H:%M"), is_night(ts), []

        def add(a):
            if a:
                out.append(a)

        for d, e, is_new in observations:
            if d.kind == "person":
                if night and is_new and d.zone in WATCHED_ZONES:
                    add(self._fire(
                        "night_presence", e.entity_id, ts, "high", "security",
                        f"Person detected at {d.zone} after hours, {hhmm}.",
                        f"Keep the drone on station over the {d.zone} and turn on the floodlights.",
                        frame_id, e.entity_id, d.zone))
                dwell = memory.dwell_minutes(e, ts)
                if dwell >= LOITER_MINUTES and d.action in ("standing", "present", "stopped"):
                    add(self._fire(
                        "loitering", e.entity_id, ts,
                        "critical" if night else "medium", "security",
                        f"Person loitering at {d.zone}, {hhmm}.",
                        f"Same person has stayed at the {d.zone} for {dwell:.0f} min. " +
                        ("Play the gate speaker warning and alert the guard." if night
                         else "Check whether they are an expected visitor."),
                        frame_id, e.entity_id, d.zone))
                if d.action == "climbing":
                    add(self._fire(
                        "perimeter_breach", e.entity_id, ts, "critical", "security",
                        f"Perimeter breach: person climbing the {d.zone}, {hhmm}.",
                        "Call security or police now. Drone follows at a safe height and keeps recording.",
                        frame_id, e.entity_id, d.zone))
            elif d.kind == "vehicle":
                if is_new and not is_known_vehicle(e):
                    add(self._fire(
                        "unknown_vehicle", e.entity_id, ts,
                        "high" if night else "low", "security",
                        f"Unrecognised vehicle: {e.name} at {d.zone}, {hhmm}.",
                        "Capture the plate and keep the gate closed." if night
                        else "Likely a visitor or delivery. Confirm with the owner if unexpected.",
                        frame_id, e.entity_id, d.zone))
            elif d.kind == "hazard":
                add(self._fire(
                    "hazard", d.zone, ts, "critical", "safety",
                    f"{d.label.capitalize()} detected at {d.zone}, {hhmm}.",
                    "Call the fire service. Drone holds upwind and streams the feed to the owner.",
                    frame_id, e.entity_id, d.zone))

        battery = telemetry.get("battery", 100)
        if battery < LOW_BATTERY_PCT and zone != "dock":
            add(self._fire(
                "low_battery", "drone", ts, "medium", "safety",
                f"Drone battery low ({battery:.0f}%) over {zone}, {hhmm}.",
                "Return to dock now. Coverage gap until recharged.", frame_id, None, zone))

        if telemetry.get("link") == "lost":
            escalate = bool(self._recent_critical(ts))
            add(self._fire(
                "link_lost", "drone", ts, "critical" if escalate else "high", "system",
                f"Video link lost over {zone}, {hhmm}." +
                (" Possible tampering: this follows a critical alert." if escalate else ""),
                "Check dock connectivity and dispatch someone to the last known position.",
                frame_id, None, zone))
        return out
