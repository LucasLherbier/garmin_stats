"""Inline SVG charts for mobile HTML activity reports."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from actions.cycling_splits import _lap_duration_s
from actions.power_curve import POWER_CURVE_DURATIONS, duration_display_label
from utils.pipeline.workout_summaries.parse_laps import cycling_lap_power_w, format_duration, format_pace


LIST_COLORS = [
    "#a78bfa", "#ff6b2c", "#2dd4bf", "#f5c14a", "#6366f1",
    "#c084fc", "#14b8a6", "#fb7185", "#818cf8", "#4ade80",
]

ATHLETE_MAX_HR = 195

# Backwards-compatible alias
SPLIT_COLORS = LIST_COLORS


def _js_round(value: float) -> int:
    """Math.round semantics (half up), so report labels match the app exactly."""
    return int(math.floor(value + 0.5))


def _fmt_pace_short(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    seconds = _js_round(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


# --- Workout analysis + Splits scaling: kept identical to frontend/src/components/WorkoutSplits.tsx ---

WORKOUT_BAR_COLOR = "#a78bfa"
WORKOUT_HR_COLOR = "#fb923c"
WORKOUT_HR_COLOR_DEEP = "#c2410c"
WORKOUT_MIN_BAR_PCT = 8
SPLIT_BAR_MIN_PCT = 40
REAL_LAP_MIN_KM = 0.2


def _padded_scale(values: list[float], scale_values: list[float]) -> tuple[float, float]:
    """Scale from laps >= 0.2 km (falls back to all values), padded by max(10, 15% of range)."""
    src = scale_values or values
    lo, hi = min(src), max(src)
    pad = max(10.0, (hi - lo) * 0.15)
    return lo - pad, hi + pad


def _lap_hr(lap: dict) -> float | None:
    try:
        hr = float(lap.get("avg_hr"))
    except (TypeError, ValueError):
        return None
    return hr if math.isfinite(hr) and hr > 0 else None


def split_bar_pct(score: float | None, min_score: float, max_score: float) -> int:
    """Splits bar width: min..max of the real laps maps to SPLIT_BAR_MIN_PCT..100%."""
    if score is None or not math.isfinite(score):
        return 0
    if max_score <= min_score:
        return 100
    t = min(1.0, max(0.0, (score - min_score) / (max_score - min_score)))
    return _js_round(SPLIT_BAR_MIN_PCT + (100 - SPLIT_BAR_MIN_PCT) * t)


def _split_scale_bounds(laps: list[dict], score_fn) -> tuple[float, float]:
    def dist(lap: dict) -> float:
        try:
            return float(lap.get("distance_km") or 0)
        except (TypeError, ValueError):
            return 0.0

    all_scores = [s for s in (score_fn(l) for l in laps) if s is not None]
    real = [
        s
        for s in (score_fn(l) for l in laps if not dist(l) > 0 or dist(l) >= REAL_LAP_MIN_KM)
        if s is not None
    ]
    src = real or all_scores
    return (min(src), max(src)) if src else (0.0, 0.0)


def _run_speed_score(lap: dict) -> float | None:
    pace = lap.get("avg_pace_s_km")
    try:
        pace = float(pace)
    except (TypeError, ValueError):
        return None
    return 3600.0 / pace if pace > 0 and math.isfinite(pace) else None


def _bike_np_score(lap: dict) -> float | None:
    p = cycling_lap_power_w(lap)
    return float(p) if p is not None else None


def km_ticks(total_km: float) -> list[tuple[float, str]]:
    """Distance ticks for the x axis: a round step giving at most 6 intervals (same rule as the app)."""
    if not total_km or total_km <= 0:
        return []
    steps = [0.2, 0.5, 1, 2, 5, 10, 20, 25, 50, 100]
    step = next((st for st in steps if total_km / st <= 6), 100)
    ticks = []
    i = 0
    while i * step <= total_km + 1e-9:
        km = round(i * step, 3)
        ticks.append((km, f"{km:.1f}" if step < 1 else f"{km:g}"))
        i += 1
    return ticks


def _svg_lap_bar_chart(
    bars: list[dict],
    y_labels: tuple[str, str, str],
    avg_frac: float | None,
    legend: str,
    *,
    total_km: float = 0.0,
    width: int = 380,
    band_h: int = 150,
) -> str:
    """Bars band (up) + mirrored HR band (down, same height, own HR scale).

    bars: [{"w_frac", "h_frac", "hr"}], w_frac = share of total distance, h_frac in 0..1.
    """
    m_l, m_r, m_t, gap = 36, 12, 12, 4
    inner_w = width - m_l - m_r
    base_y = m_t + band_h
    mirror_top = base_y + gap
    axis_y = mirror_top + band_h + 14
    legend_y = axis_y + 16
    height = legend_y + 6

    parts: list[str] = []
    for frac, label in ((0.0, y_labels[0]), (0.5, y_labels[1]), (1.0, y_labels[2])):
        y = m_t + frac * band_h
        parts.append(
            f'<line x1="{m_l}" y1="{y:.1f}" x2="{width - m_r}" y2="{y:.1f}" '
            f'stroke="rgba(255,255,255,0.08)" stroke-width="1"/>'
            f'<text x="{m_l - 6}" y="{y + 4:.1f}" text-anchor="end" font-size="10" '
            f'fill="#71717a">{label}</text>'
        )
    if avg_frac is not None:
        y = m_t + avg_frac * band_h
        parts.append(
            f'<line x1="{m_l}" y1="{y:.1f}" x2="{width - m_r}" y2="{y:.1f}" '
            f'stroke="#71717a" stroke-width="1" stroke-dasharray="4 3"/>'
        )

    hrs = [b["hr"] for b in bars if b["hr"] is not None]
    min_hr, max_hr = (min(hrs), max(hrs)) if hrs else (0.0, 0.0)

    def hr_frac(hr: float) -> float:
        # Lowest lap HR keeps a visible 15% stub, highest reaches the full band.
        return 0.6 if max_hr == min_hr else 0.15 + (hr - min_hr) / (max_hr - min_hr) * 0.85

    x = float(m_l)
    for b in bars:
        col_w = inner_w * b["w_frac"]
        bar_w = max(col_w * 0.72, 2.0)
        bx = x + (col_w - bar_w) / 2
        h = max(b["h_frac"] * band_h, 4.0)
        parts.append(
            f'<rect x="{bx:.1f}" y="{base_y - h:.1f}" width="{bar_w:.1f}" height="{h:.1f}" '
            f'rx="2" fill="{WORKOUT_BAR_COLOR}"/>'
        )
        if b["hr"] is not None:
            hh = max(hr_frac(b["hr"]) * band_h, 4.0)
            parts.append(
                f'<rect x="{bx:.1f}" y="{mirror_top:.1f}" width="{bar_w:.1f}" height="{hh:.1f}" '
                f'rx="2" fill="url(#hrMirror)" opacity="0.85"><title>{int(round(b["hr"]))} bpm</title></rect>'
            )
        x += col_w

    parts.append(
        f'<line x1="{m_l}" y1="{base_y:.1f}" x2="{width - m_r}" y2="{base_y:.1f}" '
        f'stroke="rgba(255,255,255,0.18)" stroke-width="1"/>'
    )
    if hrs:
        parts.append(
            f'<text x="{m_l - 6}" y="{mirror_top + band_h:.1f}" text-anchor="end" font-size="9" '
            f'font-weight="600" fill="{WORKOUT_HR_COLOR}">HR</text>'
        )
    ticks = km_ticks(total_km)
    if ticks:
        parts.append(
            f'<text x="{m_l - 6}" y="{axis_y:.1f}" text-anchor="end" font-size="10" fill="#71717a">km</text>'
        )
    for km, label in ticks:
        frac = km / total_km
        anchor = "start" if frac <= 0 else "end" if frac >= 0.92 else "middle"
        parts.append(
            f'<text x="{m_l + frac * inner_w:.1f}" y="{axis_y:.1f}" text-anchor="{anchor}" '
            f'font-size="10" fill="#71717a">{label}</text>'
        )
    parts.append(
        f'<text x="{width - m_r}" y="{legend_y:.1f}" text-anchor="end" font-size="10" '
        f'fill="#71717a">{legend}</text>'
    )
    return f"""
    <svg viewBox="0 0 {width} {height}" width="100%" height="{height}" xmlns="http://www.w3.org/2000/svg">
      <defs><linearGradient id="hrMirror" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="{WORKOUT_HR_COLOR}"/><stop offset="1" stop-color="{WORKOUT_HR_COLOR_DEEP}"/>
      </linearGradient></defs>
      {''.join(parts)}
    </svg>"""


def svg_pace_workout_chart(laps: list[dict], avg_pace_label: str | None = None) -> str:
    """Run Workout analysis: pace bars (faster = taller) + mirrored HR bars."""
    usable = []
    for lap in laps:
        pace = lap.get("avg_pace_s_km")
        dist = float(lap.get("distance_km") or 0)
        if pace and dist > 0:
            usable.append({"pace": float(pace), "dist": dist, "hr": _lap_hr(lap)})
    if not usable:
        return ""

    paces = [r["pace"] for r in usable]
    y_min, y_max = _padded_scale(paces, [r["pace"] for r in usable if r["dist"] >= REAL_LAP_MIN_KM])
    total = sum(r["dist"] for r in usable)
    avg_pace = sum(r["pace"] * r["dist"] for r in usable) / total if total else sum(paces) / len(paces)

    def top_frac(pace: float) -> float:
        return (pace - y_min) / (y_max - y_min)

    bars = [
        {
            "w_frac": r["dist"] / total if total else 1 / len(usable),
            "h_frac": min(1.0, max(WORKOUT_MIN_BAR_PCT / 100, 1 - top_frac(r["pace"]))),
            "hr": r["hr"],
        }
        for r in usable
    ]
    label = avg_pace_label or f"{_fmt_pace_short(avg_pace)} /km"
    return _svg_lap_bar_chart(
        bars,
        (_fmt_pace_short(y_min), _fmt_pace_short((y_min + y_max) / 2), _fmt_pace_short(y_max)),
        top_frac(avg_pace),
        f"Avg pace · {label}",
        total_km=total,
    )


def svg_bike_workout_chart(laps: list[dict], avg_np_w: int | None = None) -> str:
    """Bike Workout analysis: lap NP bars (stronger = taller) + mirrored HR bars."""
    usable = []
    for lap in laps:
        split = str(lap.get("split") or "").strip().lower()
        if not split or "summary" in split:
            continue
        np_w = cycling_lap_power_w(lap)
        dist = float(lap.get("distance_km") or 0)
        if np_w is None or dist <= 0:
            continue
        usable.append({"np": float(np_w), "dist": dist, "hr": _lap_hr(lap)})
    if not usable:
        return ""

    powers = [r["np"] for r in usable]
    y_min, y_max = _padded_scale(powers, [r["np"] for r in usable if r["dist"] >= REAL_LAP_MIN_KM])
    total = sum(r["dist"] for r in usable)

    def top_frac(watts: float) -> float:
        return (y_max - watts) / (y_max - y_min)

    bars = [
        {
            "w_frac": r["dist"] / total if total else 1 / len(usable),
            "h_frac": min(1.0, max(WORKOUT_MIN_BAR_PCT / 100, 1 - top_frac(r["np"]))),
            "hr": r["hr"],
        }
        for r in usable
    ]
    has_avg = avg_np_w is not None
    return _svg_lap_bar_chart(
        bars,
        (f"{_js_round(y_max)}", f"{_js_round((y_min + y_max) / 2)}", f"{_js_round(y_min)}"),
        top_frac(float(avg_np_w)) if has_avg else None,
        f"Avg NP · {_js_round(avg_np_w)} W" if has_avg else "NP per lap (W)",
        total_km=total,
    )


def svg_run_splits_table(laps: list[dict], *, show_hr: bool = False, bar_color: str | None = None) -> str:
    """Strava-style splits: KM | PACE | bar | ELEV [| HR]."""
    rows_html = []
    paces = [lap.get("avg_pace_s_km") for lap in laps if lap.get("avg_pace_s_km")]
    fastest = min(paces) if paces else None
    min_score, max_score = _split_scale_bounds(laps, _run_speed_score)

    for lap in laps:
        pace_s = lap.get("avg_pace_s_km")
        pace_txt = _fmt_pace_short(pace_s) if pace_s else "—"
        split = lap.get("split", "—")
        elev = lap.get("elevation_gain_m")
        elev_txt = f"{int(round(elev))}" if elev is not None else "—"

        if pace_s and fastest:
            bar_pct = split_bar_pct(_run_speed_score(lap), min_score, max_score)
            if bar_color:
                row_color = bar_color
            elif pace_s <= fastest * 1.05:
                row_color = "#a78bfa"
            else:
                row_color = "#6366f1"
        else:
            bar_pct = 0
            row_color = bar_color or "#3f3f46"

        hr_cell = ""
        if show_hr:
            hr = lap.get("avg_hr")
            hr_txt = f"{int(round(hr))}" if hr is not None else "—"
            hr_cell = f'<td class="split-hr">{hr_txt}</td>'

        rows_html.append(
            f"""<tr>
              <td class="split-km">{split}</td>
              <td class="split-pace">{pace_txt}</td>
              <td class="split-bar"><span style="width:{bar_pct}%;background:{row_color}"></span></td>
              <td class="split-elev">{elev_txt}</td>
              {hr_cell}
            </tr>"""
        )

    if not rows_html:
        return ""

    hr_head = "<th>HR</th>" if show_hr else ""
    return f"""
    <table class="splits-table">
      <thead><tr>
        <th>KM</th><th>Pace</th><th></th><th>Elev</th>{hr_head}
      </tr></thead>
      <tbody>{''.join(rows_html)}</tbody>
    </table>"""


def svg_run_list_splits_table(laps: list[dict], *, bar_color: str | None = None) -> str:
    """Compact list comparison splits: Time | Pace | bar | HR."""
    rows_html = []
    paces = [lap.get("avg_pace_s_km") for lap in laps if lap.get("avg_pace_s_km")]
    fastest = min(paces) if paces else None
    row_color = bar_color or "#a78bfa"

    for lap in laps:
        dur_s = _lap_duration_s(lap)
        time_txt = format_duration(dur_s) if dur_s else "—"
        pace_s = lap.get("avg_pace_s_km")
        pace_txt = _fmt_pace_short(pace_s) if pace_s else "—"
        hr = lap.get("avg_hr")
        hr_txt = f"{int(round(hr))}" if hr is not None else "—"

        if pace_s and fastest:
            intensity = fastest / pace_s
            bar_pct = int(35 + 65 * min(intensity, 1.15))
        else:
            bar_pct = 35

        rows_html.append(
            f"""<tr>
              <td class="split-time">{time_txt}</td>
              <td class="split-pace">{pace_txt}</td>
              <td class="split-bar"><span style="width:{bar_pct}%;background:{row_color}"></span></td>
              <td class="split-hr">{hr_txt}</td>
            </tr>"""
        )

    if not rows_html:
        return ""

    return f"""
    <table class="splits-table">
      <thead><tr>
        <th>Time</th><th>Pace</th><th></th><th>HR</th>
      </tr></thead>
      <tbody>{''.join(rows_html)}</tbody>
    </table>"""


def svg_bike_np_splits_table(laps: list[dict], *, bar_color: str | None = None) -> str:
    """Strava-style bike splits: Split | NP | bar | HR."""
    rows_html = []
    power_vals = []
    for lap in laps:
        p = cycling_lap_power_w(lap)
        if p is not None:
            power_vals.append(float(p))
    peak = max(power_vals) if power_vals else None
    min_score, max_score = _split_scale_bounds(laps, _bike_np_score)

    for lap in laps:
        dur_s = _lap_duration_s(lap)
        time_txt = format_duration(dur_s) if dur_s else "—"
        np_w = cycling_lap_power_w(lap)
        np_txt = f"{int(round(np_w))}" if np_w is not None else "—"
        hr = lap.get("avg_hr")
        hr_txt = f"{int(round(hr))}" if hr is not None else "—"

        if np_w is not None and peak:
            intensity = float(np_w) / peak
            bar_pct = split_bar_pct(float(np_w), min_score, max_score)
            if bar_color:
                row_color = bar_color
            elif intensity >= 0.85:
                row_color = "#ff6b2c"
            else:
                row_color = "#ff8f5c"
        else:
            bar_pct = 0
            row_color = bar_color or "#3f3f46"

        rows_html.append(
            f"""<tr>
              <td class="split-time">{time_txt}</td>
              <td class="split-pace">{np_txt}</td>
              <td class="split-bar"><span style="width:{bar_pct}%;background:{row_color}"></span></td>
              <td class="split-hr">{hr_txt}</td>
            </tr>"""
        )

    if not rows_html:
        return ""

    return f"""
    <table class="splits-table">
      <thead><tr>
        <th>Time</th><th>NP</th><th></th><th>HR</th>
      </tr></thead>
      <tbody>{''.join(rows_html)}</tbody>
    </table>"""


def _hr_zone_index(hr: float, max_hr: float) -> int:
    """Map HR to Z1–Z5 using standard % max HR bands (Z1 upper bound 60%, Z5 from 90%)."""
    pct = hr / max_hr if max_hr > 0 else 0
    if pct < 0.60:
        return 0  # Z1: 50–60% (below 50% counted as very light recovery)
    if pct < 0.70:
        return 1  # Z2: 60–70%
    if pct < 0.80:
        return 2  # Z3: 70–80%
    if pct < 0.90:
        return 3  # Z4: 80–90%
    return 4  # Z5: 90–100%


def hr_zone_seconds_from_laps(laps: list[dict]) -> tuple[list[float], float]:
    """Duration (seconds) in each HR zone, estimated from lap avg HR."""
    zone_seconds = [0.0] * 5
    for lap in laps:
        hr = lap.get("avg_hr")
        dur = _lap_duration_s(lap)
        if hr is None or dur <= 0:
            continue
        zone_seconds[_hr_zone_index(float(hr), ATHLETE_MAX_HR)] += dur
    return zone_seconds, float(ATHLETE_MAX_HR)


def svg_hr_zones_from_seconds(
    zone_seconds: list[float],
    width: int = 380,
    height: int = 130,
) -> str:
    """Horizontal zone distribution bar chart (Z1–Z5) with visible segments."""
    total = sum(zone_seconds)
    if total <= 0:
        return ""

    colors = ["#312e81", "#4338ca", "#6366f1", "#a78bfa", "#fb7185"]
    margin = dict(l=8, r=8, t=8, b=36)
    bar_h = 56
    x = margin["l"]
    inner_w = width - margin["l"] - margin["r"]
    rects = []
    labels = []

    for i, seconds in enumerate(zone_seconds):
        w = inner_w * (seconds / total)
        if w < 1:
            w = 1 if seconds > 0 else 0
        if w <= 0:
            continue
        rects.append(
            f'<rect x="{x:.1f}" y="{margin["t"]}" width="{max(w, 2):.1f}" height="{bar_h}" fill="{colors[i]}"/>'
        )
        cx = x + max(w, 2) / 2
        pct = int(round(100 * seconds / total))
        if pct >= 3:
            labels.append(
                f'<text x="{cx:.1f}" y="{margin["t"] + bar_h + 16}" text-anchor="middle" '
                f'font-size="11" fill="#a1a1aa">Z{i + 1}</text>'
            )
            labels.append(
                f'<text x="{cx:.1f}" y="{margin["t"] + bar_h + 30}" text-anchor="middle" '
                f'font-size="9" fill="#71717a">{pct}%</text>'
            )
        x += w

    return f"""
    <svg viewBox="0 0 {width} {height}" width="100%" height="{height}" xmlns="http://www.w3.org/2000/svg">
      {''.join(rects)}
      {''.join(labels)}
    </svg>"""


def svg_hr_zones(hr_values: pd.Series, width: int = 380, height: int = 130) -> str:
    """Horizontal zone distribution from telemetry HR samples."""
    numeric = pd.to_numeric(hr_values, errors="coerce").dropna()
    numeric = numeric[numeric > 0]
    if numeric.empty:
        return ""

    zone_seconds = [0.0] * 5
    for hr in numeric:
        zone_seconds[_hr_zone_index(float(hr), ATHLETE_MAX_HR)] += 1.0
    return svg_hr_zones_from_seconds(zone_seconds, width=width, height=height)


def _nice_y_ticks(y_min: float, y_max: float, count: int = 5) -> list[int]:
    """Round y-axis ticks spanning the data range."""
    span = y_max - y_min
    if span <= 0:
        return [int(y_min)]
    step = max(25, int(round(span / count / 25)) * 25)
    start = int(math.floor(y_min / step) * step)
    ticks = []
    v = start
    while v <= y_max + step * 0.01:
        if v >= y_min * 0.95:
            ticks.append(v)
        v += step
    return ticks or [int(y_min), int(y_max)]


def svg_power_curve(
    power_curve: dict[str, float | None],
    width: int = 380,
    height: int = 240,
    *,
    np_w: int | None = None,
) -> str:
    """Line chart of peak power vs duration (log x-axis, Strava-style grid)."""
    labels = [label for label in POWER_CURVE_DURATIONS if power_curve.get(label) is not None]
    if len(labels) < 2:
        return ""

    points = [
        (POWER_CURVE_DURATIONS[label], float(power_curve[label]), duration_display_label(label))
        for label in labels
    ]
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    y_min = max(0, min(ys) * 0.88)
    y_max = max(ys) * 1.06

    margin = dict(l=44, r=14, t=12, b=56)
    inner_w = width - margin["l"] - margin["r"]
    inner_h = height - margin["t"] - margin["b"]
    base_y = margin["t"] + inner_h
    log_min = math.log10(max(min(xs), 1))
    log_max = math.log10(max(xs))

    def px(sec: float) -> float:
        if log_max <= log_min:
            return margin["l"]
        return margin["l"] + inner_w * ((math.log10(max(sec, 1)) - log_min) / (log_max - log_min))

    def py(watts: float) -> float:
        ratio = (watts - y_min) / (y_max - y_min) if y_max > y_min else 0.5
        return margin["t"] + inner_h * (1 - ratio)

    grid = []
    # Horizontal grid + y labels
    for tick in _nice_y_ticks(y_min, y_max):
        y = py(tick)
        grid.append(
            f'<line x1="{margin["l"]}" y1="{y:.1f}" x2="{width - margin["r"]}" y2="{y:.1f}" '
            f'stroke="rgba(255,255,255,0.08)" stroke-width="1"/>'
        )
        grid.append(
            f'<text x="{margin["l"] - 5}" y="{y + 3.5:.1f}" text-anchor="end" '
            f'font-size="10" fill="#71717a">{tick}</text>'
        )

    # Vertical grid at each duration tick
    for sec, _, _ in points:
        x = px(sec)
        grid.append(
            f'<line x1="{x:.1f}" y1="{margin["t"]}" x2="{x:.1f}" y2="{base_y:.1f}" '
            f'stroke="rgba(255,255,255,0.08)" stroke-width="1"/>'
        )

    # Axis box
    grid.append(
        f'<line x1="{margin["l"]}" y1="{margin["t"]}" x2="{margin["l"]}" y2="{base_y:.1f}" '
        f'stroke="rgba(255,255,255,0.12)" stroke-width="1"/>'
    )
    grid.append(
        f'<line x1="{margin["l"]}" y1="{base_y:.1f}" x2="{width - margin["r"]}" y2="{base_y:.1f}" '
        f'stroke="rgba(255,255,255,0.12)" stroke-width="1"/>'
    )
    grid.append(
        f'<text x="{margin["l"] - 2}" y="{base_y + 14:.1f}" text-anchor="end" '
        f'font-size="10" fill="#71717a">W</text>'
    )

    path = "M " + " L ".join(f"{px(s):.1f},{py(w):.1f}" for s, w, _ in points)
    tick_labels = []
    value_labels = []
    label_y = base_y + 14
    for sec, watts, label in points:
        x = px(sec)
        tick_labels.append(
            f'<text x="{x:.1f}" y="{label_y}" transform="rotate(-35 {x:.1f} {label_y})" '
            f'text-anchor="end" font-size="9" fill="#71717a">{label}</text>'
        )
        value_labels.append(
            f'<text x="{px(sec):.1f}" y="{py(watts) - 6:.1f}" text-anchor="middle" '
            f'font-size="9" fill="#f5f5f7">{int(round(watts))}</text>'
        )

    np_line = ""
    legend = (
        f'<text x="{margin["l"]}" y="{margin["t"] - 1}" font-size="9" fill="#a78bfa">Peak power</text>'
    )
    if np_w is not None and np_w > 0:
        np_y = py(float(np_w))
        np_line = (
            f'<line x1="{margin["l"]}" y1="{np_y:.1f}" x2="{width - margin["r"]}" y2="{np_y:.1f}" '
            f'stroke="#ff6b2c" stroke-width="1.5" stroke-dasharray="5 4"/>'
            f'<text x="{width - margin["r"]}" y="{np_y - 4:.1f}" text-anchor="end" '
            f'font-size="9" fill="#ff6b2c">NP {int(np_w)}W</text>'
        )
        legend += (
            f'<text x="{margin["l"] + 72}" y="{margin["t"] - 1}" font-size="9" fill="#ff6b2c">NP</text>'
        )

    return f"""
    <svg viewBox="0 0 {width} {height}" width="100%" height="{height}" xmlns="http://www.w3.org/2000/svg">
      {legend}
      <rect x="{margin['l']}" y="{margin['t']}" width="{inner_w}" height="{inner_h}" fill="#12121a"/>
      {''.join(grid)}
      {np_line}
      <path d="{path}" fill="none" stroke="#a78bfa" stroke-width="2.5"/>
      {''.join(f'<circle cx="{px(s):.1f}" cy="{py(w):.1f}" r="3.5" fill="#a78bfa"/>' for s, w, _ in points)}
      {''.join(value_labels)}
      {''.join(tick_labels)}
    </svg>"""


def _estimate_label_width(label: str, watts: float, font_size: int) -> float:
    return len(f"{label} {int(watts)}W") * font_size * 0.52


def _clamp_radar_label(
    lx: float,
    ly: float,
    anchor: str,
    est_w: float,
    width: float,
    height: float,
    *,
    margin: float = 8,
    font_size: int = 14,
) -> tuple[float, float]:
    if anchor == "start":
        lx = min(lx, width - margin - est_w)
        lx = max(lx, margin)
    elif anchor == "end":
        lx = max(lx, margin + est_w)
        lx = min(lx, width - margin)
    else:
        lx = max(margin + est_w / 2, min(lx, width - margin - est_w / 2))
    ly = max(margin + font_size, min(ly, height - margin))
    return lx, ly


def svg_power_skills(power_curve: dict[str, float | None], width: int = 380, height: int = 340) -> str:
    """Power skills radar with background grid (sprint / attack / climb)."""
    rings = [
        ("15s", "#3b82f6"), ("30s", "#3b82f6"), ("1m", "#3b82f6"),
        ("2m", "#22c55e"), ("5m", "#22c55e"), ("10m", "#22c55e"),
        ("20m", "#f97316"), ("30m", "#f97316"), ("60m", "#f97316"),
    ]
    entries = [(label, power_curve.get(label), color) for label, color in rings if power_curve.get(label)]
    if not entries:
        return ""

    pad_x, pad_y = 24, 18
    cx = width / 2
    cy = height / 2 - 6
    n = len(entries)
    labels_svg = []
    polygon_pts = []
    grid_svg = []

    values = [e[1] for e in entries]
    v_max = max(values) if values else 1

    font_size = 14
    max_label_w = max(_estimate_label_width(label, watts, font_size) for label, watts, _ in entries)
    label_gap = min(34, max(22, max_label_w * 0.35))
    inner = min(width - 2 * pad_x, height - 2 * pad_y)
    radius = inner / 2 - max_label_w * 0.55 - label_gap
    radius = max(radius, inner * 0.28)

    if radius < inner * 0.34:
        font_size = 12
        max_label_w = max(_estimate_label_width(label, watts, font_size) for label, watts, _ in entries)
        label_gap = min(30, max(20, max_label_w * 0.35))
        radius = inner / 2 - max_label_w * 0.55 - label_gap
        radius = max(radius, inner * 0.26)

    # Power grid: concentric watt rings + radial spokes
    for frac in (0.25, 0.5, 0.75, 1.0):
        r = radius * frac
        grid_svg.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" '
            f'stroke="rgba(255,255,255,0.10)" stroke-width="1"/>'
        )
        watt_tick = int(round(v_max * frac))
        tick_x = cx
        tick_y = cy - r
        grid_svg.append(
            f'<text x="{tick_x:.1f}" y="{tick_y - 3:.1f}" text-anchor="middle" '
            f'font-size="8" fill="#71717a">{watt_tick}</text>'
        )
    for i in range(n):
        angle = -math.pi / 2 + (2 * math.pi * i / n)
        x2 = cx + radius * math.cos(angle)
        y2 = cy + radius * math.sin(angle)
        grid_svg.append(
            f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="rgba(255,255,255,0.10)" stroke-width="1"/>'
        )

    for i, (label, watts, color) in enumerate(entries):
        angle = -math.pi / 2 + (2 * math.pi * i / n)
        norm = (watts / v_max) if v_max else 0
        r = radius * (0.35 + 0.65 * norm)
        px_pt = cx + r * math.cos(angle)
        py_pt = cy + r * math.sin(angle)
        polygon_pts.append(f"{px_pt:.1f},{py_pt:.1f}")

        lx = cx + (radius + label_gap) * math.cos(angle)
        ly = cy + (radius + label_gap) * math.sin(angle)
        anchor = "middle"
        if math.cos(angle) > 0.3:
            anchor = "start"
        elif math.cos(angle) < -0.3:
            anchor = "end"
        est_w = _estimate_label_width(label, watts, font_size)
        lx, ly = _clamp_radar_label(lx, ly, anchor, est_w, width, height, font_size=font_size)
        labels_svg.append(
            f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" font-size="{font_size}" '
            f'fill="{color}" font-weight="700">{label}</text>'
        )

    poly = " ".join(polygon_pts)
    return f"""
    <svg viewBox="0 0 {width} {height}" width="100%" height="{height}" xmlns="http://www.w3.org/2000/svg" overflow="visible">
      {''.join(grid_svg)}
      <polygon points="{poly}" fill="rgba(167,139,250,0.18)" stroke="#a78bfa" stroke-width="2"/>
      {''.join(labels_svg)}
    </svg>"""


def _rolling_average(elapsed: np.ndarray, values: np.ndarray, window_sec: float) -> np.ndarray:
    if len(values) == 0:
        return values
    out = np.empty(len(values), dtype=float)
    start = 0
    total = 0.0
    count = 0
    for i in range(len(values)):
        total += values[i]
        count += 1
        while start < i and elapsed[i] - elapsed[start] > window_sec:
            total -= values[start]
            count -= 1
            start += 1
        out[i] = total / count if count else values[i]
    return out


def _prepare_telemetry(
    times: pd.Series,
    values: pd.Series,
    max_points: int = 320,
    *,
    smooth_window_s: float | None = None,
) -> tuple[pd.Series, pd.Series]:
    """Align telemetry on elapsed seconds from workout start; optional rolling average."""
    ts = pd.to_datetime(times, errors="coerce")
    vals = pd.to_numeric(values, errors="coerce")
    if ts.empty or ts.isna().all():
        return pd.Series(dtype=float), pd.Series(dtype=float)

    elapsed = (ts - ts.iloc[0]).dt.total_seconds()
    frame = pd.DataFrame({"elapsed": elapsed, "value": vals}).dropna(subset=["elapsed", "value"])
    if frame.empty:
        return pd.Series(dtype=float), pd.Series(dtype=float)

    if smooth_window_s and len(frame) > 1:
        smoothed = _rolling_average(
            frame["elapsed"].to_numpy(dtype=float),
            frame["value"].to_numpy(dtype=float),
            smooth_window_s,
        )
        frame["value"] = smoothed

    if len(frame) > max_points:
        idx = np.linspace(0, len(frame) - 1, max_points, dtype=int)
        frame = frame.iloc[idx].reset_index(drop=True)

    return frame["elapsed"].reset_index(drop=True), frame["value"].reset_index(drop=True)


def _elapsed_tick_labels(max_elapsed_s: float, count: int = 4) -> list[tuple[float, str]]:
    """Return (x-fraction, label) pairs for elapsed-time axis ticks."""
    if max_elapsed_s <= 0:
        return []
    labels = []
    for i in range(count):
        frac = i / max(count - 1, 1)
        sec = frac * max_elapsed_s
        label = format_duration(sec) or "0:00"
        labels.append((frac, label))
    return labels


def svg_telemetry_line(
    times: pd.Series,
    values: pd.Series,
    *,
    label: str,
    unit: str = "",
    color: str = "#a78bfa",
    width: int = 380,
    height: int = 140,
    total_duration_s: float | None = None,
    smooth_window_s: float | None = None,
    np_w: int | None = None,
) -> str:
    """Single-metric telemetry line chart (x-axis = elapsed time from start)."""
    elapsed, v = _prepare_telemetry(times, values, smooth_window_s=smooth_window_s)
    valid = v.notna()
    elapsed = elapsed[valid].reset_index(drop=True)
    v = v[valid].reset_index(drop=True)
    if len(elapsed) < 2:
        return ""

    data_max = float(elapsed.max()) if len(elapsed) else 0.0
    max_elapsed = max(data_max, float(total_duration_s or 0)) or data_max or 1.0
    y_min = float(v.min())
    y_max = float(v.max())
    if np_w is not None and np_w > 0:
        y_min = min(y_min, float(np_w))
        y_max = max(y_max, float(np_w))
    pad = max((y_max - y_min) * 0.08, 1)
    y_min -= pad
    y_max += pad

    margin = dict(l=40, r=10, t=28, b=24)
    inner_w = width - margin["l"] - margin["r"]
    inner_h = height - margin["t"] - margin["b"]

    def px(elapsed_s: float) -> float:
        return margin["l"] + inner_w * (float(elapsed_s) / max_elapsed)

    def py(val: float) -> float:
        ratio = (val - y_min) / (y_max - y_min) if y_max > y_min else 0.5
        return margin["t"] + inner_h * (1 - ratio)

    grid = []
    for tick in _nice_y_ticks(y_min, y_max, count=4):
        y = py(tick)
        grid.append(
            f'<line x1="{margin["l"]}" y1="{y:.1f}" x2="{width - margin["r"]}" y2="{y:.1f}" '
            f'stroke="rgba(255,255,255,0.06)" stroke-width="1"/>'
        )
        suffix = f" {unit}" if unit else ""
        grid.append(
            f'<text x="{margin["l"] - 5}" y="{y + 3.5:.1f}" text-anchor="end" '
            f'font-size="9" fill="#71717a">{tick}{suffix}</text>'
        )

    path_pts = " L ".join(
        f"{px(float(elapsed.iloc[i])):.1f},{py(float(v.iloc[i])):.1f}" for i in range(len(elapsed))
    )
    area_pts = (
        f"M {px(float(elapsed.iloc[0])):.1f},{margin['t'] + inner_h:.1f} L {path_pts} "
        f"L {px(float(elapsed.iloc[-1])):.1f},{margin['t'] + inner_h:.1f} Z"
    )

    np_line = ""
    if np_w is not None and np_w > 0:
        np_y = py(float(np_w))
        np_line = (
            f'<line x1="{margin["l"]}" y1="{np_y:.1f}" x2="{width - margin["r"]}" y2="{np_y:.1f}" '
            f'stroke="#ff6b2c" stroke-width="1.2" stroke-dasharray="4 3" opacity="0.85"/>'
            f'<text x="{width - margin["r"]}" y="{np_y - 3:.1f}" text-anchor="end" '
            f'font-size="8" fill="#ff6b2c">NP {int(np_w)}W</text>'
        )

    x_labels = []
    for frac, lbl in _elapsed_tick_labels(max_elapsed):
        x = margin["l"] + inner_w * frac
        x_labels.append(
            f'<text x="{x:.1f}" y="{height - 4}" text-anchor="middle" '
            f'font-size="9" fill="#71717a">{lbl}</text>'
        )

    subtitle = f"{smooth_window_s:.0f}s rolling avg" if smooth_window_s else ""
    title_html = (
        f'{label} <span style="font-weight:400;color:#71717a">· {subtitle}</span>'
        if subtitle
        else label
    )

    return f"""
    <div class="telemetry-chart">
      <div class="telemetry-chart-title">{title_html}</div>
      <svg viewBox="0 0 {width} {height}" width="100%" height="{height}" xmlns="http://www.w3.org/2000/svg">
        {''.join(grid)}
        {np_line}
        <path d="{area_pts}" fill="{color}" opacity="0.12"/>
        <path d="M {path_pts}" fill="none" stroke="{color}" stroke-width="2"/>
        {''.join(x_labels)}
      </svg>
    </div>"""


def svg_telemetry_stack(
    df: pd.DataFrame,
    sport: str,
    *,
    width: int = 380,
    total_duration_s: float | None = None,
    avg_np_w: int | None = None,
) -> str:
    """Stacked telemetry charts: HR, Altitude, Power (bike) or Pace (run)."""
    if df is None or df.empty or "Time" not in df.columns:
        return ""

    sport = sport.lower()
    times = df["Time"]
    charts: list[str] = []
    smooth_s = 30.0
    line_kw = dict(width=width, total_duration_s=total_duration_s)

    if "HeartRate" in df.columns:
        chart = svg_telemetry_line(
            times,
            df["HeartRate"],
            label="Heart Rate",
            unit="bpm",
            color="#a78bfa",
            smooth_window_s=smooth_s,
            **line_kw,
        )
        if chart:
            charts.append(chart)

    if "Altitude" in df.columns:
        chart = svg_telemetry_line(times, df["Altitude"], label="Altitude", unit="m", color="#6366f1", **line_kw)
        if chart:
            charts.append(chart)

    if sport == "cycling" and "Watts" in df.columns:
        chart = svg_telemetry_line(
            times,
            df["Watts"],
            label="Power",
            unit="W",
            color="#ff6b2c",
            smooth_window_s=smooth_s,
            np_w=avg_np_w,
            **line_kw,
        )
        if chart:
            charts.append(chart)
    elif sport == "running" and "Speed" in df.columns:
        speed_kmh = pd.to_numeric(df["Speed"], errors="coerce") * 3.6
        chart = svg_telemetry_line(
            times,
            speed_kmh,
            label="Speed",
            unit="km/h",
            color="#a78bfa",
            smooth_window_s=smooth_s,
            **line_kw,
        )
        if chart:
            charts.append(chart)

    if not charts:
        return ""
    return "".join(charts)


def svg_swim_splits_table(laps: list[dict]) -> str:
    rows = []
    for lap in laps:
        if lap.get("is_rest"):
            continue
        pace = lap.get("avg_pace_s_100m")
        pace_txt = f"{_fmt_pace_short(pace)}/100m" if pace else "—"
        dist = lap.get("distance_m")
        dist_txt = f"{int(dist)}" if dist else "—"
        dur = float(lap.get("time_s") or 0)
        rows.append(
            f"""<tr>
              <td>{lap.get('split', '—')}</td>
              <td>{format_duration(dur) or '—'}</td>
              <td>{dist_txt}</td>
              <td>{pace_txt}</td>
              <td>{int(lap['avg_hr']) if lap.get('avg_hr') else '—'}</td>
            </tr>"""
        )
    if not rows:
        return ""
    return f"""
    <table class="splits-table">
      <thead><tr><th>Split</th><th>Time</th><th>Dist</th><th>Pace</th><th>HR</th></tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>"""
