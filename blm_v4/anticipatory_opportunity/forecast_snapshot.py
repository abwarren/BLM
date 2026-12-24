"""Anticipatory Opportunity Engine — forecast snapshot scaffolding.

This module defines the immutable forecast record shape required by the
directive:

- original forecast
- every subsequent forecast
- timestamp
- model version
- input snapshot reference
- confidence and uncertainty
- predicted direction
- predicted entry zone
- actual execution decision

It exists so the research code can agree on a single forecast contract before
any model is trained or wired.

This is scaffolding only. It does not contain a trained model, does not read
production databases, and does not make live decisions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


class OpportunityDirection(Enum):
    UNDER = "UNDER"
    OVER = "OVER"
    NO_OPPORTUNITY = "NO_OPPORTUNITY"


class ForecastState(Enum):
    WATCH = "WATCH"
    ARMED = "ARMED"
    WAITING = "WAITING"
    ENTER = "ENTER"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    NO_BET = "NO_BET"


@dataclass(frozen=True)
class ForecastSnapshot:
    """One recorded forecast. Immutable by design.

    Fields are frozen so a forecast can be stored and later compared without
    accidental mutation of the original record.
    """

    forecast_id: str
    game_identity: str
    observation_timestamp: str
    model_version: str
    direction: OpportunityDirection
    confidence: float
    uncertainty: float
    predicted_entry_zone: Optional[dict[str, Any]] = None
    predicted_peak: Optional[dict[str, Any]] = None
    predicted_minimum: Optional[dict[str, Any]] = None
    predicted_peak_timing: Optional[dict[str, Any]] = None
    predicted_minimum_timing: Optional[dict[str, Any]] = None
    expected_favourable_movement: Optional[dict[str, Any]] = None
    input_snapshot_ref: Optional[str] = None
    executive_state: ForecastState = ForecastState.WATCH
    notes: Optional[str] = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ForecastRecord:
    """A complete immutable forecast history for one opportunity.

    The directive requires that the original forecast is preserved and never
    overwritten. This record is the research-side container for that history.
    """

    opportunity_id: str
    game_identity: str
    snapshots: tuple[ForecastSnapshot, ...] = field(default_factory=tuple)
    initial_snapshot_index: int = 0
    final_state: ForecastState = ForecastState.WATCH
    executed: bool = False

    def first_forecast(self) -> Optional[ForecastSnapshot]:
        if not self.snapshots:
            return None
        return self.snapshots[self.initial_snapshot_index]

    def latest_snapshot(self) -> Optional[ForecastSnapshot]:
        if not self.snapshots:
            return None
        return self.snapshots[-1]

    def add_snapshot(self, snapshot: ForecastSnapshot) -> ForecastRecord:
        return ForecastRecord(
            opportunity_id=self.opportunity_id,
            game_identity=self.game_identity,
            snapshots=self.snapshots + (snapshot,),
            initial_snapshot_index=self.initial_snapshot_index,
            final_state=self.final_state,
            executed=self.executed,
        )


def no_opportunity_snapshot(
    forecast_id: str,
    game_identity: str,
    observation_timestamp: str,
    model_version: str,
    reason: str = "Insufficient evidence",
    payload: Optional[dict[str, Any]] = None,
) -> ForecastSnapshot:
    """Explicit NO_OPPORTUNITY forecast.

    The engine must be allowed to abstain. This helper makes that case visible
    and testable instead of leaving silence as the absence of a forecast.
    """
    return ForecastSnapshot(
        forecast_id=forecast_id,
        game_identity=game_identity,
        observation_timestamp=observation_timestamp,
        model_version=model_version,
        direction=OpportunityDirection.NO_OPPORTUNITY,
        confidence=0.0,
        uncertainty=1.0,
        executive_state=ForecastState.NO_BET,
        notes=reason,
        payload=payload or {},
    )
