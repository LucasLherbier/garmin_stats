"""Precomputed per-activity FIT series files on GCS."""

from __future__ import annotations

import gzip
import json
import logging
from datetime import datetime, timezone
from io import BytesIO
from typing import Any

from fitparse import FitFile

from utils.utils_gcp import bucket, check_gcs_path_exists, save_to_gcs

logger = logging.getLogger(__name__)

SEMICIRCLE_TO_DEG = 180.0 / (2**31)

# Named FIT record fields written when the source has at least one value.
# unknown_* and 0%-populated fields are omitted after the one-pass read.
CORE_COLUMNS = (
    "elapsed_s",
    "hr",
    "cadence",
    "speed_mps",
    "watts",
    "altitude_m",
    "distance_m",
    "lat",
    "lon",
)
SCALAR_COLUMNS = (
    "temperature",
    "accumulated_power",
    "fractional_cadence",
    "left_pco",
    "right_pco",
    "left_right_balance",
)
PHASE_FIELDS = (
    "left_power_phase",
    "left_power_phase_peak",
    "right_power_phase",
    "right_power_phase_peak",
)


def series_blob_path(base_path: str, activity_id: int) -> str:
    return f"{base_path}/{activity_id}_series.json.gz"


def fit_blob_path(base_path: str, activity_id: int) -> str:
    return f"{base_path}/{activity_id}.fit"


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    number = _to_float(value)
    if number is None:
        return None
    return int(round(number))


def _round(value: Any, digits: int) -> float | None:
    number = _to_float(value)
    if number is None:
        return None
    return round(number, digits)


def _prefer(primary: Any, fallback: Any) -> Any:
    if primary is not None:
        return primary
    if fallback is not None:
        return fallback
    return None


def _as_utc(timestamp: Any) -> datetime | None:
    if timestamp is None:
        return None
    if isinstance(timestamp, datetime):
        if timestamp.tzinfo is None:
            return timestamp.replace(tzinfo=timezone.utc)
        return timestamp.astimezone(timezone.utc)
    return None


def _phase_pair(value: Any) -> tuple[float | None, float | None]:
    if value is None:
        return None, None
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return _round(value[0], 2), _round(value[1], 2)
    return _round(value, 2), None


def _session_header(fit: FitFile) -> dict[str, int]:
    header: dict[str, int] = {}
    for message in fit.get_messages("session"):
        fields = {field.name: field.value for field in message}
        garmin_np = _to_int(fields.get("normalized_power"))
        avg_power = _to_int(fields.get("avg_power"))
        if garmin_np is not None:
            header["garmin_np_w"] = garmin_np
        if avg_power is not None:
            header["avg_power_w"] = avg_power
        break
    return header


