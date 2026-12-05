"""Live-slate freshness is a first-class health component.

The slate file is what the board shows; the collector tick can be healthy
while the publish path is wedged.  These tests pin the boundaries (30 s
stale, 60 s stopped), the missing-file state, and that a red slate produces
exactly one ``slate:red`` alert after the confirmation cycles.
"""
from __future__ import annotations

import json
import os
import time

import pytest

from blm_v4.monitoring.alerts import AlertTracker
from blm_v4.monitoring.health import (DEFAULT_SLATE_PATH, Inputs, evaluate,
                                      probe_slate)


def _comps(report):
    return {c["key"]: c for c in report["components"]}


def _slate(age_s: float) -> dict:
    return {"ok": True, "age_s": age_s, "tick": 7, "games": 5, "error": None}


@pytest.mark.parametrize("age,state,color", [
    (0.0, "LIVE", "GREEN"),
    (29.9, "LIVE", "GREEN"),
    (30.1, "STALE", "YELLOW"),
    (59.9, "STALE", "YELLOW"),
    (60.1, "STOPPED", "RED"),
    (600.0, "STOPPED", "RED"),
])
def test_slate_age_boundaries(age, state, color):
    report = evaluate(Inputs(now=time.time(), slate=_slate(age)))
    slate = _comps(report)["slate"]
    assert (slate["state"], slate["color"]) == (state, color)
    assert slate["metrics"]["slate_age_s"] == pytest.approx(age, abs=0.2)
    assert slate["metrics"]["games"] == 5


def test_missing_slate_is_red():
    report = evaluate(Inputs(now=time.time(), slate={
        "ok": False, "age_s": None, "error": "FileNotFoundError: nope"}))
    slate = _comps(report)["slate"]
    assert (slate["state"], slate["color"]) == ("MISSING", "RED")
    assert "FileNotFoundError" in slate["detail"]


def test_probe_slate_reads_tick_and_games(tmp_path):
    p = tmp_path / "live_slate.json"
    p.write_text(json.dumps({"tick": 12, "games": [{"source_game_id": "1"}]}))
    out = probe_slate(str(p))
    assert out["ok"] is True
    assert out["tick"] == 12 and out["games"] == 1
    assert out["age_s"] < 5.0

    old = time.time() - 120
    os.utime(p, (old, old))
    assert probe_slate(str(p))["age_s"] >= 100


def test_probe_slate_missing_file_is_not_ok(tmp_path):
    out = probe_slate(str(tmp_path / "absent.json"))
    assert out["ok"] is False and out["error"]


def test_red_slate_fires_exactly_one_alert():
    t = AlertTracker(confirm_cycles=2)
    report = evaluate(Inputs(now=time.time(), slate=_slate(120.0)))
    assert t.observe(report, 1000.0) == []          # first sighting: pending
    emitted = [e for e in t.observe(report, 1015.0)  # confirmed
               if e["key"].startswith("slate:")]
    assert [e["key"] for e in emitted] == ["slate:red"]
    assert emitted[0]["severity"] == "critical"
    assert t.observe(report, 1030.0) == []          # no duplicate
    # recovery closes it on the first clean cycle
    clean = evaluate(Inputs(now=time.time(), slate=_slate(5.0)))
    recovered = t.observe(clean, 1045.0)
    assert [e["event"] for e in recovered] == ["RECOVERY"]


def test_default_slate_path_is_the_collector_output():
    assert DEFAULT_SLATE_PATH.endswith("blm_v4/state/live_slate.json")
