"""BLM V4 — eventual peak / running-minimum VALUE prediction.

Complements ``blm_v4.peak_model`` (which predicts the *progress point* at
which the peak / running minimum occurs) by predicting the *eventual value*
of those extrema, using the committed research models in
``ml/models/peak_runmin_v2/``.

Four distinct targets are served (the primary objective):

- ``predict_eventual_peak_value``      — eventual peak total-line value
- ``predict_peak_progress``            — progress point of the peak
- ``predict_eventual_min_value``       — eventual running-minimum value
- ``predict_min_progress``             — progress point of the minimum

This module is import-safe and fails closed: missing / unreadable model
files yield ``None``.  It does not modify or replace any existing model.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Optional

_V2_DIR = Path(__file__).resolve().parents[1] / "ml" / "models" / "peak_runmin_v2"
_cache: dict[str, Optional[dict]] = {}


def _load(name: str) -> Optional[dict]:
    if name in _cache:
        return _cache[name]
    path = _V2_DIR / name
    try:
        _cache[name] = json.loads(path.read_text())
    except Exception:
        _cache[name] = None
    return _cache[name]


def features_from_series(rows: list[dict]) -> Optional[list[float]]:
    lines = [r.get("live_total_line") for r in rows if r.get("live_total_line") is not None]
    if not lines:
        return None
    last = rows[-1] if rows else {}
    progress = last.get("progress_pct")
    progress = float(progress) if progress is not None else 0.0
    live = float(lines[-1])
    olv = float(lines[0])
    rmax = float(max(lines))
    rmin = float(min(lines))
    pace_gap = last.get("pace_gap")
    pace_gap = float(pace_gap) if pace_gap is not None else 0.0
    proj = last.get("projected_final_total")
    proj = float(proj) if proj is not None else 0.0
    fair = last.get("fair_total")
    fair = float(fair) if fair is not None else 0.0
    return [progress, live, olv, rmax, rmin, pace_gap, proj, fair,
            rmax - olv, live - olv]


def _multiclass(model: dict, feats: list[float]) -> tuple[int, float, list[float]]:
    mean = model["mean"]; std = model["std"]; W = model["weights"]; b = model["bias"]
    x = [(f - m) / (s if s else 1.0) for f, m, s in zip(feats, mean, std)]
    Z = [sum(W[c][i] * x[i] for i in range(len(x))) + b[c] for c in range(len(W))]
    Z = [z - max(Z) for z in Z]
    P = [math.exp(z) for z in Z]
    tot = sum(P)
    P = [p / tot for p in P]
    band = max(range(len(P)), key=lambda i: P[i])
    return band, P[band], P


def _linear(model: dict, feats: list[float]) -> float:
    mean = model["mean"]; std = model["std"]; w = model["weights"]; b = model["bias"]
    x = [(f - m) / (s if s else 1.0) for f, m, s in zip(feats, mean, std)]
    return float(sum(wi * xi for wi, xi in zip(w, x)) + b)


def _midpoint(band: int, edges: list[float]) -> Optional[float]:
    if not edges:
        return None
    if band <= 0:
        gap = (edges[1] - edges[0]) if len(edges) > 1 else 1.0
        return float(edges[0] - gap / 2.0)
    if band >= len(edges):
        gap = (edges[-1] - edges[-2]) if len(edges) > 1 else 1.0
        return float(edges[-1] + gap / 2.0)
    return float((edges[band - 1] + edges[band]) / 2.0)


def predict_eventual_peak_value(rows: list[dict]) -> Optional[dict]:
    model = _load("game_peak_value_band.json")
    if model is None:
        return None
    feats = features_from_series(rows)
    if feats is None:
        return None
    band, prob, probs = _multiclass(model, feats)
    edges = (model.get("value_band_edges") or {}).get("game_peak_value", [])
    estimate = _midpoint(band, edges)

    delta_model = _load("future_peak_delta.json")
    future_peak_value = None
    future_peak_delta = None
    interval = None
    if delta_model is not None:
        raw_delta = _linear(delta_model, feats)
        future_peak_delta = raw_delta
        cur_line = feats[1]
        future_peak_value = cur_line + raw_delta
        q = delta_model.get("interval_quantiles") or {}
        if q:
            interval = {
                "q05": round(cur_line + raw_delta + float(q.get("q05", 0.0)), 2),
                "q10": round(cur_line + raw_delta + float(q.get("q10", 0.0)), 2),
                "q90": round(cur_line + raw_delta + float(q.get("q90", 0.0)), 2),
                "q95": round(cur_line + raw_delta + float(q.get("q95", 0.0)), 2),
            }
    return {
        "peak_value_band": band,
        "peak_value_band_prob": round(prob, 4),
        "peak_value_band_probs": [round(p, 4) for p in probs],
        "peak_value_estimate": (round(estimate, 2) if estimate is not None else None),
        "future_peak_value": (round(future_peak_value, 2) if future_peak_value is not None else None),
        "future_peak_delta": (round(future_peak_delta, 2) if future_peak_delta is not None else None),
        "future_peak_value_interval": interval,
    }


def predict_eventual_min_value(rows: list[dict]) -> Optional[dict]:
    model = _load("game_min_value_band.json")
    if model is None:
        return None
    feats = features_from_series(rows)
    if feats is None:
        return None
    band, prob, probs = _multiclass(model, feats)
    edges = (model.get("value_band_edges") or {}).get("game_min_value", [])
    estimate = _midpoint(band, edges)

    delta_model = _load("future_min_delta.json")
    future_min_value = None
    future_min_delta = None
    interval = None
    if delta_model is not None:
        raw_delta = _linear(delta_model, feats)
        future_min_delta = raw_delta
        cur_line = feats[1]
        future_min_value = cur_line + raw_delta
        q = delta_model.get("interval_quantiles") or {}
        if q:
            interval = {
                "q05": round(cur_line + raw_delta + float(q.get("q05", 0.0)), 2),
                "q10": round(cur_line + raw_delta + float(q.get("q10", 0.0)), 2),
                "q90": round(cur_line + raw_delta + float(q.get("q90", 0.0)), 2),
                "q95": round(cur_line + raw_delta + float(q.get("q95", 0.0)), 2),
            }
    return {
        "min_value_band": band,
        "min_value_band_prob": round(prob, 4),
        "min_value_band_probs": [round(p, 4) for p in probs],
        "min_value_estimate": (round(estimate, 2) if estimate is not None else None),
        "future_min_value": (round(future_min_value, 2) if future_min_value is not None else None),
        "future_min_delta": (round(future_min_delta, 2) if future_min_delta is not None else None),
        "future_min_value_interval": interval,
    }


def predict_peak_progress(rows: list[dict]) -> Optional[dict]:
    """Progress point (band) at which the peak occurs — uses v1 model."""
    try:
        import json as _j
        from pathlib import Path as _P
        p = _P(__file__).resolve().parents[1] / "ml" / "models" / "peak_band_logreg.json"
        m = _j.loads(p.read_text())
    except Exception:
        return None
    feats = features_from_series(rows)
    if feats is None:
        return None
    # v1 uses same 10 features
    band, prob, probs = _multiclass(m, feats)
    return {"peak_progress_band": band, "peak_progress_band_prob": round(prob, 4),
            "peak_progress_band_probs": [round(p, 4) for p in probs]}


def predict_min_progress(rows: list[dict]) -> Optional[dict]:
    """Progress point (band) at which the running minimum occurs."""
    try:
        import json as _j
        from pathlib import Path as _P
        p = _P(__file__).resolve().parents[1] / "ml" / "models" / "running_min_band_logreg.json"
        m = _j.loads(p.read_text())
    except Exception:
        return None
    feats = features_from_series(rows)
    if feats is None:
        return None
    band, prob, probs = _multiclass(m, feats)
    return {"min_progress_band": band, "min_progress_band_prob": round(prob, 4),
            "min_progress_band_probs": [round(p, 4) for p in probs]}


def predict_all(rows: list[dict]) -> dict:
    """Convenience: all four targets in one call."""
    return {
        "eventual_peak_value": predict_eventual_peak_value(rows),
        "peak_progress": predict_peak_progress(rows),
        "eventual_min_value": predict_eventual_min_value(rows),
        "min_progress": predict_min_progress(rows),
    }