import re

from .config import ZONES, ZONE_ALIASES
from .models import Detection
from . import llm

COLORS = ["black", "white", "blue", "red", "silver", "grey", "gray", "green",
          "yellow", "orange", "brown"]
MAKES = ["ford", "toyota", "honda", "tesla", "chevrolet", "hyundai", "maruti",
         "tata", "mahindra"]
MODEL_RE = re.compile(r"\b(f-?150|camry|civic|model [3sxy]|silverado|creta|swift|nexon|scorpio)\b")
VEHICLE_WORDS = [("pickup truck", "truck"), ("pickup", "truck"),
                 ("truck", "truck"), ("van", "van"),
                 ("suv", "suv"), ("sedan", "car"), ("hatchback", "car"), ("car", "car"),
                 ("motorcycle", "motorcycle"), ("scooter", "motorcycle"), ("bus", "bus")]
PERSON_RE = re.compile(r"\b(person|man|woman|intruder|pedestrian|people)\b")
HAZARD_WORDS = [("smoke", "smoke"), ("fire", "fire"), ("flames", "fire")]
CLOTHING_RE = re.compile(r"\b(dark|black|white|red|blue|grey|gray|green|yellow) (hoodie|jacket|shirt|coat|cap)\b")
CARRY_RE = re.compile(r"\bcarrying (?:a |an |the )?(\w+)")
ACTIONS = [("climb", "climbing"), ("enter", "entering"), ("leav", "leaving"), ("exit", "leaving"),
           ("park", "parked"), ("stopped", "stopped"), ("standing", "standing"),
           ("loiter", "standing"), ("walk", "walking"), ("running", "running")]


def _first(pairs, text):
    for word, canon in pairs:
        if re.search(rf"\b{word}\b", text):
            return canon
    return None


def _zone(text):
    return _first(ZONE_ALIASES, text) or ""


def _action(text):
    return next((a for stem, a in ACTIONS if stem in text), "present")


def perceive_rules(description: str, default_zone: str) -> list[Detection]:
    """Deterministic parser for text frames. One sentence = one scene clause."""
    dets = []
    for s in re.split(r"(?<=[.!?])\s+", description.lower()):
        if not s.strip():
            continue
        zone = _zone(s) or default_zone  # text names a zone? else trust telemetry
        action = _action(s)
        vehicle = _first(VEHICLE_WORDS, s)
        if vehicle:
            color = next((c for c in COLORS if re.search(rf"\b{c}\b", s)), None)
            make = next((m for m in MAKES if re.search(rf"\b{m}\b", s)), None)
            m = MODEL_RE.search(s)
            dets.append(Detection("vehicle", vehicle, color, make,
                                  m.group(1).replace("-", "") if m else None,
                                  (), action, zone))
        if PERSON_RE.search(s):
            attrs = [f"{c} {g}" for c, g in CLOTHING_RE.findall(s)]
            attrs += [f"carrying {x}" for x in CARRY_RE.findall(s)]
            dets.append(Detection("person", "person", attrs=tuple(attrs),
                                  action=action, zone=zone))
        hazard = _first(HAZARD_WORDS, s)
        if hazard:
            dets.append(Detection("hazard", hazard, zone=zone))
    return dets


LLM_PROMPT = """You are the perception step of a drone security system.
Convert this frame description into JSON detections.

Frame: "{description}"
The drone is over zone: {zone}. Known zones: {zones}.

Return ONLY a JSON list. Each item:
{{"kind": "vehicle|person|hazard", "label": "truck|car|van|suv|motorcycle|bus|person|smoke|fire",
"color": string or null, "make": string or null, "model": string or null,
"attrs": [clothing or carried items], "action": "entering|leaving|parked|stopped|standing|walking|climbing|running|present",
"zone": one of the known zones}}
Return [] if nothing relevant is present."""


def perceive_llm(description: str, default_zone: str) -> list[Detection]:
    c = llm.client()
    if c is None:
        return perceive_rules(description, default_zone)
    msg = c.messages.create(
        model=llm.MODEL, max_tokens=600,
        messages=[{"role": "user", "content": LLM_PROMPT.format(
            description=description, zone=default_zone, zones=", ".join(ZONES))}],
    )
    try:
        items = llm.parse_json(msg.content[0].text)
        return [Detection.from_dict({**i, "zone": i.get("zone") if i.get("zone") in ZONES else default_zone})
                for i in items]
    except Exception:
        return perceive_rules(description, default_zone)


def perceive(description: str, zone: str, mode: str = "rules") -> list[Detection]:
    return perceive_llm(description, zone) if mode == "llm" else perceive_rules(description, zone)
