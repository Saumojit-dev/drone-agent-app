import os

import pytest

from core.pipeline import Pipeline
from core.rules import SEVERITY_RANK
from core.simulator import day_scenario, make_frame


@pytest.fixture(scope="module")
def pipe():
    return Pipeline().run(day_scenario())


def by_rule(p, rule):
    return [a for a in p.alerts if a.rule == rule]


def test_truck_logged_correctly(pipe):
    logs = [r["log"] for r in pipe.index.events_for("truck")]
    assert "Blue Ford F150 spotted at garage, 12:00." in logs


def test_f150_entered_twice(pipe):
    f150 = next(e for e in pipe.memory.entities.values() if e.name == "Blue Ford F150")
    assert (f150.entries, f150.exits) == (2, 1)


def test_alert_raised_at_midnight_for_loitering(pipe):
    a = by_rule(pipe, "loitering")
    assert len(a) == 1  # cooldown stops repeats at 00:03
    assert a[0].message == "Person loitering at main gate, 00:01."
    assert a[0].severity == "critical"


def test_intruder_tracked_as_one_person_across_zones(pipe):
    assert len(by_rule(pipe, "night_presence")) == 1  # gate and fence = same entity
    breach = by_rule(pipe, "perimeter_breach")
    assert breach and breach[0].zone == "east fence"


def test_link_loss_escalates_after_breach(pipe):
    assert by_rule(pipe, "link_lost")[0].severity == "critical"


def test_safety_alerts(pipe):
    assert by_rule(pipe, "hazard")[0].zone == "shed"
    assert len(by_rule(pipe, "low_battery")) == 1


def test_no_false_alarms_in_daytime(pipe):
    day = [a for a in pipe.alerts if 7 <= a.ts.hour < 21]
    assert all(SEVERITY_RANK[a.severity] <= 1 for a in day)
    assert not any("F150" in a.message for a in pipe.alerts)  # owner's truck never alerts


def test_query_by_time_wraps_midnight(pipe):
    rows = pipe.index.frames_between("23:55", "00:05")
    assert [r["time"] for r in rows] == ["23:58", "00:00", "00:01", "00:03"]


def test_query_by_object_uses_synonyms(pipe):
    assert len(pipe.index.events_for("pickup")) == len(pipe.index.events_for("truck")) == 5


def test_dynamic_frame_unknown_car_at_night(pipe):
    out = pipe.process(make_frame(99, "01:30", "main gate", "Black sedan entering through the main gate.",
                                  battery=90, after=pipe.last_ts))
    assert [a.rule for a in out["alerts"]] == ["unknown_vehicle"]
    assert out["alerts"][0].severity == "high"


def test_change_gate_skips_duplicate_frames():
    p = Pipeline()
    desc = "Blue Ford F150 pickup truck parked at the garage."
    p.process(make_frame(1, "10:00", "garage", desc))
    p.process(make_frame(2, "10:01", "garage", desc))
    assert (p.perception_calls, p.frames_gated) == (1, 1)


@pytest.mark.skipif(not os.getenv("ANTHROPIC_API_KEY"), reason="needs API key")
def test_llm_perception_gives_same_alerts_as_rules():
    rules = {(a.rule, a.severity) for a in Pipeline("rules").run(day_scenario()).alerts}
    llm = {(a.rule, a.severity) for a in Pipeline("llm").run(day_scenario()).alerts}
    assert rules == llm
