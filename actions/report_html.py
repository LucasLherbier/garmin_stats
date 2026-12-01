"""Mobile-friendly HTML activity reports — Garmin Analytics dark theme."""

from __future__ import annotations

import html
from datetime import datetime
from typing import Any

import pandas as pd

from actions.activity_splits import aggregate_selected_laps, resolve_sport
from actions.report_charts import (
    LIST_COLORS,
    hr_zone_seconds_from_laps,
    svg_bike_np_splits_table,
    svg_hr_zones,
    svg_hr_zones_from_seconds,
    svg_bike_workout_chart,
    svg_pace_workout_chart,
    svg_power_curve,
    svg_power_skills,
    svg_run_list_splits_table,
    svg_run_splits_table,
    svg_swim_splits_table,
    svg_telemetry_stack,
)
from actions.cycling_splits import power_from_csv
from actions.report_map import html_route_map_embed
from utils.pipeline.workout_summaries.parse_laps import normalize_laps_from_csv
from utils.pipeline.workout_summaries.parse_laps import format_duration, format_pace


REPORT_CSS = """
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:ital,opsz,wght@0,9..40,400;0,9..40,600;0,9..40,700;1,9..40,400&family=Outfit:wght@500;600;650;700&display=swap');
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: 'DM Sans', system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
  background: #07070c;
  color: #f5f5f7;
  -webkit-font-smoothing: antialiased;
}
.phone {
  max-width: 430px;
  width: 100%;
  margin: 0 auto;
  background: #07070c;
  min-height: 100vh;
}
.intro-top {
  padding: 16px 16px 12px;
}
.intro-top h1 {
  font-family: 'Outfit', 'DM Sans', system-ui, sans-serif;
  font-size: 22px;
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: -0.02em;
  color: #f5f5f7;
}
.intro-meta {
  padding: 12px 16px 10px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.07);
}
.map-wrap { width: 100%; line-height: 0; background: #12121a; }
.route-map-leaflet { z-index: 0; }
.leaflet-control-attribution { font-size: 9px !important; color: #71717a !important; }
.intro-meta .location {
  font-size: 14px;
  font-weight: 600;
  color: #f5f5f7;
  margin-bottom: 2px;
}
.intro-meta .when {
  font-size: 13px;
  color: #a1a1aa;
}
.intro-meta .effect {
  font-size: 14px;
  font-weight: 600;
  color: #a78bfa;
  margin-top: 6px;
}
.intro-meta .structure {
  font-size: 13px;
  line-height: 1.45;
  color: #a1a1aa;
  margin-top: 6px;
}
.workout-block {
  padding: 0 16px 16px;
  font-size: 14px;
  line-height: 1.55;
  color: #a1a1aa;
  white-space: pre-wrap;
}
.metrics-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0;
  margin: 0 16px 10px;
  border: 1px solid rgba(255, 255, 255, 0.07);
  border-radius: 24px;
  overflow: hidden;
  background: #12121a;
  box-shadow: 0 1px 0 rgba(255, 255, 255, 0.05), 0 12px 32px rgba(0, 0, 0, 0.28);
}
.metric {
  padding: 12px 14px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.07);
  border-right: 1px solid rgba(255, 255, 255, 0.07);
  text-align: center;
}
.metric:nth-child(2n) { border-right: none; }
.metric:nth-last-child(-n+2) { border-bottom: none; }
.metrics-grid.three-col { grid-template-columns: 1fr 1fr 1fr; }
.metrics-grid.three-col .metric:nth-child(2n) { border-right: 1px solid rgba(255, 255, 255, 0.07); }
.metrics-grid.three-col .metric:nth-child(3n) { border-right: none; }
.metric .label {
  font-size: 0.68rem;
  color: #71717a;
  letter-spacing: 0.01em;
  margin-bottom: 4px;
}
.metric .value {
  font-family: 'Outfit', 'DM Sans', system-ui, sans-serif;
  font-size: 0.92rem;
  font-weight: 650;
  letter-spacing: -0.03em;
  font-variant-numeric: tabular-nums;
  color: #f5f5f7;
  line-height: 1.15;
}
.section {
  margin: 0 16px 10px;
  padding: 16px;
  border: 1px solid rgba(255, 255, 255, 0.07);
  border-radius: 24px;
  background: #12121a;
  box-shadow: 0 1px 0 rgba(255, 255, 255, 0.05), 0 12px 32px rgba(0, 0, 0, 0.28);
}
.section.tone-bike {
  background: linear-gradient(165deg, rgba(255, 107, 44, 0.07) 0%, transparent 45%), #12121a;
  border-color: rgba(255, 107, 44, 0.12);
}
.section.tone-run {
  background: linear-gradient(165deg, rgba(167, 139, 250, 0.08) 0%, transparent 45%), #12121a;
  border-color: rgba(167, 139, 250, 0.12);
}
.section.tone-swim {
  background: linear-gradient(165deg, rgba(45, 212, 191, 0.07) 0%, transparent 45%), #12121a;
  border-color: rgba(45, 212, 191, 0.12);
}
.section-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 0 12px;
  font-family: 'Outfit', 'DM Sans', system-ui, sans-serif;
  font-size: 0.88rem;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: #f5f5f7;
}
.section-head .logo { color: #ff6b2c; font-weight: 800; font-size: 14px; }
.chart-wrap { padding: 0; overflow: hidden; }
.telemetry-stack { display: flex; flex-direction: column; gap: 14px; }
.telemetry-chart { position: relative; }
.telemetry-chart-title {
  font-size: 0.72rem;
  font-weight: 600;
  color: #71717a;
  margin-bottom: 4px;
  letter-spacing: 0.02em;
}
.splits-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.splits-table th {
  color: #71717a;
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.04em;
  padding: 4px 8px 2px;
  text-align: left;
  border-bottom: 1px solid rgba(255, 255, 255, 0.07);
}
.splits-table td {
  padding: 3px 8px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.05);
  vertical-align: middle;
  line-height: 1.2;
}
.split-km { font-weight: 600; color: #f5f5f7; width: 28px; }
.split-time { color: #a1a1aa; width: 44px; white-space: nowrap; font-size: 12px; }
.split-pace { font-weight: 600; color: #f5f5f7; width: 36px; }
.split-bar { width: auto; }
.split-bar span { display: block; height: 14px; border-radius: 2px; max-width: 100%; }
.split-elev, .split-hr { color: #a1a1aa; text-align: right; width: 32px; white-space: nowrap; }
.detail-splits-wrap { overflow-x: auto; -webkit-overflow-scrolling: touch; }
.detail-splits-table { min-width: 640px; font-size: 11px; }
.detail-splits-table th, .detail-splits-table td { white-space: nowrap; padding: 4px 6px; }
.route-map { display: block; width: 100%; height: auto; }
.route-map-img { display: block; width: 100%; height: auto; object-fit: cover; background: #12121a; }
.list-block {
  margin: 0 16px 10px;
  padding: 14px 16px 4px;
  border: 1px solid rgba(255, 255, 255, 0.07);
  border-radius: 24px;
  background: #12121a;
  box-shadow: 0 1px 0 rgba(255, 255, 255, 0.05), 0 12px 32px rgba(0, 0, 0, 0.28);
}
.list-block .list-name {
  padding: 0 16px 10px;
  font-size: 13px;
  font-weight: 600;
  color: #a78bfa;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  text-align: center;
}
.list-block .list-splits {
  padding: 0 0 8px;
}
.list-block .list-splits-head {
  padding: 8px 16px 4px;
  font-size: 13px;
  font-weight: 600;
  color: #a1a1aa;
}
.compare-table-wrap {
  padding: 0 12px 12px;
}
.compare-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  table-layout: fixed;
}
.compare-table th {
  color: #71717a;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.02em;
  padding: 8px 3px;
  text-align: center;
  border-bottom: 1px solid rgba(255, 255, 255, 0.07);
  white-space: normal;
  line-height: 1.2;
}
.compare-table td {
  padding: 10px 3px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.05);
  vertical-align: middle;
  color: #f5f5f7;
  text-align: center;
  line-height: 1.2;
}
.compare-table td:first-child,
.compare-table th:first-child {
  text-align: left;
  padding-left: 4px;
}
.compare-table td:first-child {
  font-weight: 700;
  color: #a78bfa;
  font-size: 13px;
}
.list-splits-block {
  border-top: 1px solid rgba(255, 255, 255, 0.07);
  padding: 6px 0 4px;
}
.list-splits-block .list-splits-head {
  padding: 6px 16px 2px;
  font-size: 13px;
  font-weight: 600;
  color: #a1a1aa;
}
.footer {
  padding: 24px 16px 32px;
  text-align: center;
  font-size: 11px;
  color: #71717a;
  background: #07070c;
}
"""


