import gzip
import json
import logging
from datetime import datetime

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query

from actions import utils as ut
from actions.activity_splits import laps_to_display_dataframe, parse_laps_field
from actions.cycling_splits import aggregate_selected_laps, power_from_csv
from actions.parse_fit import (
    fit_session_normalized_power,
    fit_track_points,
    parse_fit_to_dataframe,
)
from actions.parse_tcx_csv import parse_tcx_to_dataframe
from actions.power_curve import (
    POWER_CURVE_DURATIONS,
    duration_display_label,
    normalized_power_1hz,
    parse_fit_power_series,
    power_profile_from_fit,
    power_profile_from_telemetry,
    resample_power_to_1hz,
)
from actions.report_map import gpx_track_points
from actions.sport_metrics import period_metrics
from api.activity_facts import get_activity_facts
from api.deps import get_query_fn
from api.serializers import (
    df_to_records,
    record_from_series,
    safe_float,
    safe_int,
    safe_str,
    sanitize_payload,
)
from utils import sql_queries as sql
from utils.pipeline.fit_laps_export import fit_bytes_to_connect_lap_csv
from utils.pipeline.workout_summaries.parse_laps import normalize_laps_from_csv
from utils.utils_gcp import bucket, check_gcs_path_exists, query_bigquery_live, read_csv_from_gcs

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sports", tags=["sports"])

VALID_SPORTS = {"running", "cycling", "swimming"}
# Period filters on the sport pages: 12 weeks, 18 weeks, YTD, All.
SPORT_PAGE_WINDOWS = ("last_12", "last_18", "last_all", "all_time")


def _pace_from_speed(avg_speed: float) -> str:
    if not avg_speed or avg_speed <= 0:
        return "N/A"
    pace_min = 60 / avg_speed
    p_m, p_s = divmod(int(pace_min * 60), 60)
    return f"{p_m}:{p_s:02d} /km"


def _paginate_rows(df: pd.DataFrame, page_size: int) -> tuple[pd.DataFrame, bool]:
    has_more = len(df) > page_size
    return df.iloc[:page_size], has_more


def _serialize_activity_summary(row, sport: str) -> dict:
    avg_speed = safe_float(row.get("averageSpeed"))
    return {
        "activityId": safe_int(row.get("activityId")),
        "day": safe_str(row.get("Day")),
        "activityName": safe_str(row.get("activityName")),
        "locationName": safe_str(row.get("locationName")),
        "distance": round(safe_float(row.get("distance")), 2),
        "duration": ut.format_duration_no_days(row.get("duration")),
        "averageHR": safe_float(row.get("averageHR")),
        "averageSpeed": avg_speed,
        "pace": _pace_from_speed(avg_speed) if sport == "running" else None,
        "elevationGain": safe_float(row.get("elevationGain")),
        "averageSwolf": safe_float(row.get("averageSwolf")),
        "trainingEffectLabel": safe_str(row.get("trainingEffectLabel")),
    }


def _downsample_telemetry_df(df: pd.DataFrame, max_points: int = 800) -> pd.DataFrame:
    if len(df) <= max_points:
        return df.reset_index(drop=True)
    idx = np.linspace(0, len(df) - 1, max_points, dtype=int)
    return df.iloc[idx].reset_index(drop=True)


def _add_elapsed_seconds(df: pd.DataFrame) -> pd.DataFrame:
    if "Time" not in df.columns or df.empty:
        return df
    times = pd.to_datetime(df["Time"], errors="coerce")
    if times.isna().all():
        return df
    out = df.copy()
    out["elapsed_s"] = (times - times.iloc[0]).dt.total_seconds()
    return out


def _apply_power_profile(result: dict, profile: dict | None) -> None:
    if not profile:
        return
    curve = profile.get("power_curve", {})
    curve_np = profile.get("power_curve_np") or {}
    labels = [label for label in POWER_CURVE_DURATIONS if curve.get(label) is not None]
    result["power_profile"] = {
        "labels": labels,
        "display_labels": [duration_display_label(label) for label in labels],
        "values": [curve[label] for label in labels],
        "np_values": [curve_np.get(label) for label in labels],
        "seconds": [POWER_CURVE_DURATIONS[label] for label in labels],
        "skills": profile.get("power_skills"),
        "metadata": profile.get("metadata"),
    }


