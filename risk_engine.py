import numpy as np
import pandas as pd


def classify(score):
    if score is None or not np.isfinite(score):
        return "Insufficient data"
    for limit, name in ((25, "Low"), (50, "Moderate"), (75, "High")):
        if score < limit:
            return name
    return "Critical"


def longest_dry_spell(precip, threshold=1.0):
    if precip.notna().sum() == 0:
        return None
    best = run = 0
    for v in precip:
        run = run + 1 if v < threshold else 0  # NaN < x is False, so NaN resets
        best = max(best, run)
    return best


def score_from_metrics(precip_mm, et0_mm, dry_days, hot_days):
    parts = []  # (factor, 0-100 score, weight, evidence)
    if precip_mm is not None and et0_mm is not None:
        if precip_mm == 0 and et0_mm > 0:
            parts.append(("Atmospheric water-balance pressure", 100.0, 0.5,
                          "Annual precipitation = 0 mm while reference ET₀ is positive"))
        elif precip_mm > 0:
            ratio = et0_mm / precip_mm
            parts.append(("Atmospheric water-balance pressure",
                          float(np.clip((ratio - 0.5) / 1.5 * 100, 0, 100)), 0.5,
                          f"Reference ET₀ / precipitation = {ratio:.2f}"))
    if dry_days is not None:
        parts.append(("Longest dry spell", min(dry_days / 45 * 100, 100), 0.3,
                      f"Longest run with daily precipitation < 1 mm = {dry_days} days"))
    if hot_days is not None:
        parts.append(("Hot-day exposure", min(hot_days / 60 * 100, 100), 0.2,
                      f"Days with daily maximum temperature ≥ 35 °C = {hot_days} days"))

    if not parts:
        return {"score": None, "category": "Insufficient data", "components": []}

    # Weights are renormalised when a climate factor is missing.
    total = sum(w for _, _, w, _ in parts)
    score = sum(s * w for _, s, w, _ in parts) / total
    return {
        "score": score,
        "category": classify(score),
        "components": [{"factor": f, "score": s, "weight": w / total, "evidence": e}
                       for f, s, w, e in parts],
    }


def apply_scenario_modifiers(climate_risk, demand_rise_pct=0, storage_cut_pct=0):
    """
    Apply the same demand and storage adjustments to baseline and what-if scores.

    The baseline calls this function with both percentages set to zero.
    The modifier coefficients are illustrative scenario assumptions, not
    empirically calibrated relationships.
    """
    climate_score = climate_risk["score"]
    demand_mod = 0.25 * demand_rise_pct
    storage_mod = 0.20 * storage_cut_pct

    score = (
        None
        if climate_score is None
        else float(np.clip(climate_score + demand_mod + storage_mod, 0, 100))
    )

    return {
        "score": score,
        "category": classify(score),
        "climate_score": climate_score,
        "demand_modifier": demand_mod,
        "storage_modifier": storage_mod,
        "components": climate_risk.get("components", []),
    }


def _metrics(precip, et0, tmax):
    total = lambda s: float(s.sum()) if s.notna().any() else None
    hot = int((tmax >= 35).sum()) if tmax.notna().any() else None
    return total(precip), total(et0), longest_dry_spell(precip), hot


def summarize_climate(daily):
    if daily.empty:
        return {}

    precip, et0, dry, hot = _metrics(
        daily["precipitation_mm"],
        daily["et0_mm"],
        daily["temperature_max_c"],
    )
    temp = daily["temperature_mean_c"]

    climate_risk = score_from_metrics(precip, et0, dry, hot)

    # Baseline uses the same scoring pipeline as Scenario Lab, with no
    # additional demand increase or storage reduction.
    risk = apply_scenario_modifiers(
        climate_risk,
        demand_rise_pct=0,
        storage_cut_pct=0,
    )

    return {
        "annual_precip_mm": precip,
        "annual_et0_mm": et0,
        "mean_temp_c": float(temp.mean()) if temp.notna().any() else None,
        "hot_days": hot,
        "longest_dry_days": dry,
        "risk": risk,
    }


def simulate_scenario(daily, precip_cut_pct, temp_rise_c, demand_rise_pct, storage_cut_pct):
    """Illustrative what-if simulation, not a climate forecast."""
    precip = daily["precipitation_mm"] * (1 - precip_cut_pct / 100)
    et0 = daily["et0_mm"] * (1 + 0.04 * temp_rise_c)
    tmax = daily["temperature_max_c"] + temp_rise_c

    climate_risk = score_from_metrics(*_metrics(precip, et0, tmax))

    # Future scenario uses the exact same scoring pipeline as the baseline.
    return apply_scenario_modifiers(
        climate_risk,
        demand_rise_pct=demand_rise_pct,
        storage_cut_pct=storage_cut_pct,
    )
