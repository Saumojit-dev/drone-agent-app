"""Usage: python scripts/extract_frames.py clip.mp4 --every 2 --start 2026-12-09T23:50:00"""
import argparse
import base64
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import llm
from core.config import ZONES

PROMPT = """You are the perception module of a drone security system watching a property from above.
Return ONLY JSON:
{"description": "<one factual sentence for a security log>",
 "detections": [{"kind": "vehicle|person|hazard",
   "label": "car|truck|van|suv|motorcycle|bus|person|smoke|fire",
   "color": "<colour or null>", "make": null, "model": null,
   "attrs": ["<clothing or carried item>"],
   "action": "entering|leaving|parked|moving|standing|walking|climbing|present"}]}
List only what is clearly visible. Do not guess makes or models unless legible."""

PATROL = ["main gate", "driveway", "garage", "front door", "back yard", "shed", "east fence"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--every", type=float, default=2.0, help="sample every N seconds")
    ap.add_argument("--diff", type=float, default=6.0, help="skip frames whose mean pixel change is below this")
    ap.add_argument("--start", default="2026-12-09T23:50:00", help="property clock time of the first frame")
    ap.add_argument("--scale", type=float, default=1.0, help="property seconds per video second")
    a = ap.parse_args()

    client = llm.client()
    assert client, "Set ANTHROPIC_API_KEY first"
    cap = cv2.VideoCapture(a.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    step = max(1, int(fps * a.every))
    start = datetime.fromisoformat(a.start)
    out_dir = Path("data/frames")
    out_dir.mkdir(parents=True, exist_ok=True)

    frames, prev, n, kept, skipped = [], None, 0, 0, 0
    while True:
        ok, img = cap.read()
        if not ok:
            break
        if n % step == 0:
            small = cv2.cvtColor(cv2.resize(img, (64, 36)), cv2.COLOR_BGR2GRAY).astype("float32")
            if prev is not None and np.abs(small - prev).mean() < a.diff:
                skipped += 1
            else:
                prev, kept = small, kept + 1
                thumb = cv2.resize(img, (480, int(img.shape[0] * 480 / img.shape[1])))
                path = out_dir / f"{kept:04d}.jpg"
                cv2.imwrite(str(path), thumb)
                _, buf = cv2.imencode(".jpg", thumb)
                msg = client.messages.create(
                    model=llm.VISION_MODEL, max_tokens=700,
                    messages=[{"role": "user", "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                     "data": base64.b64encode(buf).decode()}},
                        {"type": "text", "text": PROMPT}]}])
                try:
                    parsed = llm.parse_json(msg.content[0].text)
                except Exception:
                    parsed = {"description": msg.content[0].text[:200], "detections": []}
                zone = PATROL[(kept // 5) % len(PATROL)]
                x, y = ZONES[zone]
                ts = start + timedelta(seconds=n / fps * a.scale)
                frames.append({"frame_id": kept, "ts": ts.isoformat(timespec="seconds"),
                               "description": parsed.get("description", ""),
                               "detections": parsed.get("detections", []), "image": str(path),
                               "telemetry": {"x": x, "y": y, "alt": 40,
                                             "battery": max(20, 100 - kept * 0.5), "link": "ok"}})
                print(f"[{kept}] {frames[-1]['ts'][11:19]} {frames[-1]['description']}")
        n += 1
    Path("data/real_video.json").write_text(json.dumps(frames, indent=1))
    print(f"Sampled {kept + skipped}, captioned {kept}, skipped {skipped} near-duplicates")


if __name__ == "__main__":
    main()