def _telemetry_from_dataframe(df: pd.DataFrame) -> list[dict] | None:
    cols = [
        c
        for c in ("Time", "HeartRate", "Cadence", "Speed", "Watts", "Altitude")
        if c in df.columns and df[c].notna().any()
    ]
    if not cols:
        return None
    telemetry_df = _add_elapsed_seconds(df[cols])
    telemetry_df = _downsample_telemetry_df(telemetry_df)
    out_cols = [c for c in (*cols, "elapsed_s") if c in telemetry_df.columns]
    return df_to_records(telemetry_df[out_cols])


def _cycling_power_from_laps(laps: list[dict] | None) -> tuple[int | None, int | None]:
    if not laps:
        return None, None
    agg = aggregate_selected_laps(laps, list(range(len(laps))))
    avg_power = agg.get("avg_power_w")
    avg_np = agg.get("avg_np_w")
    return (
        int(round(avg_power)) if avg_power is not None else None,
        int(round(avg_np)) if avg_np is not None else None,
    )


def _gcs_base_path(day_value, activity_id: int) -> str:
    if isinstance(day_value, str):
        activity_month = datetime.strptime(day_value[:10], "%Y-%m-%d").strftime("%Y-%m")
    else:
        activity_month = str(day_value)[:7]
    return f"data/raw/{activity_month}/{activity_id}"


def _load_activity_row(activity_id: int, query):
    df = query(sql.get_activity_by_id_query(activity_id))
    if df.empty:
        raise HTTPException(status_code=404, detail="Activity not found")
    row = df.iloc[0]
    sport_type = safe_str(row.get("activityTypeGrouped")) or "running"
    if sport_type not in VALID_SPORTS:
        raise HTTPException(status_code=404, detail="Activity not found")
    return row, sport_type


def _activity_payload(row, sport_type: str) -> dict:
    detail = record_from_series(row)
    avg_speed = float(row.get("averageSpeed") or 0)
    detail["pace"] = _pace_from_speed(avg_speed) if sport_type == "running" else None
    detail["durationFormatted"] = ut.format_duration_no_days(row.get("duration"))
    return detail


def _empty_enrichment_fields() -> dict:
    return {
        "structure_summary": None,
        "track": None,
        "splits": None,
        "telemetry": None,
        "avg_power_w": None,
        "avg_np_w": None,
        "power_profile": None,
        "workout_laps": None,
        "laps": None,
    }


def _apply_lap_csv(df_csv: pd.DataFrame, sport_type: str, result: dict) -> None:
    if sport_type == "cycling":
        avg_power, avg_np = power_from_csv(df_csv)
        if result.get("avg_power_w") is None and avg_power is not None:
            result["avg_power_w"] = int(round(avg_power))
        if result.get("avg_np_w") is None and avg_np is not None:
            result["avg_np_w"] = int(round(avg_np))
    df_laps = df_csv[df_csv["Split"] != "Summary"]
    if result.get("splits") is None:
        result["splits"] = df_to_records(df_laps)
    if result.get("laps") is None and sport_type in VALID_SPORTS:
        lap_rows, _detected = normalize_laps_from_csv(df_laps, sport_type)
        if lap_rows:
            result["laps"] = lap_rows


def _apply_workout_summary(activity_id: int, sport_type: str, result: dict) -> None:
    try:
        summary_df = query_bigquery_live(sql.get_workout_summary_detail_query(activity_id))
        if summary_df.empty:
            return
        summary_row = summary_df.iloc[0]
        structure = summary_row.get("structure_summary")
        if structure is not None and str(structure).strip() and str(structure).lower() != "nan":
            result["structure_summary"] = str(structure).strip()
        if summary_row.get("parse_status") != "ok":
            return
        laps = parse_laps_field(summary_row.get("laps"))
        if not laps:
            return
        result["laps"] = df_to_records(pd.DataFrame(laps))
        display_df = laps_to_display_dataframe(laps, sport_type)
        result["workout_laps"] = df_to_records(display_df)
        if sport_type == "cycling":
            avg_power_w, avg_np_w = _cycling_power_from_laps(laps)
            if avg_power_w is not None:
                result["avg_power_w"] = avg_power_w
            if avg_np_w is not None:
                result["avg_np_w"] = avg_np_w
    except Exception:
        pass


