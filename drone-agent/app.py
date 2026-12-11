import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Drone Security Analyst", page_icon="🛰", layout="wide")

try:  # Streamlit Cloud secrets -> environment
    for k in ("ANTHROPIC_API_KEY", "CLAUDE_MODEL"):
        if k in st.secrets:
            os.environ[k] = st.secrets[k]
except Exception:
    pass

from core.config import ZONES
from core.pipeline import Pipeline
from core.simulator import day_scenario, make_frame
from core.agent import Agent, summarize

SEV = {"critical": "#e5484d", "high": "#f76b15", "medium": "#ffb224", "low": "#3e63dd", "info": "#8b8d98"}
st.markdown("""<style>
.alert{border-left:6px solid var(--c);padding:.6rem .9rem;margin:.45rem 0;border-radius:8px;background:rgba(127,127,127,.09)}
.alert b{color:var(--c)} .muted{opacity:.72;font-size:.86rem}
.frame{font-family:monospace;background:rgba(127,127,127,.09);padding:.7rem;border-radius:8px}
</style>""", unsafe_allow_html=True)


def alert_card(a):
    c = SEV[a["severity"]]
    st.markdown(f'<div class="alert" style="--c:{c}"><b>{a["severity"].upper()}</b> · {a["category"]} · '
                f'{a["time"]}<br>{a["message"]}<br><span class="muted">→ {a["recommendation"]}</span></div>',
                unsafe_allow_html=True)


REAL = Path("data/real_video.json")


def load_frames(source):
    return day_scenario() if source == "Simulated day" else json.loads(REAL.read_text())


has_key = bool(os.getenv("ANTHROPIC_API_KEY"))
with st.sidebar:
    st.title("🛰 Drone Security Analyst")
    source = st.radio("Input", ["Simulated day"] + (["Real drone clip"] if REAL.exists() else []))
    mode = st.radio("Perception", ["rules", "llm"], disabled=not has_key,
                    format_func=lambda m: "Rule parser" if m == "rules" else "Claude")
    st.caption("Claude connected" if has_key else "Offline mode: rule-based answers")
    rerun = st.button("Re-run pipeline", use_container_width=True)

key = (source, mode)
if rerun or st.session_state.get("key") != key:
    with st.spinner("Processing frames..."):
        st.session_state.pipe = Pipeline(perception=mode).run(load_frames(source))
    st.session_state.update(key=key, chat=[], summary=None)

pipe = st.session_state.pipe
ix, agent = pipe.index, Agent(pipe.index)

overview, replay, index_tab, ask, inject = st.tabs(
    ["Overview", "Frame replay", "Frame index", "Ask the agent", "Inject a frame"])

with overview:
    s = ix.stats()
    c = st.columns(5)
    c[0].metric("Frames", s["frames"])
    c[1].metric("Perception calls", pipe.perception_calls,
                help=f"{pipe.frames_gated} frames skipped by the change gate")
    c[2].metric("Entities tracked", s["entities"])
    c[3].metric("Alerts", s["alerts"])
    c[4].metric("Critical", s["critical"])
    if st.button("✨ Summarise the video"):
        st.session_state.summary = summarize(ix)
    if st.session_state.summary:
        st.info(st.session_state.summary)
    left, right = st.columns(2)
    with left:
        st.subheader("Alerts")
        for a in reversed(ix.alerts()):
            alert_card(a)
    with right:
        st.subheader("Activity log")
        st.dataframe(pd.DataFrame([{"time": t.strftime("%H:%M"), "event": l} for t, l in pipe.logs]),
                     hide_index=True, use_container_width=True, height=460)
    st.subheader("Tracked entities (memory across the whole video)")
    ents = ix.entities()
    if ents:
        df = pd.DataFrame(ents)
        df["first_seen"], df["last_seen"] = df["first_seen"].str[11:16], df["last_seen"].str[11:16]
        st.dataframe(df[["entity_id", "name", "first_seen", "last_seen", "sightings", "entries", "exits", "zones"]],
                     hide_index=True, use_container_width=True)

