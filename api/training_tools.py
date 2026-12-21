"""Read-only Garmin training tools shared by MCP and in-app chat.

MCP_STUB_QUERIES=1 swaps the BigQuery call for fixtures so local checks do not
query BigQuery. Leave it unset in production.
"""

from __future__ import annotations

import logging
import math
import os
import re
from datetime import date, timedelta
from typing import Any, Callable

import pandas as pd

from actions.cycling_splits import parse_laps_field
from actions.sport_metrics import activity_np_from_laps
from utils import sql_queries as sql

logger = logging.getLogger(__name__)

MAX_WINDOW_DAYS = 366
ROW_LIMIT = 100
_STUB_ENV = "MCP_STUB_QUERIES"
_stub_warned = False

READ_ONLY_INSTRUCTIONS = (
    "Read-only access to Lucas's Garmin training history. "
    "activity_date is the activity's local start date (YYYY-MM-DD). "
    "Distance is kilometers, duration is seconds, heart rate is beats per minute, "
    "elevation gain is meters, and normalized power is watts (null when the activity "
    "has no power laps). These tools do not return GPS tracks, telemetry series, "
    "or any location."
)


def _window(days: int) -> tuple[date, date]:
    if isinstance(days, bool) or not isinstance(days, int):
        raise ValueError("days must be an integer")
    if days < 1 or days > MAX_WINDOW_DAYS:
        raise ValueError(f"days must be between 1 and {MAX_WINDOW_DAYS}")
    end = date.today()
    return end - timedelta(days=days), end


def _optional_sport(sport: str | None) -> str | None:
    if sport is None:
        return None
    text = str(sport).strip()
    return text or None


def _search_window(date_from: str | None, date_to: str | None) -> tuple[date, date]:
    start = _parse_date(date_from, "date_from")
    end = _parse_date(date_to, "date_to")
    today = date.today()
    if start is None and end is None:
        return today - timedelta(days=365), today
    if start is not None and end is None:
        if (today - start).days > MAX_WINDOW_DAYS:
            raise ValueError(
                f"date_from is more than {MAX_WINDOW_DAYS} days ago; pass date_to within {MAX_WINDOW_DAYS} days"
            )
        if start > today:
            raise ValueError("date_from is after today")
        return start, today
    if start is None and end is not None:
        return end - timedelta(days=MAX_WINDOW_DAYS), end
    assert start is not None and end is not None
    if end < start:
        raise ValueError("date_to is before date_from")
    if (end - start).days > MAX_WINDOW_DAYS:
        raise ValueError(f"date range cannot exceed {MAX_WINDOW_DAYS} days")
    return start, end


def _parse_date(value: str | None, name: str) -> date | None:
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ValueError(f"{name} must be YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{name} must be YYYY-MM-DD") from exc


def _optional_distance(min_distance_km: float | None) -> float | None:
    if min_distance_km is None:
        return None
    if isinstance(min_distance_km, bool) or not isinstance(min_distance_km, (int, float)):
        raise ValueError("min_distance_km must be a number of kilometers")
    distance = float(min_distance_km)
    if not math.isfinite(distance) or distance < 0 or distance > 10000:
        raise ValueError("min_distance_km must be between 0 and 10000")
    return distance


def _query(sql_text: str) -> pd.DataFrame:
    global _stub_warned
    if os.getenv(_STUB_ENV) == "1":
        if not _stub_warned:
            logger.warning("MCP_STUB_QUERIES is set; training tools are not reading BigQuery")
            _stub_warned = True
        return _stub_dataframe(sql_text)
    try:
        from api.deps import get_query_fn

        frame = get_query_fn()(sql_text)
    except Exception:
        logger.exception("Training query failed")
        raise ValueError("Training data query failed") from None
    if frame is None:
        return pd.DataFrame()
    return frame