def _load_activity_summary(activity_id: int, query) -> dict:
    row, sport_type = _load_activity_row(activity_id, query)
    result = {
        "activity": _activity_payload(row, sport_type),
        "sport": sport_type,
        **_empty_enrichment_fields(),
    }
    if not bucket:
        return result
    base = _gcs_base_path(row.get("Day"), activity_id)
    csv_path = f"{base}/{activity_id}.csv"
    try:
        if check_gcs_path_exists(csv_path):
            _apply_lap_csv(read_csv_from_gcs(csv_path), sport_type, result)
    except Exception:
        pass
    return result


def _assets_cache_path(base: str, activity_id: int) -> str:
    return f"{base}/{activity_id}_assets.json"


def _read_assets_cache(cache_path: str) -> dict | None:
    try:
        if not check_gcs_path_exists(cache_path):
            return None
        cached = json.loads(bucket.blob(cache_path).download_as_text())
    except Exception:
        logger.exception("Assets cache read failed: %s", cache_path)
        return None
    if not isinstance(cached, dict):
        return None
    # Guarantee the same keys as a freshly computed response.
    return {**_empty_enrichment_fields(), **cached}


def _write_assets_cache(cache_path: str, result: dict) -> None:
    """Persist FIT-derived assets. A failed write never breaks the response."""
    if all(value is None for value in result.values()):
        # No raw files found yet: do not freeze an empty payload.
        return
    try:
        bucket.blob(cache_path).upload_from_string(
            json.dumps(sanitize_payload(result)),
            content_type="application/json",
        )
    except Exception:
        logger.exception("Assets cache write failed: %s", cache_path)


def _load_activity_assets(activity_id: int, query) -> dict:
    row, sport_type = _load_activity_row(activity_id, query)
    if not bucket:
        return _empty_enrichment_fields()

    base = _gcs_base_path(row.get("Day"), activity_id)
    cache_path = _assets_cache_path(base, activity_id)
    result = _read_assets_cache(cache_path)
    if result is None:
        result = _compute_activity_assets(activity_id, row, sport_type, base)
        _write_assets_cache(cache_path, result)

    # Live BigQuery workout_summaries overlay, never cached.
    _apply_workout_summary(activity_id, sport_type, result)
    return result


def _series_gcs_path(base: str, activity_id: int) -> str:
    return f"{base}/{activity_id}_series.json.gz"


def _read_activity_series(base: str, activity_id: int) -> dict | None:
    """Load a precomputed series file. Missing or unreadable files return None."""
    if not bucket:
        return None
    path = _series_gcs_path(base, activity_id)
    try:
        if not check_gcs_path_exists(path):
            return None
        payload = json.loads(
            gzip.decompress(bucket.blob(path).download_as_bytes()).decode("utf-8")
        )
    except Exception:
        logger.exception("Series read failed for activity %s", activity_id)
        return None
    if not isinstance(payload, dict):
        return None
    columns = payload.get("columns")
    point_count = payload.get("point_count")
    if not isinstance(columns, dict) or not isinstance(point_count, int) or point_count <= 0:
        return None
    elapsed = columns.get("elapsed_s")
    if not isinstance(elapsed, list) or len(elapsed) != point_count:
        return None
    for values in columns.values():
        if not isinstance(values, list) or len(values) != point_count:
            return None
    return payload


def _series_times(series: dict) -> pd.Series:
    start = pd.Timestamp(series.get("start_time"))
    if start.tzinfo is not None:
        start = start.tz_convert("UTC").tz_localize(None)
    elapsed = pd.to_timedelta(series["columns"]["elapsed_s"], unit="s")
    return pd.Series(start + elapsed)


