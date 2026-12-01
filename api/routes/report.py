import json
import os
import secrets
from datetime import date, datetime, timedelta, timezone

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

load_dotenv()

from actions.activity_splits import (
    laps_to_display_dataframe,
    parse_laps_field,
    resolve_sport,
)
from actions.report_assets import load_report_assets
from actions.report_html import build_activity_report_html, build_list_aggregates
from api.deps import get_query_fn
from api.routes.sports import (
    _load_activity_assets,
    _load_activity_summary,
    _merge_activity_detail,
)
from api.serializers import df_to_records, record_from_series, sanitize_payload
from utils import sql_queries as sql
from api.sync_scheduler import get_last_run_status, trigger_manual_sync
from utils.utils_gcp import (
    REPORT_PUBLIC_BASE_URL,
    REPORT_SHARE_EXPIRY_DAYS,
    publish_report_html,
    publish_shared_activity_json,
    query_bigquery_live,
    read_shared_activity_json,
    read_shared_report_html,
)

router = APIRouter(prefix="/report", tags=["report"])


class SplitListInput(BaseModel):
    name: str = ""
    indices: list[int] = Field(default_factory=list)


class GenerateReportRequest(BaseModel):
    activity_id: int
    split_lists: list[SplitListInput] = Field(default_factory=list)


class ShareActivityRequest(BaseModel):
    activity_id: int


class SyncRequest(BaseModel):
    password: str = ""


def _verify_sync_password(password: str) -> None:
    expected = os.getenv("UPLOAD_TO_GITHUB", "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Sync is not configured. Set UPLOAD_TO_GITHUB in the environment.",
        )
    if not secrets.compare_digest(password, expected):
        raise HTTPException(status_code=403, detail="Incorrect password.")


@router.post("/sync")
def trigger_sync(body: SyncRequest):
    _verify_sync_password(body.password)
    result = trigger_manual_sync()
    status = result.get("status")
    ok = status in ("started", "success", "busy")
    message = result.get("detail") or status
    if status == "busy":
        message = "Sync already running — showing progress…"
    return {
        "ok": ok,
        "message": message,
        "last_run": get_last_run_status(),
    }


@router.get("/activities")
def activities_by_date(date_str: str = date.today().isoformat()):
    df = query_bigquery_live(sql.get_activities_by_date_query(date_str))
    if df.empty:
        return {"date": date_str, "activities": []}

    df = df.copy()
    df["start_display"] = df["startTimeLocal"].astype(str).str[11:16]
    activities = []
    for _, row in df.iterrows():
        activities.append(
            {
                "activityId": int(row["activityId"]),
                "activityName": row.get("activityName") or "Activity",
                "activityTypeGrouped": row.get("activityTypeGrouped"),
                "startTimeLocal": str(row.get("startTimeLocal")),
                "startDisplay": row["start_display"],
                "label": (
                    f"{row['start_display']} · {row.get('activityName') or 'Activity'} "
                    f"({row.get('activityTypeGrouped', '?')})"
                ),
            }
        )
    return {"date": date_str, "activities": activities}


@router.get("/activities/{activity_id}")
def activity_report_detail(activity_id: int):
    detail_df = query_bigquery_live(sql.get_activity_report_query(activity_id))
    if detail_df.empty:
        raise HTTPException(status_code=404, detail="Activity not found")

    detail = record_from_series(detail_df.iloc[0])
    sport = resolve_sport(detail_df.iloc[0])
    laps = parse_laps_field(detail.get("laps"))

    return {
        "activity": detail,
        "sport": sport,
        "laps": laps,
        "laps_display": df_to_records(laps_to_display_dataframe(laps, sport)) if laps else [],
        "parse_status": detail.get("parse_status"),
    }


def _gcs_month(day_value) -> str:
    return str(day_value)[:7]


def _load_csv_splits(activity_id: int, day_value):
    from utils.utils_gcp import bucket, check_gcs_path_exists, read_csv_from_gcs

    if not bucket:
        return None
    month = _gcs_month(day_value)
    csv_path = f"data/raw/{month}/{activity_id}/{activity_id}.csv"
    if not check_gcs_path_exists(csv_path):
        return None
    return read_csv_from_gcs(csv_path)