def _stub_dataframe(sql_text: str) -> pd.DataFrame:
    """Fixtures for local JSON-RPC and chat checks. Dispatched by the SQL comment tag."""
    if "mcp:recent_activities" in sql_text:
        return _activity_frame(_STUB_ROWS)
    if "mcp:search_activities" in sql_text:
        return _activity_frame(_STUB_ROWS[:1])
    if "mcp:activity_detail" in sql_text:
        row = dict(_STUB_ROWS[0])
        row["structure_summary"] = "4 x 5 min"
        row["lap_count"] = 4
        return pd.DataFrame([row])
    if "mcp:training_totals" in sql_text:
        return pd.DataFrame(
            [
                {
                    "sport": "cycling",
                    "activity_count": 2,
                    "distance_km": 80.0,
                    "duration_s": 10800.0,
                    "elevation_gain_m": 400.0,
                },
                {
                    "sport": "running",
                    "activity_count": 3,
                    "distance_km": 30.0,
                    "duration_s": 7200.0,
                    "elevation_gain_m": 100.0,
                },
            ]
        )
    logger.error("Training stub has no fixture for this query")
    raise ValueError("Training data query failed")


_STUB_LAPS = (
    '[{"split":"REST","distance_km":0.0,"time_s":30,"moving_time_s":30},'
    '{"split":"0","distance_km":0.01,"time_s":5,"moving_time_s":5,"normalized_power_w":50},'
    '{"split":"1","distance_km":5.0,"time_s":900,"moving_time_s":900,"normalized_power_w":200},'
    '{"split":"2","distance_km":5.0,"time_s":1000,"moving_time_s":1000,"normalized_power_w":180}]'
)

_STUB_ROWS = [
    {
        "activity_id": 1001,
        "activity_date": "2026-12-15",
        "sport": "cycling",
        "name": "Stub ride",
        "distance_km": 40.0,
        "duration_s": 3600.0,
        "avg_hr_bpm": 142.0,
        "elevation_gain_m": 220.0,
        "laps": _STUB_LAPS,
    },
    {
        "activity_id": 1002,
        "activity_date": "2026-12-14",
        "sport": "running",
        "name": "Stub run",
        "distance_km": 10.0,
        "duration_s": 3000.0,
        "avg_hr_bpm": 150.0,
        "elevation_gain_m": 40.0,
        "laps": None,
    },
]