def build_series_payload(fit_bytes: bytes, activity_id: int) -> dict[str, Any]:
    """Build the columnar series payload from one FIT record pass."""
    fit = FitFile(BytesIO(fit_bytes))
    columns: dict[str, list] = {name: [] for name in CORE_COLUMNS + SCALAR_COLUMNS}
    for name in PHASE_FIELDS:
        columns[f"{name}_start"] = []
        columns[f"{name}_end"] = []

    start_time = None
    for message in fit.get_messages("record"):
        fields = {field.name: field.value for field in message}
        timestamp = _as_utc(fields.get("timestamp"))
        if timestamp is None:
            continue
        if start_time is None:
            start_time = timestamp

        native_speed = _prefer(fields.get("enhanced_speed"), fields.get("speed"))
        native_alt = _prefer(fields.get("enhanced_altitude"), fields.get("altitude"))
        native_dist = _prefer(fields.get("distance"), fields.get("enhanced_distance"))
        lat_raw = fields.get("position_lat")
        lon_raw = fields.get("position_long")
        lat = None if lat_raw is None else _round(float(lat_raw) * SEMICIRCLE_TO_DEG, 6)
        lon = None if lon_raw is None else _round(float(lon_raw) * SEMICIRCLE_TO_DEG, 6)

        elapsed = (timestamp - start_time).total_seconds()
        columns["elapsed_s"].append(int(elapsed) if elapsed == int(elapsed) else elapsed)
        columns["hr"].append(_to_int(fields.get("heart_rate")))
        columns["cadence"].append(_to_int(fields.get("cadence")))
        columns["speed_mps"].append(
            _round(native_speed, 2) if native_speed is not None else None
        )
        columns["watts"].append(_to_int(fields.get("power")))
        columns["altitude_m"].append(
            _round(native_alt, 1) if native_alt is not None else None
        )
        columns["distance_m"].append(
            _to_int(native_dist) if native_dist is not None else None
        )
        columns["lat"].append(lat)
        columns["lon"].append(lon)
        columns["temperature"].append(_to_int(fields.get("temperature")))
        columns["accumulated_power"].append(_to_int(fields.get("accumulated_power")))
        frac = fields.get("fractional_cadence")
        columns["fractional_cadence"].append(_round(frac, 2) if frac is not None else None)
        columns["left_pco"].append(_to_int(fields.get("left_pco")))
        columns["right_pco"].append(_to_int(fields.get("right_pco")))
        columns["left_right_balance"].append(_to_int(fields.get("left_right_balance")))
        for name in PHASE_FIELDS:
            start, end = _phase_pair(fields.get(name))
            columns[f"{name}_start"].append(start)
            columns[f"{name}_end"].append(end)

    if start_time is None or not columns["elapsed_s"]:
        raise ValueError("no timestamped FIT records")

    present = {
        name: values
        for name, values in columns.items()
        if name == "elapsed_s" or any(value is not None for value in values)
    }
    payload: dict[str, Any] = {
        "activity_id": int(activity_id),
        "start_time": start_time.isoformat().replace("+00:00", "Z"),
        "point_count": len(columns["elapsed_s"]),
        "columns": present,
    }
    payload.update(_session_header(FitFile(BytesIO(fit_bytes))))
    return payload


def encode_series_payload(payload: dict[str, Any]) -> tuple[bytes, bytes]:
    raw_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, compresslevel=9, mtime=0)
    return raw_bytes, gz_bytes


def generate_and_upload_series(
    activity_id: int,
    base_path: str,
    *,
    fit_bytes: bytes | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Write `{id}_series.json.gz` next to the FIT. Skip when the series already exists."""
    if bucket is None:
        raise RuntimeError("GCS bucket not initialized")

    series_path = series_blob_path(base_path, activity_id)
    if not overwrite and check_gcs_path_exists(series_path):
        return {"status": "skipped", "path": series_path, "reason": "exists"}

    fit_path = fit_blob_path(base_path, activity_id)
    if fit_bytes is None:
        if not check_gcs_path_exists(fit_path):
            raise FileNotFoundError(f"FIT missing: {fit_path}")
        fit_bytes = bucket.blob(fit_path).download_as_bytes()

    payload = build_series_payload(fit_bytes, activity_id)
    raw_bytes, gz_bytes = encode_series_payload(payload)
    if not save_to_gcs(gz_bytes, series_path, content_type="application/gzip"):
        raise RuntimeError(f"series upload failed: {series_path}")
    return {
        "status": "written",
        "path": series_path,
        "point_count": payload["point_count"],
        "raw_bytes": len(raw_bytes),
        "gzip_bytes": len(gz_bytes),
        "garmin_np_w": payload.get("garmin_np_w"),
        "avg_power_w": payload.get("avg_power_w"),
        "columns": list(payload["columns"]),
    }


def ensure_activity_series(
    activity_id: int,
    base_path: str,
    *,
    fit_bytes: bytes | None = None,
) -> None:
    """Best-effort series write for sync. Failures are logged and never raised."""
    try:
        if bucket is None:
            return
        fit_path = fit_blob_path(base_path, activity_id)
        series_path = series_blob_path(base_path, activity_id)
        if check_gcs_path_exists(series_path):
            return
        if fit_bytes is None and not check_gcs_path_exists(fit_path):
            return
        generate_and_upload_series(
            activity_id,
            base_path,
            fit_bytes=fit_bytes,
            overwrite=False,
        )
    except Exception:
        logger.exception("Series generation failed for activity %s", activity_id)
