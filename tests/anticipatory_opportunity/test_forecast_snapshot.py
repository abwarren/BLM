"""First tests for the anticipatory opportunity forecast snapshot scaffolding.

These tests cover the directive's forecast-persistence requirements, not a
trained model: immutable records, preserved first forecast, explicit
NO_OPPORTUNITY case, and the engine state vocabulary.
"""

from __future__ import annotations

import pytest

from blm_v4.anticipatory_opportunity.forecast_snapshot import (
    ForecastRecord,
    ForecastSnapshot,
    ForecastState,
    OpportunityDirection,
    no_opportunity_snapshot,
)


def _snap(
    *,
    forecast_id: str = "f1",
    game_identity: str = "PokerBet:32007819",
    observation_timestamp: str = "2026-12-24T12:00:00.000Z",
    model_version: str = "anticipatory-v0.0.0-research",
    direction: OpportunityDirection = OpportunityDirection.UNDER,
    confidence: float = 0.6,
    uncertainty: float = 0.4,
    executive_state: ForecastState = ForecastState.WATCH,
) -> ForecastSnapshot:
    return ForecastSnapshot(
        forecast_id=forecast_id,
        game_identity=game_identity,
        observation_timestamp=observation_timestamp,
        model_version=model_version,
        direction=direction,
        confidence=confidence,
        uncertainty=uncertainty,
        executive_state=executive_state,
    )


def test_no_opportunity_snapshot_is_explicit() -> None:
    snap = no_opportunity_snapshot(
        forecast_id="f0",
        game_identity="PokerBet:32007819",
        observation_timestamp="2026-12-24T12:00:00.000Z",
        model_version="anticipatory-v0.0.0-research",
        reason="Not enough evidence yet",
    )
    assert snap.direction == OpportunityDirection.NO_OPPORTUNITY
    assert snap.confidence == 0.0
    assert snap.uncertainty == 1.0
    assert snap.executive_state == ForecastState.NO_BET
    assert snap.notes == "Not enough evidence yet"


def test_forecast_snapshot_is_immutable() -> None:
    snap = _snap()
    with pytest.raises(AttributeError):
        snap.confidence = 0.9  # type: ignore[attr-defined]


def test_forecast_record_preserves_first_forecast() -> None:
    first = _snap(confidence=0.5, uncertainty=0.5)
    second = _snap(confidence=0.7, uncertainty=0.3)
    record = ForecastRecord(
        opportunity_id="o1",
        game_identity="PokerBet:32007819",
        snapshots=(first,),
        final_state=ForecastState.WATCH,
    )
    updated = record.add_snapshot(second)
    assert updated.first_forecast() is first
    assert updated.latest_snapshot() is second
    assert updated.first_forecast().confidence == 0.5


def test_forecast_record_empty_is_allowed() -> None:
    record = ForecastRecord(
        opportunity_id="o_empty",
        game_identity="PokerBet:32007819",
    )
    assert record.first_forecast() is None
    assert record.latest_snapshot() is None


def test_state_vocabulary_matches_directive() -> None:
    expected = {
        ForecastState.WATCH,
        ForecastState.ARMED,
        ForecastState.WAITING,
        ForecastState.ENTER,
        ForecastState.CANCELLED,
        ForecastState.EXPIRED,
        ForecastState.NO_BET,
    }
    assert expected == {
        ForecastState.WATCH,
        ForecastState.ARMED,
        ForecastState.WAITING,
        ForecastState.ENTER,
        ForecastState.CANCELLED,
        ForecastState.EXPIRED,
        ForecastState.NO_BET,
    }


def test_direction_vocabulary_includes_no_opportunity() -> None:
    assert OpportunityDirection.NO_OPPORTUNITY.value == "NO_OPPORTUNITY"