def _apply_series_assets(series: dict, sport_type: str, result: dict) -> None:
    """Fill track, telemetry, NP, and power profile from a series payload."""
    columns = series["columns"]
    point_count = series["point_count"]
    times = _series_times(series)

    lat_col = columns.get("lat")
    lon_col = columns.get("lon")
    if isinstance(lat_col, list) and isinstance(lon_col, list):
        track = []
        for index in range(point_count):
            lat = lat_col[index]
            lon = lon_col[index]
            if lat is not None and lon is not None:
                track.append({"lat": lat, "lon": lon})
        if track:
            result["track"] = track

    telemetry_df = pd.DataFrame({"Time": times})
    if "hr" in columns:
        telemetry_df["HeartRate"] = columns["hr"]
    if "cadence" in columns:
        telemetry_df["Cadence"] = columns["cadence"]
    if "speed_mps" in columns:
        telemetry_df["Speed"] = [
            None if value is None else float(value) * 3.6
            for value in columns["speed_mps"]
        ]
    if "watts" in columns:
        telemetry_df["Watts"] = columns["watts"]
    if "altitude_m" in columns:
        telemetry_df["Altitude"] = columns["altitude_m"]
    telemetry = _telemetry_from_dataframe(telemetry_df)
    if telemetry:
        result["telemetry"] = telemetry

    header_avg_power = series.get("avg_power_w")
    if header_avg_power is not None:
        try:
            result["avg_power_w"] = int(round(float(header_avg_power)))
        except (TypeError, ValueError):
            pass

    header_np = series.get("garmin_np_w")
    if header_np is not None:
        try:
            result["avg_np_w"] = int(round(float(header_np)))
        except (TypeError, ValueError):
            header_np = None

    if sport_type == "cycling" and "watts" in columns:
        watts = pd.Series(columns["watts"], dtype="float64")
        if watts.notna().any():
            _apply_power_profile(result, power_profile_from_telemetry(times, watts))
            if result.get("avg_np_w") is None:
                np_val = normalized_power_1hz(resample_power_to_1hz(times, watts))
                if np_val is not None:
                    result["avg_np_w"] = int(round(np_val))


def _apply_fit_lap_splits(row, sport_type: str, fit_path: str, result: dict) -> bytes | None:
    """Derive lap splits from FIT when no lap CSV is present. Returns FIT bytes if read."""
    if result.get("splits") or not check_gcs_path_exists(fit_path):
        return None
    fit_content = bucket.blob(fit_path).download_as_bytes()
    activity_type = safe_str(row.get("activityType")) or sport_type
    derived = fit_bytes_to_connect_lap_csv(fit_content, activity_type=activity_type)
    if derived is not None and not derived.empty:
        _apply_lap_csv(derived, sport_type, result)
    return fit_content


