"""BET CLASSES — PREMIUM / STANDARD / BASE, derived from SETTLED cohort performance.

Operator directive 2026-11-26: the stake size is a property of the bracket, and the
bracket is a property of the cohort's measured win rate:

    PREMIUM   win rate >= 85%   2.5 units
    STANDARD  win rate >= 70%   2.0 units
    BASE      win rate <  70%   1.0 units

Two guards make the label honest instead of flattering:

* SAMPLE FLOOR — a cohort with fewer than ``bet_class_min_n`` settled bets is capped
  at BASE, so a 7-bet cell at 100% can never mint a PREMIUM stake.
* BREAK-EVEN FLOOR — a cohort whose win rate does not beat the price's own break-even
  (100 / price, plus an optional margin) is NOT BET AT ALL.  The floor applies to BASE
  as well, which is the point: a 1-unit stake on a 54.6% cell at a 1.80 price loses
  money at a fixed rate, just more slowly.

Pure functions only — no DB, no network.  The measured inputs (n, wins) come from
``blm_v4.betting.class_perf``; this module never reads a table itself.
"""
from __future__ import annotations

import math
from typing import Any, Optional

PREMIUM_PLUS = "PREMIUM_PLUS"      # two independent cohorts both earn PREMIUM
PREMIUM = "PREMIUM"
STANDARD = "STANDARD"
BASE = "BASE"
NO_BET = "NO_BET"
CLASSES = (PREMIUM_PLUS, PREMIUM, STANDARD, BASE, NO_BET)

#: Defaults.  Persisted overrides live in ``betting_config`` (operator-editable) and
#: are read through :func:`config_from`; every key has the ``bet_class_`` prefix.
DEFAULTS: dict[str, Any] = {
    "bet_class_staking_enabled": 1,     # 0 disables every multiplier (back to 1u)
    "bet_class_premium_min_wr": 85.0,
    "bet_class_standard_min_wr": 70.0,
    "bet_class_premium_units": 2.5,
    "bet_class_premium_plus_units": 3.5,      # operator-editable
    "bet_class_premium_plus_min_sources": 2,  # cohorts that must both earn PREMIUM
    "bet_class_standard_units": 2.0,
    "bet_class_base_units": 1.0,
    "bet_class_min_n": 100,             # below this a cohort cannot exceed BASE
    "bet_class_floor_enabled": 1,       # refuse when the cohort loses to break-even
    "bet_class_floor_margin_pp": 0.0,   # extra percentage points required over break-even
    "bet_class_basis": "marginal",      # marginal (exclusive) | cumulative
    "bet_class_z_enabled": 0,           # 1 = TC-Z may earn a bracket (Phase 2)
    # z-band taxonomy (operator 2026-11-26): z decides the band, WR only qualifies
    "bet_class_z_premium_plus": 2.0,    # z at/above this AND TC-X -> PREMIUM+
    "bet_class_z_premium": 2.0,         # z at/above this (no TC-X)  -> PREMIUM
    "bet_class_z_standard": 1.5,        # z at/above this            -> STANDARD
    "bet_class_z_base": 1.0,            # z at/above this            -> BASE
    "bet_class_tcx_code": "TC-X",
    "bet_class_window_days": 30,
}

# refusal / provenance vocabulary (stable strings, auditable in the ledger)
R_SAMPLE_FLOOR = "class_sample_floor"
R_BELOW_BREAKEVEN = "class_below_breakeven"
R_NO_PERF = "class_perf_missing"


