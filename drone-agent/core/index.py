from __future__ import annotations

import json
import re
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames(
    frame_id INTEGER PRIMARY KEY, ts TEXT, zone TEXT, description TEXT,
    x REAL, y REAL, alt REAL, battery REAL, link TEXT, image TEXT);
CREATE TABLE IF NOT EXISTS detections(
    id INTEGER PRIMARY KEY AUTOINCREMENT, frame_id INTEGER, ts TEXT, kind TEXT, label TEXT,
    color TEXT, make TEXT, model TEXT, attrs TEXT, action TEXT, zone TEXT, entity_id TEXT, log TEXT);
CREATE TABLE IF NOT EXISTS alerts(
    alert_id TEXT PRIMARY KEY, ts TEXT, rule TEXT, severity TEXT, category TEXT, message TEXT,
    recommendation TEXT, frame_id INTEGER, entity_id TEXT, zone TEXT);
CREATE TABLE IF NOT EXISTS entities(
    entity_id TEXT PRIMARY KEY, name TEXT, kind TEXT, label TEXT, first_seen TEXT, last_seen TEXT,
    sightings INTEGER, entries INTEGER, exits INTEGER, zones TEXT);
CREATE INDEX IF NOT EXISTS idx_frames_ts ON frames(ts);
CREATE INDEX IF NOT EXISTS idx_det_ts ON detections(ts);
CREATE INDEX IF NOT EXISTS idx_det_label ON detections(label);
CREATE INDEX IF NOT EXISTS idx_det_frame ON detections(frame_id);
"""

VEHICLE_LABELS = ["truck", "car", "van", "suv", "motorcycle", "bus"]
OBJECT_SYNONYMS = {
    "truck": ["truck"], "trucks": ["truck"], "pickup": ["truck"],
    "car": ["car"], "cars": ["car"], "sedan": ["car"],
    "van": ["van"], "vans": ["van"], "suv": ["suv"], "motorcycle": ["motorcycle"], "bike": ["motorcycle"],
    "bus": ["bus"], "vehicle": VEHICLE_LABELS, "vehicles": VEHICLE_LABELS,
    "person": ["person"], "people": ["person"], "persons": ["person"], "human": ["person"],
    "smoke": ["smoke"], "fire": ["fire", "smoke"], "hazard": ["smoke", "fire"],
}

SELECT_DET = ("SELECT frame_id, ts, substr(ts,12,5) AS time, kind, label, color, make, model, "
              "attrs, action, zone, entity_id, log FROM detections")
SELECT_FRAME = ("SELECT frame_id, ts, substr(ts,12,5) AS time, zone, description, x, y, alt, "
                "battery, link, image FROM frames")


class FrameIndex:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        try:
            self.db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts "
                            "USING fts5(description, frame_id UNINDEXED)")
            self.fts = True
        except sqlite3.OperationalError:
            self.fts = False

    def _rows(self, sql, params=()):
        return [dict(r) for r in self.db.execute(sql, params)]

    # ---------- writes ----------
    def add_frame(self, frame, ts, zone):
        t = frame.get("telemetry", {})
        desc = frame.get("description", "")
        self.db.execute("INSERT OR REPLACE INTO frames VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (frame["frame_id"], ts.isoformat(), zone, desc, t.get("x"), t.get("y"),
                         t.get("alt"), t.get("battery"), t.get("link", "ok"), frame.get("image")))
        if self.fts:
            self.db.execute("INSERT INTO frames_fts(description, frame_id) VALUES (?,?)",
                            (desc, frame["frame_id"]))
        self.db.commit()

    def add_detection(self, frame_id, ts, d, entity_id, log):
        self.db.execute(
            "INSERT INTO detections(frame_id, ts, kind, label, color, make, model, attrs, action, "
            "zone, entity_id, log) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (frame_id, ts.isoformat(), d.kind, d.label, d.color, d.make, d.model,
             json.dumps(list(d.attrs)), d.action, d.zone, entity_id, log))
        self.db.commit()

    def add_alert(self, a):
        self.db.execute("INSERT OR REPLACE INTO alerts VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (a.alert_id, a.ts.isoformat(), a.rule, a.severity, a.category, a.message,
                         a.recommendation, a.frame_id, a.entity_id, a.zone))
        self.db.commit()

    def upsert_entity(self, e):
        self.db.execute("INSERT OR REPLACE INTO entities VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (e.entity_id, e.name, e.kind, e.label, e.first_seen.isoformat(),
                         e.last_seen.isoformat(), e.sightings, e.entries, e.exits,
                         ", ".join(z for z in e.zones if z)))
        self.db.commit()

    # ---------- queries ----------
    def events_for(self, term: str):
        """Query by object type ('truck'), colour ('blue'), make, model or free phrase."""
        t = term.lower().strip()
        labels = OBJECT_SYNONYMS.get(t)
        if labels:
            q = ",".join("?" * len(labels))
            return self._rows(f"{SELECT_DET} WHERE label IN ({q}) ORDER BY ts", labels)
        like = f"%{t}%"
        return self._rows(f"{SELECT_DET} WHERE color=? OR make=? OR model=? OR attrs LIKE ? "
                          f"OR lower(log) LIKE ? ORDER BY ts", (t, t, t.replace("-", ""), like, like))

    def frames_between(self, start: str, end: str):
        """Query by clock time HH:MM. Wraps past midnight when start > end."""
        def inside(t):
            return start <= t <= end if start <= end else (t >= start or t <= end)

        rows = [r for r in self.all_frames() if inside(r["time"])]
        for r in rows:
            r["detections"] = "; ".join(d["log"] for d in self.detections_for(r["frame_id"]))
        return rows

    def search_text(self, query: str):
        words = re.findall(r"[a-zA-Z0-9]+", query)
        if not words:
            return []
        if self.fts:
            match = " OR ".join(f'"{w}"' for w in words)
            return self._rows(
                "SELECT f.frame_id, substr(f.ts,12,5) AS time, f.zone, f.description "
                "FROM frames_fts JOIN frames f ON f.frame_id = frames_fts.frame_id "
                "WHERE frames_fts MATCH ? ORDER BY bm25(frames_fts) LIMIT 50", (match,))
        clause = " OR ".join("lower(description) LIKE ?" for _ in words)
        return self._rows(f"SELECT frame_id, substr(ts,12,5) AS time, zone, description FROM frames "
                          f"WHERE {clause} LIMIT 50", [f"%{w.lower()}%" for w in words])

    def all_frames(self):
        return self._rows(f"{SELECT_FRAME} ORDER BY ts")

    def detections_for(self, frame_id):
        return self._rows(f"{SELECT_DET} WHERE frame_id=?", (frame_id,))

    def alerts_for(self, frame_id):
        return self._rows("SELECT *, substr(ts,12,5) AS time FROM alerts WHERE frame_id=?", (frame_id,))

    def alerts(self, min_severity="info"):
        from .rules import SEVERITY_RANK
        floor = SEVERITY_RANK.get(min_severity, 0)
        rows = self._rows("SELECT *, substr(ts,12,5) AS time FROM alerts ORDER BY ts")
        return [r for r in rows if SEVERITY_RANK[r["severity"]] >= floor]

    def entities(self):
        return self._rows("SELECT * FROM entities ORDER BY first_seen")

    def max_frame_id(self):
        return self.db.execute("SELECT COALESCE(MAX(frame_id), 0) FROM frames").fetchone()[0]

    def stats(self):
        one = lambda sql: self.db.execute(sql).fetchone()[0]
        return {
            "frames": one("SELECT COUNT(*) FROM frames"),
            "detections": one("SELECT COUNT(*) FROM detections"),
            "alerts": one("SELECT COUNT(*) FROM alerts"),
            "critical": one("SELECT COUNT(*) FROM alerts WHERE severity='critical'"),
            "entities": one("SELECT COUNT(*) FROM entities"),
            "vehicles": one("SELECT COUNT(*) FROM entities WHERE kind='vehicle'"),
            "people": one("SELECT COUNT(*) FROM entities WHERE kind='person'"),
        }
