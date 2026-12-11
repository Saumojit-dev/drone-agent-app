import json
import re

from . import llm
from .index import OBJECT_SYNONYMS
from .rules import SEVERITY_RANK

TOOLS = [
    {"name": "events_for_object",
     "description": "All detections of an object type, colour, make or model, e.g. 'truck', 'person', 'blue', 'f150'.",
     "input_schema": {"type": "object", "properties": {"term": {"type": "string"}}, "required": ["term"]}},
    {"name": "frames_between",
     "description": "Frames with their detections between two clock times HH:MM. Wraps past midnight.",
     "input_schema": {"type": "object", "properties": {"start": {"type": "string"}, "end": {"type": "string"}},
                      "required": ["start", "end"]}},
    {"name": "search_frames",
     "description": "Full-text search over frame descriptions.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "list_alerts",
     "description": "Alerts in time order, optionally filtered by minimum severity (info, low, medium, high, critical).",
     "input_schema": {"type": "object", "properties": {"min_severity": {"type": "string"}}}},
    {"name": "list_entities",
     "description": "Every tracked vehicle, person and hazard with first/last seen, sightings, gate entries and exits.",
     "input_schema": {"type": "object", "properties": {}}},
]

SYSTEM = """You are a security analyst for a property watched by a docked drone.
Answer only from tool results; never invent sightings. Cite times as HH:MM.
If the data does not show something, say so. Keep answers short and concrete.
When there is a risk, end with one recommended action for the owner."""


class Agent:
    def __init__(self, index):
        self.index = index

    def run_tool(self, name, args):
        ix = self.index
        if name == "events_for_object":
            return ix.events_for(args["term"])
        if name == "frames_between":
            return ix.frames_between(args["start"], args["end"])
        if name == "search_frames":
            return ix.search_text(args["query"])
        if name == "list_alerts":
            return ix.alerts(args.get("min_severity", "info"))
        if name == "list_entities":
            return ix.entities()
        return {"error": f"unknown tool {name}"}

    def ask(self, question, history=None):
        """Returns (answer, trace). trace lists the tool calls, shown in the UI."""
        c = llm.client()
        if c is None:
            return self._offline(question)
        messages = list(history or []) + [{"role": "user", "content": question}]
        trace = []
        for _ in range(6):
            resp = c.messages.create(model=llm.MODEL, max_tokens=1000, system=SYSTEM,
                                     tools=TOOLS, messages=messages)
            if resp.stop_reason != "tool_use":
                return "".join(b.text for b in resp.content if b.type == "text"), trace
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for b in resp.content:
                if b.type == "tool_use":
                    out = self.run_tool(b.name, b.input)
                    trace.append({"tool": b.name, "input": b.input,
                                  "rows": len(out) if isinstance(out, list) else 1})
                    results.append({"type": "tool_result", "tool_use_id": b.id,
                                    "content": json.dumps(out, default=str)[:12000]})
            messages.append({"role": "user", "content": results})
        return "I ran out of tool calls before finishing.", trace

    def _offline(self, q):
        """Keyword router used when no API key is set, so the demo never breaks."""
        ql, ix = q.lower(), self.index
        m = re.search(r"(\d{1,2}:\d{2}).*?(\d{1,2}:\d{2})", ql)
        if m:
            s, e = (x.zfill(5) for x in m.groups())
            rows = ix.frames_between(s, e)
            return ("\n".join(f"- {r['time']} @ {r['zone']}: {r['description']}" for r in rows)
                    or "No frames in that window."), [{"tool": "frames_between", "input": {"start": s, "end": e}}]
        if any(w in ql for w in ("alert", "should", "recommend", "do now", "right now")):
            rows = ix.alerts("medium" if "should" in ql or "recommend" in ql else "info")
            return ("\n".join(f"- [{r['severity'].upper()}] {r['message']} → {r['recommendation']}" for r in rows)
                    or "No alerts."), [{"tool": "list_alerts"}]
        if any(w in ql for w in ("objects", "how many", "entities", "what was seen", "who")):
            lines = []
            for r in ix.entities():
                line = f"- {r['name']}: seen {r['sightings']}x between {r['first_seen'][11:16]} and {r['last_seen'][11:16]}"
                if r["entries"]:
                    line += f", entered {r['entries']}x"
                lines.append(line)
            return "\n".join(lines) or "Nothing tracked yet.", [{"tool": "list_entities"}]
        for word in re.findall(r"[a-z0-9]+", ql):
            if word in OBJECT_SYNONYMS or word in ("blue", "white", "black", "red", "ford", "f150"):
                rows = ix.events_for(word)
                if rows:
                    return "\n".join(f"- {r['log']}" for r in rows), [{"tool": "events_for_object", "input": {"term": word}}]
        rows = ix.search_text(q)
        return ("\n".join(f"- {r['time']} @ {r['zone']}: {r['description']}" for r in rows)
                or "I found nothing about that in the index."), [{"tool": "search_frames", "input": {"query": q}}]


def summarize(index) -> str:
    """One-sentence summary of the whole video for the owner."""
    st, alerts = index.stats(), index.alerts()
    c = llm.client()
    if c:
        facts = {"stats": st,
                 "entities": [{k: e[k] for k in ("name", "sightings", "entries", "first_seen", "last_seen")}
                              for e in index.entities()],
                 "alerts": [f"[{a['severity']}] {a['message']}" for a in alerts]}
        r = c.messages.create(model=llm.MODEL, max_tokens=120,
                              messages=[{"role": "user", "content":
                                         "Write ONE sentence (max 35 words) summarising this drone security footage for the "
                                         "property owner. Lead with the most serious event. Facts:\n" + json.dumps(facts, default=str)}])
        return r.content[0].text.strip()
    top = max(alerts, key=lambda a: SEVERITY_RANK[a["severity"]])["message"] if alerts else "none"
    return (f"{st['frames']} frames reviewed: {st['vehicles']} vehicles and {st['people']} people tracked, "
            f"{st['alerts']} alerts raised; most serious: {top}")