def _build_report_html(activity_id: int):
    detail_df = query_bigquery_live(sql.get_activity_report_query(activity_id))
    if detail_df.empty:
        raise HTTPException(status_code=404, detail="Activity not found")

    detail_row = detail_df.iloc[0]
    sport = resolve_sport(detail_row)
    laps = parse_laps_field(detail_row.get("laps"))

    csv_df = _load_csv_splits(activity_id, detail_row.get("startTimeLocal") or detail_row.get("Day"))
    if csv_df is not None and not csv_df.empty:
        from utils.pipeline.workout_summaries.parse_laps import normalize_laps_from_csv
        from actions.cycling_splits import power_from_csv

        if not laps:
            laps, _ = normalize_laps_from_csv(csv_df, sport)
        avg_np_w = None
        if sport == "cycling":
            _, avg_np = power_from_csv(csv_df)
            avg_np_w = int(round(avg_np)) if avg_np is not None else None
    else:
        avg_np_w = None

    power_profile, hr_series, track_points, telemetry_df = load_report_assets(
        activity_id, detail_row.get("startTimeLocal"), sport
    )
    # Same folder as load_report_assets: the map PNG is rendered once, then served from GCS.
    start_local = detail_row.get("startTimeLocal")
    map_month = str(start_local)[:7] if start_local else date.today().strftime("%Y-%m")
    map_cache_path = f"data/raw/{map_month}/{activity_id}/{activity_id}_map.png"

    html_doc = build_activity_report_html(
        detail_row,
        laps,
        list_aggregates=None,
        power_profile=power_profile,
        hr_series=hr_series,
        track_points=track_points,
        telemetry_df=telemetry_df,
        csv_splits_df=csv_df,
        avg_np_w=avg_np_w,
        map_cache_path=map_cache_path,
    )
    return detail_row, html_doc


@router.post("/share")
def share_activity(body: ShareActivityRequest, query=Depends(get_query_fn)):
    """Freeze the activity page's data. The link renders the SAME React page (/r/<token>),
    so any section change in the app applies to shared links automatically."""
    detail = _merge_activity_detail(
        _load_activity_summary(body.activity_id, query),
        _load_activity_assets(body.activity_id, query),
    )
    now = datetime.now(timezone.utc)
    payload = {
        "version": 1,
        "activity_id": body.activity_id,
        "created_at": now.isoformat(),
        "expires_at": (now + timedelta(days=REPORT_SHARE_EXPIRY_DAYS)).isoformat(),
        "detail": sanitize_payload(detail),
    }
    token = publish_shared_activity_json(json.dumps(payload))
    if not token:
        raise HTTPException(status_code=503, detail="Could not publish the share link (storage unavailable).")
    return {
        "activity_id": body.activity_id,
        "share_url": f"{REPORT_PUBLIC_BASE_URL}/{token}",
        "share_expiry_days": REPORT_SHARE_EXPIRY_DAYS,
    }


@router.get("/shared/{token}")
def view_shared_activity(token: str):
    """Frozen activity-page payload for /r/<token> (404 when unknown or expired)."""
    raw = read_shared_activity_json(token)
    if not raw:
        raise HTTPException(status_code=404, detail="Shared activity not found.")
    payload = json.loads(raw)
    expires_at = payload.get("expires_at")
    if expires_at and datetime.fromisoformat(expires_at) < datetime.now(timezone.utc):
        raise HTTPException(status_code=404, detail="This share link has expired.")
    return payload["detail"]


@router.get("/r/{token}")
def view_shared_report(token: str):
    """Serve a published report via a short token (no long GCS signed URL)."""
    html_doc = read_shared_report_html(token)
    if not html_doc:
        raise HTTPException(status_code=404, detail="Report not found or link expired.")
    return HTMLResponse(content=html_doc, media_type="text/html; charset=utf-8")


@router.post("/generate")
def generate_report(body: GenerateReportRequest):
    detail_row, html_doc = _build_report_html(body.activity_id)

    date_str = str(detail_row.get("Day") or detail_row.get("startTimeLocal", ""))[:10]
    share_url, share_url_long, share_expiry_days = publish_report_html(
        html_doc, body.activity_id, date_str
    )

    return {
        "activity_id": body.activity_id,
        "html": html_doc,
        "share_url": share_url_long or share_url,
        "share_url_short": share_url if share_url_long else None,
        "share_url_long": share_url_long,
        "share_expiry_days": share_expiry_days,
    }


@router.get("/download/{activity_id}")
def download_report(activity_id: int):
    detail_row, html_doc = _build_report_html(activity_id)
    date_str = str(detail_row.get("Day") or detail_row.get("startTimeLocal", ""))[:10]
    filename = f"report_{activity_id}_{date_str}.html"
    return HTMLResponse(
        content=html_doc,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