def _activity_frame(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def _clean_number(value: Any, digits: int | None = None) -> float | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if digits is None:
        return number
    return round(number, digits)


def _clean_int(value: Any) -> int | None:
    number = _clean_number(value, 0)
    if number is None:
        return None
    return int(number)


def _text(value: Any) -> str | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    return text or None


def _normalized_power(laps_value: Any) -> int | None:
    watts = activity_np_from_laps(laps_value)
    if watts is None:
        return None
    try:
        number = float(watts)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return int(round(number))


def _summary_row(row: dict) -> dict[str, Any]:
    return {
        "activity_id": _clean_int(row.get("activity_id")),
        "activity_date": (_text(row.get("activity_date")) or "")[:10] or None,
        "sport": _text(row.get("sport")),
        "name": _text(row.get("name")),
        "distance_km": _clean_number(row.get("distance_km"), 3),
        "duration_s": _clean_number(row.get("duration_s"), 1),
        "avg_hr_bpm": _clean_int(row.get("avg_hr_bpm")),
        "elevation_gain_m": _clean_number(row.get("elevation_gain_m"), 1),
        "normalized_power_w": _normalized_power(row.get("laps")),
    }


def _records(frame: pd.DataFrame) -> list[dict]:
    if frame is None or frame.empty:
        return []
    if "activity_id" in frame.columns:
        frame = frame.drop_duplicates(subset=["activity_id"], keep="first")
    return frame.to_dict(orient="records")


def _activity_list(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return [_summary_row(row) for row in _records(frame)]


def _lap_candidate(lap: dict) -> dict[str, Any] | None:
    label = str(lap.get("split") or "").strip()
    if "REST" in label.upper():
        return None
    distance = _clean_number(lap.get("distance_km"))
    duration = _clean_number(lap.get("moving_time_s"))
    if duration is None or duration <= 0:
        duration = _clean_number(lap.get("time_s"))
    if distance is None or duration is None or distance <= 0 or duration <= 0:
        return None
    return {
        "split": label or None,
        "distance_km": round(distance, 3),
        "duration_s": round(duration, 1),
        "pace_s_per_km": round(duration / distance, 1),
        "speed_kmh": round(distance / (duration / 3600.0), 2),
    }


def _lap_summary(laps_value: Any, lap_count_value: Any) -> dict[str, Any]:
    laps = parse_laps_field(laps_value)
    usable = [item for item in (_lap_candidate(lap) for lap in laps) if item is not None]
    solid = [item for item in usable if item["distance_km"] >= 0.05 and item["duration_s"] >= 10]
    pool = solid or usable
    fastest = min(pool, key=lambda item: item["pace_s_per_km"]) if pool else None
    slowest = max(pool, key=lambda item: item["pace_s_per_km"]) if pool else None
    count = len(laps) if laps else _clean_int(lap_count_value)
    return {"lap_count": count, "fastest_lap": fastest, "slowest_lap": slowest}


def recent_activities(days: int = 30, sport: str | None = None) -> dict[str, Any]:
    """List up to 100 recent activities. activity_date is the local start date (YYYY-MM-DD). Distance is kilometers, duration is seconds, heart rate is bpm, elevation gain is meters, and normalized power is watts or null.

    Returns activities whose local start date falls in the window
    ending on the server's current date and going back `days` days (default 30,
    maximum 366). `sport` filters activityTypeGrouped (for example running,
    cycling, or swimming). Omit it for every sport.

    Each activity has activity_id, activity_date (local, YYYY-MM-DD), sport,
    name, distance_km, duration_s, avg_hr_bpm, elevation_gain_m, and
    normalized_power_w. Normalized power is duration-weighted watts from laps,
    or null when those laps have no power.

    Does not return a GPS track, a telemetry series, or any location.
    """
    start, end = _window(days)
    chosen = _optional_sport(sport)
    frame = _query(sql.get_mcp_recent_activities_query(start.isoformat(), end.isoformat(), chosen, ROW_LIMIT))
    return {
        "days": days,
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "sport": chosen,
        "activities": _activity_list(frame),
    }


def activity_detail(activity_id: int) -> dict[str, Any]:
    """One activity by Garmin activity_id. Same local-date summary fields and units as recent_activities, plus structure_summary and a compact lap summary. No GPS, telemetry, or location.

    Returns the same summary fields as recent_activities, plus structure_summary
    (the short workout-structure line from workout_summaries, null when that
    activity was not summarized) and lap_summary. lap_summary has lap_count plus
    the fastest and slowest lap: split, distance_km, duration_s, pace_s_per_km,
    and speed_kmh. Fastest means the lowest pace. Rest laps and very short laps
    are skipped when longer laps exist.

    Does not return the GPS track, a telemetry series, the lap-by-lap series,
    or any location, including home location.
    """
    if isinstance(activity_id, bool) or not isinstance(activity_id, int):
        raise ValueError("activity_id must be an integer")
    frame = _query(sql.get_mcp_activity_detail_query(activity_id))
    rows = _records(frame)
    if not rows:
        return {"error": "Activity not found", "activity_id": activity_id}
    row = rows[0]
    detail = _summary_row(row)
    summary = _text(row.get("structure_summary"))
    detail["structure_summary"] = summary
    detail["lap_summary"] = _lap_summary(row.get("laps"), row.get("lap_count"))
    return detail


def training_totals(days: int = 30) -> dict[str, Any]:
    """Per-sport totals for a window of local start dates. Each sport has activity_count, distance in kilometers, duration in seconds, and elevation gain in meters.

    `days` is the window length ending on the server's current date (default 30,
    maximum 366). Activities are included by their local start date. Each sport
    has activity_count, distance_km, duration_s, and elevation_gain_m.
    """
    start, end = _window(days)
    frame = _query(sql.get_mcp_training_totals_query(start.isoformat(), end.isoformat()))
    sports = []
    for row in _records(frame):
        sports.append(
            {
                "sport": _text(row.get("sport")),
                "activity_count": _clean_int(row.get("activity_count")),
                "distance_km": _clean_number(row.get("distance_km"), 3),
                "duration_s": _clean_number(row.get("duration_s"), 1),
                "elevation_gain_m": _clean_number(row.get("elevation_gain_m"), 1),
            }
        )
    return {
        "days": days,
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "sports": sports,
    }


def search_activities(
    sport: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_distance_km: float | None = None,
) -> dict[str, Any]:
    """Search activities by sport, local start date (YYYY-MM-DD), and minimum distance in kilometers. Same fields and units as recent_activities, at most 100 rows.

    date_from and date_to are local start dates, YYYY-MM-DD. If both are omitted,
    the search covers the last 365 days through the server's current date. The
    span cannot exceed 366 days. min_distance_km is kilometers. Returns the same
    fields as recent_activities, newest first, at most 100 rows.

    Does not return a GPS track, a telemetry series, or any location.
    """
    start, end = _search_window(date_from, date_to)
    chosen = _optional_sport(sport)
    distance = _optional_distance(min_distance_km)
    frame = _query(
        sql.get_mcp_search_activities_query(
            start.isoformat(),
            end.isoformat(),
            chosen,
            distance,
            ROW_LIMIT,
        )
    )
    return {
        "sport": chosen,
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "min_distance_km": distance,
        "activities": _activity_list(frame),
    }


def _as_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        return int(value.strip())
    raise ValueError(f"{name} must be an integer")


def _as_optional_int(value: Any, name: str, default: int) -> int:
    if value is None or value == "":
        return default
    return _as_int(value, name)


def _as_optional_float(value: Any, name: str) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError as exc:
            raise ValueError(f"{name} must be a number") from exc
    raise ValueError(f"{name} must be a number")


def _as_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "recent_activities": recent_activities,
    "activity_detail": activity_detail,
    "training_totals": training_totals,
    "search_activities": search_activities,
}

TOOL_NAMES = tuple(_HANDLERS)

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "recent_activities",
        "description": recent_activities.__doc__ or "",
        "parameters": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "Window length in days ending today. Default 30, maximum 366.",
                },
                "sport": {
                    "type": "string",
                    "description": "Optional sport filter such as running, cycling, or swimming.",
                },
            },
        },
    },
    {
        "name": "activity_detail",
        "description": activity_detail.__doc__ or "",
        "parameters": {
            "type": "object",
            "properties": {
                "activity_id": {
                    "type": "integer",
                    "description": "Garmin activity_id.",
                },
            },
            "required": ["activity_id"],
        },
    },
    {
        "name": "training_totals",
        "description": training_totals.__doc__ or "",
        "parameters": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "Window length in days ending today. Default 30, maximum 366.",
                },
            },
        },
    },
    {
        "name": "search_activities",
        "description": search_activities.__doc__ or "",
        "parameters": {
            "type": "object",
            "properties": {
                "sport": {
                    "type": "string",
                    "description": "Optional sport filter such as running, cycling, or swimming.",
                },
                "date_from": {
                    "type": "string",
                    "description": "Inclusive local start date, YYYY-MM-DD.",
                },
                "date_to": {
                    "type": "string",
                    "description": "Inclusive local start date, YYYY-MM-DD.",
                },
                "min_distance_km": {
                    "type": "number",
                    "description": "Minimum distance in kilometers.",
                },
            },
        },
    },
]


def call_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run one shared read-only tool. Unknown names and bad arguments become an error object."""
    args = arguments or {}
    try:
        if name == "recent_activities":
            return recent_activities(
                _as_optional_int(args.get("days"), "days", 30),
                _as_optional_str(args.get("sport")),
            )
        if name == "activity_detail":
            return activity_detail(_as_int(args.get("activity_id"), "activity_id"))
        if name == "training_totals":
            return training_totals(_as_optional_int(args.get("days"), "days", 30))
        if name == "search_activities":
            return search_activities(
                _as_optional_str(args.get("sport")),
                _as_optional_str(args.get("date_from")),
                _as_optional_str(args.get("date_to")),
                _as_optional_float(args.get("min_distance_km"), "min_distance_km"),
            )
        return {"error": f"Unknown tool: {name}"}
    except ValueError as exc:
        return {"error": str(exc)}
