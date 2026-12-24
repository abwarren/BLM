# Opportunity Backtest Report — Status Note

- Generated: 2026-12-24
- Status: **not started**
- QA state: **AWAITING_QA**

## Purpose

Build a historical simulation that reconstructs BLM's decisions in timestamp
order, generates forecasts using only information available at that moment, saves
every forecast, monitors subsequent market observations, evaluates entry
conditions, simulates qualifying entries, and compares predictions with actual
subsequent market behavior and settlement outcomes.

## Required measurements

- selected opportunity count
- hit rate
- false-positive rate
- average favourable movement
- maximum adverse movement
- peak value MAE
- minimum value MAE
- timing error
- settlement win rate
- ROI
- opportunities per 100 games

## Required distinctions

- market movement success
- entry execution success
- betting success

These must not be treated as interchangeable.

## Current state

No backtest has been run. This note exists so the deliverable is represented in the
repository. The actual backtest belongs after the data-readiness audit and the
opportunity dataset contract are agreed.
