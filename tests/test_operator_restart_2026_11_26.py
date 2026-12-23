"""The OPERATOR RESTART button: cooldown, in-flight refusal, audit-before-restart."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from fastapi import HTTPException

import blm_v4.betting.api as api
from blm_v4.betting.config import BettingConfig


class FakeStore:
    def __init__(self, *, last_restart="", counts=None):
        self.cfg = {"last_restart_utc": last_restart}
        self.counts = counts or {}
        self.audits = []

    def get_config(self, key, default=""):
        return self.cfg.get(key, default)

    def set_config(self, key, value):
        self.cfg[key] = value

    def audit(self, event, **kw):
        self.audits.append((event, kw))

    def today_status_counts(self):
        return {"verifiable": True, "counts": self.counts}


@pytest.fixture
def wired(monkeypatch):
    spawned = []
    store = FakeStore()
    monkeypatch.setattr(api, "_store", store)
    monkeypatch.setattr(api, "_cfg", BettingConfig(dry_run=False))
    monkeypatch.setattr(api.subprocess, "Popen",
                        lambda *a, **kw: spawned.append((a, kw)))
    return store, spawned


def test_restart_is_refused_inside_the_cooldown(wired):
    store, spawned = wired
    store.cfg["last_restart_utc"] = "2099-01-01T00:00:00Z"   # "just now"
    with pytest.raises(HTTPException) as err:
        api.betting_restart()
    assert err.value.status_code == 429
    assert not spawned


def test_restart_is_refused_while_an_execution_is_in_flight(wired):
    store, spawned = wired
    store.counts = {"PENDING": 1, "SUBMITTING": 1}
    with pytest.raises(HTTPException) as err:
        api.betting_restart()
    assert err.value.status_code == 409
    assert "2 executions in flight" in err.value.detail
    assert not spawned


def test_restart_audits_then_issues_a_detached_restart(wired):
    store, spawned = wired
    out = api.betting_restart()
    assert out["restarting"] is True
    assert store.cfg["last_restart_utc"]
    assert store.audits and store.audits[0][0] == "operator_restart"
    assert len(spawned) == 1
    args, kw = spawned[0]
    assert args[0] == ["systemctl", "--user", "restart", "blm-server"]
    assert kw.get("start_new_session") is True


def test_a_corrupt_cooldown_stamp_does_not_block_the_button(wired):
    store, spawned = wired
    store.cfg["last_restart_utc"] = "not-a-timestamp"
    out = api.betting_restart()
    assert out["restarting"] is True and len(spawned) == 1


def test_settled_and_accepted_rows_do_not_count_as_in_flight(wired):
    store, spawned = wired
    store.counts = {"SUBMITTED": 3, "ACCEPTED": 2, "REJECTED": 1}
    out = api.betting_restart()
    assert out["restarting"] is True and len(spawned) == 1