with replay:
    frames = ix.all_frames()
    i = st.select_slider("Frame", options=list(range(len(frames))),
                         format_func=lambda k: f"{frames[k]['time']} · #{frames[k]['frame_id']}")
    f = frames[i]
    a, b = st.columns([3, 2])
    with a:
        if f.get("image") and Path(f["image"]).exists():
            st.image(f["image"], use_container_width=True)
        st.markdown(f'<div class="frame">Frame {f["frame_id"]}: {f["description"]}<br>'
                    f'Time {f["time"]}, location: {f["zone"]}</div>', unsafe_allow_html=True)
        st.markdown("**Detections**")
        dets = ix.detections_for(f["frame_id"])
        st.dataframe(pd.DataFrame(dets)[["entity_id", "kind", "label", "color", "action", "zone", "log"]]
                     if dets else pd.DataFrame(), hide_index=True, use_container_width=True)
        for al in ix.alerts_for(f["frame_id"]):
            alert_card(al)
    with b:
        m = st.columns(3)
        m[0].metric("Battery", f"{f['battery']:.0f}%")
        m[1].metric("Altitude", f"{f['alt']:.0f} m")
        m[2].metric("Link", f["link"])
        pts = [{"x": x, "y": y, "what": "zone"} for x, y in ZONES.values()]
        pts.append({"x": f["x"], "y": f["y"], "what": "drone"})
        st.scatter_chart(pd.DataFrame(pts), x="x", y="y", color="what", height=300)
        st.caption("Site map (metres from dock). Zone is resolved from telemetry position.")

with index_tab:
    how = st.radio("Query by", ["Object", "Time window", "Text search"], horizontal=True)
    if how == "Object":
        rows = ix.events_for(st.text_input("Object, colour, make or model", "truck"))
    elif how == "Time window":
        c1, c2 = st.columns(2)
        rows = ix.frames_between(c1.text_input("From (HH:MM)", "23:55"), c2.text_input("To (HH:MM)", "00:10"))
    else:
        rows = ix.search_text(st.text_input("Search frame descriptions", "gate"))
    st.caption(f"{len(rows)} results")
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

with ask:
    st.caption("The agent answers only through queries on the frame index. Open 'Tool calls' to see what it looked up.")
    examples = ["What objects were in the video?", "Show all truck events",
                "How many times did the blue F150 enter?", "What happened between 23:55 and 00:10?",
                "What should the owner do right now?"]
    pending = None
    cols = st.columns(len(examples))
    for n, ex in enumerate(examples):
        if cols[n].button(ex, key=f"ex{n}", use_container_width=True):
            pending = ex
    with st.form("ask", clear_on_submit=True):
        q = st.text_input("Ask a question or a follow-up")
        sent = st.form_submit_button("Ask")
    question = q if sent and q else pending
    if question:
        hist = []
        for turn in st.session_state.chat[-4:]:
            hist += [{"role": "user", "content": turn["q"]},
                     {"role": "assistant", "content": turn["a"]}]
        with st.spinner("Checking the index..."):
            answer, trace = agent.ask(question, hist)
        st.session_state.chat.append({"q": question, "a": answer, "trace": trace})
    for turn in reversed(st.session_state.chat):
        with st.chat_message("user"):
            st.write(turn["q"])
        with st.chat_message("assistant"):
            st.markdown(turn["a"])
            if turn["trace"]:
                with st.expander("Tool calls"):
                    st.json(turn["trace"])

with inject:
    st.caption("Send a new frame to the running agent. It uses the memory built so far, so context matters.")
    with st.form("inject"):
        c1, c2 = st.columns(2)
        t = c1.text_input("Time (HH:MM)", "01:30")
        zone = c2.selectbox("Drone position (zone)", list(ZONES), index=list(ZONES).index("main gate"))
        desc = st.text_area("Frame description", "Black sedan entering through the main gate.")
        c3, c4 = st.columns(2)
        battery = c3.slider("Battery %", 0, 100, 80)
        link = c4.selectbox("Video link", ["ok", "lost"])
        go = st.form_submit_button("Send frame")
    if go:
        out = pipe.process(make_frame(ix.max_frame_id() + 1, t, zone, desc, battery, link, after=pipe.last_ts))
        for line in out["logs"]:
            st.write("📝", line)
        for al in out["alerts"]:
            alert_card(al.to_row())
        if not out["alerts"]:
            st.success("No alert: nothing in this frame breaks a rule.")