def _esc(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "—"
    return html.escape(str(value))


def _format_activity_datetime(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%B %d, %Y at %I:%M %p")
    text = str(value)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt).strftime("%B %d, %Y at %I:%M %p")
        except ValueError:
            continue
    return text


def _metric_block(label: str, value: str) -> str:
    return f'<div class="metric"><div class="label">{_esc(label)}</div><div class="value">{_esc(value)}</div></div>'


def _metrics_grid(pairs: list[tuple[str, str]]) -> str:
    return f'<div class="metrics-grid">{"".join(_metric_block(l, v) for l, v in pairs)}</div>'


def _avg_power_from_telemetry(telemetry_df: pd.DataFrame | None) -> int | None:
    if telemetry_df is None or telemetry_df.empty or "Watts" not in telemetry_df.columns:
        return None
    watts = pd.to_numeric(telemetry_df["Watts"], errors="coerce").dropna()
    watts = watts[watts > 0]
    if watts.empty:
        return None
    return int(round(float(watts.mean())))


def _avg_np_from_laps(laps: list[dict], sport: str) -> int | None:
    if sport != "cycling" or not laps:
        return None
    agg = aggregate_selected_laps(laps, list(range(len(laps))), sport)
    avg_np = agg.get("avg_np_w")
    return int(round(avg_np)) if avg_np is not None else None


def _avg_np_w_from_csv(csv_df: pd.DataFrame | None, sport: str) -> int | None:
    if sport != "cycling" or csv_df is None or csv_df.empty:
        return None
    _, avg_np = power_from_csv(csv_df)
    return int(round(avg_np)) if avg_np is not None else None


_BIKE_SPLIT_DETAIL_COLUMNS = [
    "Split",
    "Distance",
    "Time",
    "Moving Time",
    "Avg HR",
    "Max HR",
    "Avg Bike Cadence",
    "Elevation Gain",
    "Elev Loss",
    "Avg Speed",
    "Avg Temperature",
    "Avg Power",
    "Normalized Power",
    "Avg Moving Speed",
    "Max Bike Cadence",
    "Max Power",
    "Max Speed",
]

_RUN_SPLIT_DETAIL_COLUMNS = [
    "Split",
    "Distance",
    "Time",
    "Moving Time",
    "Avg Moving Pace",
    "Avg Pace",
    "Best Pace",
    "Avg HR",
    "Max HR",
    "Avg Run Cadence",
    "Calories",
    "Elevation Gain",
    "Elev Loss",
    "Avg Speed",
    "Avg Temperature",
    "Max Run Cadence",
    "Max Speed",
]


def _split_detail_columns(sport: str) -> list[str]:
    if sport == "cycling":
        return _BIKE_SPLIT_DETAIL_COLUMNS
    if sport == "running":
        return _RUN_SPLIT_DETAIL_COLUMNS
    return _BIKE_SPLIT_DETAIL_COLUMNS


def _format_split_cell(column: str, value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "—"
    if column == "Moving Time" and isinstance(value, (int, float)):
        return str(int(round(float(value))))
    if isinstance(value, float):
        return str(int(value)) if float(value).is_integer() else f"{value:.1f}"
    text = str(value).strip()
    if column == "Moving Time":
        return text.replace(".0", "")
    return text or "—"


def html_detail_splits_table(csv_df: pd.DataFrame | None, sport: str = "cycling") -> str:
    """Full Garmin lap CSV table (matches the app Split details section)."""
    if csv_df is None or csv_df.empty:
        return ""

    df = csv_df.copy()
    df.columns = [str(col).strip() for col in df.columns]
    df["Split"] = df["Split"].astype(str).str.strip()
    df = df[~df["Split"].str.lower().isin({"summary", "total"})]
    if df.empty:
        return ""

    columns = [col for col in _split_detail_columns(sport) if col in df.columns]
    header = "".join(f"<th>{_esc(col)}</th>" for col in columns)
    rows = []
    for _, row in df.iterrows():
        cells = "".join(
            f"<td>{_esc(_format_split_cell(col, row.get(col)))}</td>" for col in columns
        )
        rows.append(f"<tr>{cells}</tr>")

    return f"""
    <div class="detail-splits-wrap">
      <table class="splits-table detail-splits-table">
        <thead><tr>{header}</tr></thead>
        <tbody>{"".join(rows)}</tbody>
      </table>
    </div>"""


def _activity_summary_metrics(
    activity_row,
    sport: str,
    *,
    avg_np_w: int | None = None,
) -> list[tuple[str, str]]:
    sport = sport.lower()
    duration = activity_row.get("duration")
    distance = activity_row.get("distance")

    if sport == "running":
        dist_km = float(distance) if distance is not None and not pd.isna(distance) else None
        pace = format_pace(float(duration) / dist_km) if duration and dist_km and dist_km > 0 else "—"
        elev = activity_row.get("elevationGain")
        cal = activity_row.get("calories")
        hr = activity_row.get("averageHR")
        return [
            ("Distance", f"{dist_km:.2f} km" if dist_km is not None else "—"),
            ("Avg Pace", pace or "—"),
            ("Elapsed Time", format_duration(duration) if duration else "—"),
            ("Elevation Gain", f"{int(float(elev))} m" if elev is not None and not pd.isna(elev) else "—"),
            ("Calories", f"{int(cal):,} Cal" if cal is not None and not pd.isna(cal) else "—"),
            ("Avg Heart Rate", f"{int(hr)} bpm" if hr is not None and not pd.isna(hr) else "—"),
        ]

    if sport == "cycling":
        dist_km = float(distance) if distance is not None and not pd.isna(distance) else None
        elev = activity_row.get("elevationGain")
        speed = activity_row.get("averageSpeed")
        hr = activity_row.get("averageHR")
        return [
            ("Distance", f"{dist_km:.1f} km" if dist_km else "—"),
            ("Elevation Gain", f"{int(float(elev))} m" if elev is not None and not pd.isna(elev) else "—"),
            ("Moving Time", format_duration(duration) if duration else "—"),
            ("NP", f"{avg_np_w} W" if avg_np_w is not None else "—"),
            ("Avg Speed", f"{float(speed) * 3.6:.1f} km/h" if speed is not None and not pd.isna(speed) else "—"),
            ("Avg HR", f"{int(hr)} bpm" if hr is not None and not pd.isna(hr) else "—"),
        ]

    if sport == "swimming":
        dist_m = float(distance) * 1000.0 if distance is not None and not pd.isna(distance) else None
        if dist_m and dist_m >= 914:
            dist_label = f"{dist_m * 1.09361:.0f} yd"
        elif dist_m:
            dist_label = f"{dist_m:.0f} m"
        else:
            dist_label = "—"
        if duration and distance and float(distance) > 0:
            pace_100m = float(duration) / (float(distance) * 10.0)
            pace_label = f"{int(pace_100m) // 60}:{int(round(pace_100m)) % 60:02d} /100m"
        else:
            pace_label = "—"
        hr = activity_row.get("averageHR")
        max_hr = activity_row.get("maxHR")
        cal = activity_row.get("calories")
        return [
            ("Distance", dist_label),
            ("Moving Time", format_duration(duration) if duration else "—"),
            ("Avg Pace", pace_label),
            ("Avg Heart Rate", f"{int(hr)} bpm" if hr is not None and not pd.isna(hr) else "—"),
            ("Max Heart Rate", f"{int(max_hr)} bpm" if max_hr is not None and not pd.isna(max_hr) else "—"),
            ("Calories", f"{int(cal):,} Cal" if cal is not None and not pd.isna(cal) else "—"),
        ]

    return []


def _list_summary_metrics(agg: dict[str, Any], sport: str) -> list[tuple[str, str]]:
    """Selected-list averages as a Strava metrics grid (no power, no split labels)."""
    sport = sport.lower()

    if sport == "running":
        metrics = [
            ("Distance", f"{agg.get('distance_km', 0):.2f} km" if agg.get("distance_km") else "—"),
            ("Pace", agg.get("avg_pace") or "—"),
            ("Moving Time", agg.get("time") or "—"),
            ("Elevation Gain", f"{int(agg['elevation_gain_m'])} m" if agg.get("elevation_gain_m") is not None else "—"),
            ("Avg Heart Rate", f"{int(agg['avg_hr'])} bpm" if agg.get("avg_hr") is not None else "—"),
        ]
        if agg.get("avg_cadence") is not None:
            metrics.append(("Cadence", f"{int(round(agg['avg_cadence']))} spm"))
        if agg.get("avg_stride_m") is not None:
            metrics.append(("Stride Length", f"{agg['avg_stride_m'] * 100:.0f} cm"))
        return metrics

    if sport == "cycling":
        speed = agg.get("avg_speed_kmh")
        metrics = [
            ("Distance", f"{agg.get('distance_km', 0):.2f} km" if agg.get("distance_km") else "—"),
            ("Moving Time", agg.get("time") or "—"),
            ("NP", f"{int(round(agg['avg_np_w']))} W" if agg.get("avg_np_w") is not None else "—"),
            ("Cadence", f"{int(round(agg['avg_cadence']))} rpm" if agg.get("avg_cadence") is not None else "—"),
            ("Avg Speed", f"{speed:.1f} km/h" if speed is not None else "—"),
            ("Elevation Gain", f"{int(agg['elevation_gain_m'])} m" if agg.get("elevation_gain_m") is not None else "—"),
            ("Avg Heart Rate", f"{int(agg['avg_hr'])} bpm" if agg.get("avg_hr") is not None else "—"),
        ]
        return metrics

    if sport == "swimming":
        dist_m = agg.get("distance_m")
        return [
            ("Distance", f"{dist_m:.0f} m" if dist_m else "—"),
            ("Moving Time", agg.get("time") or "—"),
            ("Avg Pace", agg.get("avg_pace") or "—"),
            ("Avg Heart Rate", f"{int(agg['avg_hr'])} bpm" if agg.get("avg_hr") is not None else "—"),
        ]

    return []


def _comparison_row(name: str, agg: dict[str, Any], sport: str) -> dict[str, str]:
    """Compact comparison row for mobile (no Splits column)."""
    sport = sport.lower()

    def _n(val, fmt: str) -> str:
        return fmt.format(val) if val is not None else "—"

    if sport == "cycling":
        return {
            "List": name,
            "Dist": _n(agg.get("distance_km"), "{:.1f}"),
            "Time": agg.get("time") or "—",
            "NP": _n(agg.get("avg_np_w"), "{:.0f}"),
            "HR": _n(agg.get("avg_hr"), "{:.0f}"),
            "Cad": _n(agg.get("avg_cadence"), "{:.0f}"),
            "Elev": _n(agg.get("elevation_gain_m"), "{:.0f}"),
        }

    if sport == "running":
        return {
            "List": name,
            "Dist": _n(agg.get("distance_km"), "{:.1f}"),
            "Time": agg.get("time") or "—",
            "Pace": agg.get("avg_pace") or "—",
            "HR": _n(agg.get("avg_hr"), "{:.0f}"),
            "Cad": _n(agg.get("avg_cadence"), "{:.0f}"),
            "Elev": _n(agg.get("elevation_gain_m"), "{:.0f}"),
        }

    if sport == "swimming":
        dist_m = agg.get("distance_m")
        return {
            "List": name,
            "Dist": f"{dist_m:.0f}" if dist_m else "—",
            "Time": agg.get("time") or "—",
            "Pace": agg.get("avg_pace") or "—",
            "HR": _n(agg.get("avg_hr"), "{:.0f}"),
        }

    return {"List": name}


def _list_splits_html(
    laps: list[dict],
    picks: list[int],
    sport: str,
    *,
    bar_color: str | None = None,
    list_title: str | None = None,
) -> str:
    if not picks:
        return ""
    subset = [laps[i] for i in picks if 0 <= i < len(laps)]
    if not subset:
        return ""
    sport = sport.lower()
    if sport == "running":
        table = svg_run_list_splits_table(subset, bar_color=bar_color)
    elif sport == "cycling":
        table = svg_bike_np_splits_table(subset, bar_color=bar_color)
    else:
        table = svg_swim_splits_table(subset)
    if not table:
        return ""
    title = list_title or "Splits"
    return f'<div class="list-splits-block"><div class="list-splits-head">{_esc(title)}</div>{table}</div>'


def _list_comparison_table(rows: list[dict[str, str]]) -> str:
    if not rows:
        return ""
    columns = list(rows[0].keys())
    head = "".join(f"<th>{_esc(col)}</th>" for col in columns)
    body_rows = []
    for row in rows:
        cells = []
        for col in columns:
            val = row.get(col, "—")
            cells.append(f"<td>{_esc(val)}</td>")
        body_rows.append(f"<tr>{''.join(cells)}</tr>")
    return f"""
    <div class="compare-table-wrap">
      <table class="compare-table">
        <thead><tr>{head}</tr></thead>
        <tbody>{''.join(body_rows)}</tbody>
      </table>
    </div>"""


def _list_blocks_html(list_aggregates: list[dict[str, Any]], laps: list[dict], sport: str) -> str:
    if not list_aggregates:
        return ""

    compare_rows = []
    splits_parts = []
    for list_idx, item in enumerate(list_aggregates):
        name = f"#{list_idx + 1}"
        agg = item.get("agg") or {}
        picks = item.get("picks") or []
        if not agg:
            continue
        compare_rows.append(_comparison_row(name, agg, sport))
        list_color = LIST_COLORS[list_idx % len(LIST_COLORS)]
        list_time = agg.get("time") or "—"
        splits_html = _list_splits_html(
            laps,
            picks,
            sport,
            bar_color=list_color,
            list_title=f"{list_time} · {name}",
        )
        if splits_html:
            splits_parts.append(splits_html)

    if not compare_rows:
        return ""

    return (
        f'<div class="section"><div class="section-head">Split Comparison</div>'
        f'{_list_comparison_table(compare_rows)}'
        f'{"".join(splits_parts)}</div>'
    )


def _sport_tone_class(sport: str) -> str:
    return {
        "cycling": "tone-bike",
        "running": "tone-run",
        "swimming": "tone-swim",
    }.get(sport.lower(), "")


def _section_open(title: str, sport: str, *, logo: str = "") -> str:
    tone = _sport_tone_class(sport)
    logo_html = f'<span class="logo">{logo}</span> ' if logo else ""
    return f'<div class="section {tone}"><div class="section-head">{logo_html}{_esc(title)}</div>'


def _hr_zones_section(laps: list[dict], hr_series, sport: str) -> str:
    zones_svg = ""
    if hr_series is not None and not hr_series.empty:
        zones_svg = svg_hr_zones(hr_series)
    if not zones_svg and laps:
        zone_seconds, _ = hr_zone_seconds_from_laps(laps)
        zones_svg = svg_hr_zones_from_seconds(zone_seconds)
    if not zones_svg:
        return ""
    return (
        f'{_section_open("Heart Rate Zones", sport)}'
        f'<div class="chart-wrap">{zones_svg}</div></div>'
    )


def _telemetry_section(
    telemetry_df: pd.DataFrame | None,
    sport: str,
    *,
    total_duration_s: float | None = None,
    avg_np_w: int | None = None,
) -> str:
    if telemetry_df is None or telemetry_df.empty:
        return ""
    charts = svg_telemetry_stack(
        telemetry_df,
        sport,
        total_duration_s=total_duration_s,
        avg_np_w=avg_np_w,
    )
    if not charts:
        return ""
    return (
        f'{_section_open("Telemetry", sport)}'
        f'<div class="chart-wrap"><div class="telemetry-stack">{charts}</div></div></div>'
    )


def _activity_pace_label(activity_row) -> str | None:
    """Same label as the app (api/routes/sports.py _pace_from_speed)."""
    try:
        avg_speed = float(activity_row.get("averageSpeed") or 0)
    except (TypeError, ValueError):
        return None
    if not avg_speed or avg_speed <= 0 or pd.isna(avg_speed):
        return None
    p_m, p_s = divmod(int(60 / avg_speed * 60), 60)
    return f"{p_m}:{p_s:02d} /km"


def _run_body(laps: list[dict], hr_series, sport: str, *, avg_pace_label: str | None = None) -> str:
    parts = []
    zones = _hr_zones_section(laps, hr_series, sport)
    if zones:
        parts.append(zones)

    chart = svg_pace_workout_chart(laps, avg_pace_label=avg_pace_label)
    if chart:
        parts.append(
            f'{_section_open("Workout analysis", sport)}'
            f'<div class="chart-wrap">{chart}</div></div>'
        )
    return "".join(parts)


def _bike_body(
    laps: list[dict],
    power_profile: dict | None,
    hr_series,
    sport: str,
    *,
    avg_np_w: int | None = None,
) -> str:
    parts = []
    zones = _hr_zones_section(laps, hr_series, sport)
    if zones:
        parts.append(zones)

    workout_chart = svg_bike_workout_chart(laps, avg_np_w=avg_np_w)
    if workout_chart:
        parts.append(
            f'{_section_open("Workout analysis", sport)}'
            f'<div class="chart-wrap">{workout_chart}</div></div>'
        )

    if power_profile:
        curve = power_profile.get("power_curve") or {}
        skills_svg = svg_power_skills(curve)
        if skills_svg:
            parts.append(
                f'{_section_open("Power profile", sport)}'
                f'<div class="chart-wrap">{skills_svg}</div></div>'
            )
        curve_svg = svg_power_curve(curve, np_w=avg_np_w)
        if curve_svg:
            parts.append(
                f'{_section_open("Power curve", sport, logo="&gt;")}'
                f'<div class="chart-wrap">{curve_svg}</div></div>'
            )
    return "".join(parts)


def _splits_section(laps: list[dict], sport: str) -> str:
    if not laps:
        return ""
    sport = sport.lower()
    if sport == "running":
        table = svg_run_splits_table(laps)
    elif sport == "cycling":
        table = svg_bike_np_splits_table(laps)
    else:
        table = svg_swim_splits_table(laps)
    if not table:
        return ""
    return f'{_section_open("Splits", sport)}{table}</div>'


def _structure_summary(activity_row) -> str | None:
    text = activity_row.get("structure_summary")
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return None
    cleaned = str(text).strip()
    return cleaned or None


def _effect_label(activity_row) -> str | None:
    label = activity_row.get("trainingEffectLabel")
    if label is None or (isinstance(label, float) and pd.isna(label)):
        return None
    text = str(label).strip()
    if not text:
        return None
    cleaned = text.replace("_", " ")
    return " ".join(word.capitalize() for word in cleaned.split())


def _intro_html(
    activity_row,
    sport_label: str,
    title: str,
    when: str,
    track_points: list | None,
    *,
    effect_label: str | None = None,
    structure_summary: str | None = None,
    location_name: str | None = None,
    map_cache_path: str | None = None,
) -> tuple[str, bool]:
    effect_html = ""
    if effect_label:
        effect_html = f'<div class="effect">{_esc(effect_label)}</div>'

    structure_html = ""
    if structure_summary:
        structure_html = f'<div class="structure">{_esc(structure_summary)}</div>'

    map_html = ""
    uses_leaflet = False
    if track_points and len(track_points) >= 2:
        map_html = html_route_map_embed(track_points, cache_path=map_cache_path)

    location_text = (location_name or "").strip()
    meta_line = " · ".join(part for part in (when, location_text) if part)

    intro = f"""
    <div class="intro-top"><h1>{_esc(title)}</h1></div>
    <div class="intro-meta">
      {effect_html}
      <div class="when">{_esc(meta_line)}</div>
      {structure_html}
    </div>
    {map_html}"""
    return intro, uses_leaflet


def build_activity_report_html(
    activity_row,
    laps: list[dict],
    list_aggregates: list[dict[str, Any]] | None = None,
    *,
    power_profile: dict | None = None,
    hr_series: pd.Series | None = None,
    track_points: list | None = None,
    telemetry_df: pd.DataFrame | None = None,
    csv_splits_df: pd.DataFrame | None = None,
    avg_np_w: int | None = None,
    map_cache_path: str | None = None,
) -> str:
    sport = resolve_sport(activity_row)
    sport_label = {"running": "Run", "cycling": "Ride", "swimming": "Swim"}.get(sport, sport.title())
    title = activity_row.get("activityName") or f"{sport_label} Activity"
    when = _format_activity_datetime(activity_row.get("startTimeLocal"))
    effect_label = _effect_label(activity_row)
    structure_summary = _structure_summary(activity_row)

    resolved_np = avg_np_w or _avg_np_from_laps(laps, sport) or _avg_np_w_from_csv(csv_splits_df, sport)
    summary_metrics = _activity_summary_metrics(
        activity_row,
        sport,
        avg_np_w=resolved_np,
    )
    duration = activity_row.get("duration")
    total_duration_s = float(duration) if duration is not None and not pd.isna(duration) else None

    if sport == "running":
        sport_body = _run_body(
            laps, hr_series, sport, avg_pace_label=_activity_pace_label(activity_row)
        )
    elif sport == "cycling":
        sport_body = _bike_body(laps, power_profile, hr_series, sport, avg_np_w=resolved_np)
    else:
        sport_body = ""

    telemetry_html = _telemetry_section(
        telemetry_df,
        sport,
        total_duration_s=total_duration_s,
        avg_np_w=resolved_np,
    )
    splits_html = _splits_section(laps, sport)
    detail_splits_html = html_detail_splits_table(csv_splits_df, sport)
    if detail_splits_html:
        detail_splits_html = (
            f'{_section_open("Split details", sport)}{detail_splits_html}</div>'
        )

    # TODO: re-enable split list comparison blocks when list aggregates are wired up again.
    lists_html = _list_blocks_html(list_aggregates or [], laps, sport)
    lists_html = ""
    location_raw = activity_row.get("locationName")
    if location_raw is not None and not (isinstance(location_raw, float) and pd.isna(location_raw)):
        location_name = str(location_raw).strip() or None
    else:
        location_name = None

    intro_html, uses_leaflet = _intro_html(
        activity_row,
        sport_label,
        title,
        when,
        track_points,
        effect_label=effect_label,
        structure_summary=structure_summary,
        location_name=location_name,
        map_cache_path=map_cache_path,
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
  <title>{_esc(title)}</title>
  <style>{REPORT_CSS}</style>
</head>
<body>
  <div class="phone">
    {intro_html}
    {_metrics_grid(summary_metrics)}
    {sport_body}
    {lists_html}
    {telemetry_html}
    {splits_html}
    {detail_splits_html}
    <div class="footer">Garmin Analytics</div>
  </div>
</body>
</html>"""


def build_list_aggregates(
    laps: list[dict],
    list_picks: list[list[int]],
    sport: str,
    *,
    list_names: list[str] | None = None,
) -> list[dict[str, Any]]:
    aggregates = []
    for list_idx, picked in enumerate(list_picks):
        if not picked:
            continue
        agg = aggregate_selected_laps(laps, picked, sport)
        if not agg:
            continue
        default_name = f"List {list_idx + 1}"
        name = default_name
        if list_names and list_idx < len(list_names) and list_names[list_idx]:
            name = str(list_names[list_idx]).strip() or default_name
        aggregates.append({"name": name, "agg": agg, "picks": picked})
    return aggregates