def _f(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def config_from(get) -> dict[str, Any]:
    """Resolve the class configuration from a ``key -> value`` getter.

    ``get`` is ``store.get_config``-shaped (returns a string or None).  An absent or
    unparseable value falls back to ``DEFAULTS``; a corrupt value never widens a
    bracket (the default is the stricter reading for every threshold except units,
    which are bounded by the per-bet cap downstream).
    """
    cfg = dict(DEFAULTS)
    for key, default in DEFAULTS.items():
        raw = None
        try:
            raw = get(key)
        except TypeError:
            try:
                raw = get(key, None)      # store.get_config(key, default)-shaped
            except Exception:
                raw = None
        except Exception:
            raw = None
        if raw is None or raw == "":
            continue
        if isinstance(default, str):
            cfg[key] = str(raw)
        else:
            val = _f(raw)
            if val is not None:
                cfg[key] = val
    cfg["bet_class_basis"] = str(cfg["bet_class_basis"]).lower()
    if cfg["bet_class_basis"] not in ("marginal", "cumulative"):
        cfg["bet_class_basis"] = "marginal"
    cfg["bet_class_staking_enabled"] = bool(int(cfg["bet_class_staking_enabled"]))
    cfg["bet_class_floor_enabled"] = bool(int(cfg["bet_class_floor_enabled"]))
    cfg["bet_class_z_enabled"] = bool(int(cfg["bet_class_z_enabled"]))
    return cfg


def breakeven_wr(price: Any) -> Optional[float]:
    """The win rate a two-way UNDER at ``price`` needs to break even, in percent."""
    p = _f(price)
    return (100.0 / p) if p and p > 1.0 else None


def wilson_lb(wins: int, n: int, z: float = 1.96) -> Optional[float]:
    """Lower bound of the 95% Wilson interval, in percent (None when n == 0)."""
    if n <= 0:
        return None
    p = max(0.0, min(1.0, wins / n))
    d = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / d
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / d
    return 100.0 * max(0.0, centre - half)


def bracket_for(wr: Optional[float], n: int, cfg: dict) -> tuple[str, float, Optional[str]]:
    """(class, units, refusal) for one cohort's measured win rate.

    The sample floor is checked FIRST: a thin cohort is BASE whatever its win rate.
    """
    if wr is None:
        return BASE, float(cfg["bet_class_base_units"]), R_NO_PERF
    units = {PREMIUM: float(cfg["bet_class_premium_units"]),
             STANDARD: float(cfg["bet_class_standard_units"]),
             BASE: float(cfg["bet_class_base_units"])}
    if n < int(cfg["bet_class_min_n"]):
        return BASE, units[BASE], R_SAMPLE_FLOOR
    if wr >= float(cfg["bet_class_premium_min_wr"]):
        return PREMIUM, units[PREMIUM], None
    if wr >= float(cfg["bet_class_standard_min_wr"]):
        return STANDARD, units[STANDARD], None
    return BASE, units[BASE], None


def floor_refusal(wr: Optional[float], price: Any, cfg: dict) -> Optional[str]:
    """``R_BELOW_BREAKEVEN`` when the cohort does not beat this price's break-even."""
    if not cfg.get("bet_class_floor_enabled"):
        return None
    be = breakeven_wr(price)
    if be is None or wr is None:
        return None
    if wr <= be + float(cfg["bet_class_floor_margin_pp"]):
        return R_BELOW_BREAKEVEN
    return None


def classify(*, cohort: Optional[str], wins: int, n: int, price: Any,
             cfg: dict, basis: str = "marginal",
             window_start: str = "", window_end: str = "") -> dict[str, Any]:
    """The full verdict for one candidate: class, units multiplier and provenance.

    ``units`` is a MULTIPLIER on the configured base unit (1.0 = leave the stake
    alone), so the executor's unit-price arithmetic stays in one place.
    """
    wr = (100.0 * wins / n) if n else None
    klass, units, capped = bracket_for(wr, n, cfg)
    refusal = floor_refusal(wr, price, cfg)
    if refusal:
        klass, units = NO_BET, 0.0
    return {
        "cohort": cohort,
        "bet_class": klass,
        "units": units,
        "refusal": refusal,
        "capped": capped,
        "wr": wr,
        "n": n,
        "wins": wins,
        "wr_lb": wilson_lb(wins, n),
        "floor_wr": breakeven_wr(price),
        "basis": basis,
        "window_start": window_start,
        "window_end": window_end,
        "enabled": bool(cfg["bet_class_staking_enabled"]),
        "min_n": int(cfg["bet_class_min_n"]),
    }


def classify_many(*, codes, perfs, price: Any, cfg: dict) -> dict[str, Any]:
    """The verdict for a candidate that may clear SEVERAL cohorts.

    ``perfs`` maps cohort code -> its measured rollup (or None).  A candidate earns
    PREMIUM+ when at least ``bet_class_premium_plus_min_sources`` of the cohorts it
    clears each measure PREMIUM on their own — two independent reasons, not one
    reason counted twice.  Otherwise the strictest single verdict wins.
    """
    hits, verdicts = [], []
    for code in codes or ():
        perf = (perfs or {}).get(code)
        if not perf or not perf.get("n"):
            continue
        v = classify(cohort=code, wins=int(perf["wins"] or 0), n=int(perf["n"] or 0),
                     price=price, cfg=cfg, basis=perf.get("basis", "marginal"),
                     window_start=perf.get("window_start", ""),
                     window_end=perf.get("window_end", ""))
        verdicts.append(v)
        if v["bet_class"] == PREMIUM:
            hits.append(code)
    if not verdicts:
        return unknown((codes or [None])[0] if codes else None, price, cfg)
    best = max(verdicts, key=lambda v: v["units"])
    out = dict(best)
    out["hits"] = hits
    out["codes"] = list(codes or ())
    if len(hits) >= int(cfg["bet_class_premium_plus_min_sources"]):
        out.update(bet_class=PREMIUM_PLUS, units=float(cfg["bet_class_premium_plus_units"]),
                   refusal=None if best["refusal"] is None else best["refusal"])
    return out


def z_band(z: Optional[float], codes, cfg: dict) -> Optional[str]:
    """The band name a z lands in, or None below the BASE floor."""
    if z is None:
        return None
    if z >= float(cfg["bet_class_z_premium_plus"]) and (cfg["bet_class_tcx_code"] in (codes or ())):
        return PREMIUM_PLUS
    if z >= float(cfg["bet_class_z_premium"]):
        return PREMIUM
    if z >= float(cfg["bet_class_z_standard"]):
        return STANDARD
    if z >= float(cfg["bet_class_z_base"]):
        return BASE
    return None


def class_from_z(*, z: Optional[float], codes, perfs, price: Any, cfg: dict,
                 basis: str = "marginal") -> dict[str, Any]:
    """THE sizing verdict: z decides the band, cohorts decide qualification.

    Order, exactly as decided:
      1. no cohort matched                     -> NO_BET (must qualify)
      2. every matched cohort loses to 100/price-> NO_BET (break-even floor)
      3. band = z_band()                        -> None means NO_BET
      4. units = the band's units
    ``perfs`` is code -> measured rollup; a cohort with no rollup does not vote on
    the floor (it cannot prove it loses), but it still counts for qualification.
    """
    codes = list(codes or ())
    if not codes:
        return dict(cohort=None, bet_class=NO_BET, units=0.0, refusal="no_cohort",
                    z=z, z_band=None, wr=None, n=0, wr_lb=None,
                    floor_wr=breakeven_wr(price), basis=basis,
                    window_start="", window_end="", enabled=True,
                    hits=[], min_n=int(cfg["bet_class_min_n"]))
    wrs = []
    for code in codes:
        perf = (perfs or {}).get(code)
        if perf and perf.get("n"):
            wrs.append((code, 100.0 * int(perf["wins"]) / int(perf["n"])))
    be = breakeven_wr(price)
    if be is not None and wrs and all(wr <= be for _c, wr in wrs):
        return dict(cohort=wrs[0][0], bet_class=NO_BET, units=0.0,
                    refusal=cfg and R_BELOW_BREAKEVEN, z=z, z_band=None,
                    wr=wrs[0][1], n=0, wr_lb=None, floor_wr=be, basis=basis,
                    window_start="", window_end="", enabled=True, hits=[],
                    min_n=int(cfg["bet_class_min_n"]))
    band = z_band(z, codes, cfg)
    if band is None:
        return dict(cohort=codes[0], bet_class=NO_BET, units=0.0,
                    refusal="z_below_floor", z=z, z_band=None,
                    wr=(wrs[0][1] if wrs else None), n=0, wr_lb=None,
                    floor_wr=be, basis=basis, window_start="", window_end="",
                    enabled=True, hits=[], min_n=int(cfg["bet_class_min_n"]))
    units = {PREMIUM_PLUS: float(cfg["bet_class_premium_plus_units"]),
             PREMIUM: float(cfg["bet_class_premium_units"]),
             STANDARD: float(cfg["bet_class_standard_units"]),
             BASE: float(cfg["bet_class_base_units"])}[band]
    return dict(cohort=codes[0], bet_class=band, units=units, refusal=None,
                z=z, z_band=band, wr=(wrs[0][1] if wrs else None), n=0,
                wr_lb=None, floor_wr=be, basis=basis, window_start="",
                window_end="", enabled=True, hits=codes,
                min_n=int(cfg["bet_class_min_n"]))


def for_game(*, game: dict, perfs_by_code: dict, price: Any, cfg: dict) -> dict[str, Any]:
    """The verdict for an executor payload that may arrive from EITHER producer.

    ``game['trade_cohort']['codes']`` is the served resolution (api.py sets it);
    a payload without it falls back to no cohorts -> NO_BET, which is the same
    "must qualify" rule the lane applies.  ``z`` may arrive as ``z_score`` or
    ``live_z``; with neither, the WR brackets answer and the basis says so.
    """
    codes = list((game.get("trade_cohort") or {}).get("codes") or ())
    z = game.get("z_score")
    if z is None:
        z = game.get("live_z")
    try:
        z = float(z) if z is not None else None
    except (TypeError, ValueError):
        z = None
    if z is None:
        v = classify_many(codes=codes, perfs=perfs_by_code, price=price, cfg=cfg)
        v["basis"] = "wr_fallback"
        v["z"] = None
        v["z_band"] = None
        return v
    return class_from_z(z=z, codes=codes, perfs=perfs_by_code, price=price, cfg=cfg)


def unknown(cohort: Optional[str], price: Any, cfg: dict) -> dict[str, Any]:
    """Verdict when no measured row exists yet: BASE units, no refusal.

    Fail-SAFE for a launch: an empty perf table must not silently double a stake, and
    it must not block a bet either (the pre-existing one-unit contract stands).
    """
    return {"cohort": cohort, "bet_class": BASE, "units": 1.0, "refusal": None,
            "capped": R_NO_PERF, "wr": None, "n": 0, "wins": 0, "wr_lb": None,
            "floor_wr": breakeven_wr(price), "basis": cfg.get("bet_class_basis", "marginal"),
            "window_start": "", "window_end": "",
            "enabled": bool(cfg["bet_class_staking_enabled"]),
            "min_n": int(cfg["bet_class_min_n"])}
