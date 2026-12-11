from __future__ import annotations

from datetime import datetime

from .config import ZONES, resolve_zone
from .models import Detection
from .perception import perceive
from .memory import EntityMemory
from .rules import RuleEngine
from .index import FrameIndex

VERBS = {"entering": "entering via", "leaving": "leaving via", "climbing": "climbing at"}


def make_log(d, e, ts):
    line = f"{e.name} {VERBS.get(d.action, 'spotted at')} {d.zone}, {ts.strftime('%H:%M')}."
    if d.action == "entering" and e.entries > 1 and e.last_entry == ts:
        line = line[:-1] + f" (entry #{e.entries} today)."
    return line


class Pipeline:
    def __init__(self, perception="rules", db_path=":memory:"):
        self.mode = perception
        self.index = FrameIndex(db_path)
        self.memory = EntityMemory()
        self.rules = RuleEngine()
        self.alerts, self.logs = [], []
        self.perception_calls = 0
        self.frames_gated = 0
        self.last_ts = None
        self._last = None  # (description, zone, detections) of previous frame

    def process(self, frame: dict) -> dict:
        ts = datetime.fromisoformat(frame["ts"])
        tel = frame.get("telemetry", {})
        zone = resolve_zone(tel.get("x", 0), tel.get("y", 0))
        desc = frame.get("description", "")

        # 1. Perception, with a change gate: an identical frame reuses last result.
        if "detections" in frame:  # pre-computed by the vision model (real video)
            dets = [Detection.from_dict({**d, "zone": d.get("zone") if d.get("zone") in ZONES else zone})
                    for d in frame["detections"]]
        elif self._last and self._last[0] == desc and self._last[1] == zone:
            dets = self._last[2]
            self.frames_gated += 1
        else:
            dets = perceive(desc, zone, self.mode)
            self.perception_calls += 1
            self._last = (desc, zone, dets)

        # 2. Index the frame, 3. update entity memory, 4. log.
        self.index.add_frame(frame, ts, zone)
        observations, logs, touched = [], [], {}
        for d in dets:
            e, is_new = self.memory.observe(d, ts)
            line = make_log(d, e, ts)
            observations.append((d, e, is_new))
            logs.append(line)
            touched[e.entity_id] = e
            self.index.add_detection(frame["frame_id"], ts, d, e.entity_id, line)

        # 5. Rules over detections + memory + telemetry.
        alerts = self.rules.evaluate(ts, frame["frame_id"], zone, tel, observations, self.memory)
        for a in alerts:
            self.index.add_alert(a)
        for e in touched.values():
            self.index.upsert_entity(e)
        self.alerts += alerts
        self.logs += [(ts, line) for line in logs]
        self.last_ts = ts
        return {"frame_id": frame["frame_id"], "ts": ts, "zone": zone,
                "detections": dets, "logs": logs, "alerts": alerts}

    def run(self, frames):
        for f in frames:
            self.process(f)
        return self