def _compute_activity_assets(activity_id: int, row, sport_type: str, base: str) -> dict:
    """FIT/GPX/TCX/CSV-derived assets (immutable once synced)."""
    result = _empty_enrichment_fields()
    gpx_path = f"{base}/{activity_id}.gpx"
    csv_path = f"{base}/{activity_id}.csv"
    tcx_path = f"{base}/{activity_id}.tcx"
    fit_path = f"{base}/{activity_id}.fit"
    fit_content: bytes | None = None

    series = _read_activity_series(base, activity_id)
    if series is not None:
        try:
            _apply_series_assets(series, sport_type, result)
            try:
                if check_gcs_path_exists(csv_path):
                    _apply_lap_csv(read_csv_from_gcs(csv_path), sport_type, result)
            except Exception:
                pass
            try:
                _apply_fit_lap_splits(row, sport_type, fit_path, result)
            except Exception:
                logger.exception("FIT lap parse failed for activity %s", activity_id)
            return result
        except Exception:
            logger.exception("Series assets failed for activity %s", activity_id)
            result = _empty_enrichment_fields()

    try:
        if check_gcs_path_exists(gpx_path):
            points = gpx_track_points(bucket.blob(gpx_path).download_as_bytes())
            result["track"] = [{"lat": lat, "lon": lon} for lat, lon in points]
    except Exception:
        pass

    try:
        if check_gcs_path_exists(csv_path):
            _apply_lap_csv(read_csv_from_gcs(csv_path), sport_type, result)
    except Exception:
        pass

    try:
        if check_gcs_path_exists(tcx_path):
            tcx_content = bucket.blob(tcx_path).download_as_bytes()
            df_tcx = parse_tcx_to_dataframe(tcx_content)
            result["telemetry"] = _telemetry_from_dataframe(df_tcx)
            if sport_type == "cycling":
                if check_gcs_path_exists(fit_path):
                    fit_content = bucket.blob(fit_path).download_as_bytes()
                    _apply_power_profile(result, power_profile_from_fit(fit_content))
                elif "Watts" in df_tcx.columns:
                    _apply_power_profile(
                        result, power_profile_from_telemetry(df_tcx["Time"], df_tcx["Watts"])
                    )
    except Exception:
        logger.exception("TCX/power parse failed for activity %s", activity_id)

    try:
        if check_gcs_path_exists(fit_path):
            if fit_content is None:
                fit_content = bucket.blob(fit_path).download_as_bytes()

            if not result.get("splits"):
                activity_type = safe_str(row.get("activityType")) or sport_type
                derived = fit_bytes_to_connect_lap_csv(
                    fit_content, activity_type=activity_type
                )
                if derived is not None and not derived.empty:
                    _apply_lap_csv(derived, sport_type, result)

            if not result["track"]:
                points = fit_track_points(fit_content)
                if points:
                    result["track"] = [{"lat": lat, "lon": lon} for lat, lon in points]
            if not result["telemetry"]:
                result["telemetry"] = _telemetry_from_dataframe(
                    parse_fit_to_dataframe(fit_content)
                )
            if sport_type == "cycling" and result["avg_np_w"] is None:
                garmin_np = fit_session_normalized_power(fit_content)
                if garmin_np is not None:
                    result["avg_np_w"] = garmin_np
                else:
                    np_val = normalized_power_1hz(parse_fit_power_series(fit_content))
                    if np_val is not None:
                        result["avg_np_w"] = int(round(np_val))
    except Exception:
        logger.exception("FIT parse failed for activity %s", activity_id)

    # Power curve is independent of NP: avg_np_w is often already set from the
    # FIT-derived lap CSV above, which used to skip this step silently.
    if sport_type == "cycling" and not result["power_profile"] and fit_content is not None:
        try:
            _apply_power_profile(result, power_profile_from_fit(fit_content))
        except Exception:
            logger.exception("FIT power profile failed for activity %s", activity_id)
        if not result["power_profile"]:
            logger.warning("No power profile produced from FIT for activity %s", activity_id)

    return result


def _merge_activity_detail(summary: dict, assets: dict) -> dict:
    merged = {**summary}
    for key, value in assets.items():
        if value is not None:
            merged[key] = value
    return merged


@router.get("/{sport}/summary")
def summary(sport: str):
    """Metrics and weekly chart points for every period filter, computed from one cached dataset."""
    if sport not in VALID_SPORTS:
        raise HTTPException(status_code=400, detail=f"Invalid sport: {sport}")
    facts = get_activity_facts()
    if facts.empty:
        return {"sport": sport, "periods": []}
    periods = period_metrics(facts, sport, windows=SPORT_PAGE_WINDOWS, with_points=True)
    return {"sport": sport, "periods": periods}


@router.get("/{sport}/activities")
def activities(
    sport: str,
    offset: int = Query(0, ge=0),
    page_size: int = Query(3, ge=1, le=50, alias="pageSize"),
):
    if sport not in VALID_SPORTS:
        raise HTTPException(status_code=400, detail=f"Invalid sport: {sport}")

    facts = get_activity_facts()
    df = facts[facts["activityTypeGrouped"] == sport] if not facts.empty else facts
    page_df, has_more = _paginate_rows(df.iloc[offset:], page_size)
    items = [_serialize_activity_summary(row, sport) for _, row in page_df.iterrows()]

    return {
        "sport": sport,
        "offset": offset,
        "page_size": page_size,
        "has_more": has_more,
        "activities": items,
    }


@router.get("/activities/{activity_id}/summary")
def activity_detail_summary(activity_id: int, query=Depends(get_query_fn)):
    return _load_activity_summary(activity_id, query)


@router.get("/activities/{activity_id}/assets")
def activity_detail_assets(activity_id: int, query=Depends(get_query_fn)):
    return _load_activity_assets(activity_id, query)


@router.get("/activities/{activity_id}")
def activity_detail(activity_id: int, query=Depends(get_query_fn)):
    return _merge_activity_detail(
        _load_activity_summary(activity_id, query),
        _load_activity_assets(activity_id, query),
    )
