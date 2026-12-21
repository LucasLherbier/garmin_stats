"""Backfill precomputed FIT series files on GCS.

FIT folders only. Skips activities that already have a series file.
Does not query BigQuery and does not overwrite raw FIT/GPX/TCX/CSV files.

Example:
  python scripts/backfill_activity_series.py
  python scripts/backfill_activity_series.py --workers 4
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from dotenv import load_dotenv

load_dotenv(_ROOT / ".env")

from utils.pipeline.activity_series import generate_and_upload_series, series_blob_path
from utils.utils_gcp import bucket

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)

PROGRESS_EVERY = 50


def _list_fit_activities() -> list[tuple[str, int]]:
    found: dict[tuple[str, int], None] = {}
    if bucket is None:
        return []
    for blob in bucket.list_blobs(prefix="data/raw/"):
        parts = blob.name.split("/")
        if len(parts) < 5:
            continue
        month, activity_id, filename = parts[2], parts[3], parts[4]
        if not activity_id.isdigit():
            continue
        if filename == f"{activity_id}.fit":
            found[(month, int(activity_id))] = None
    return sorted(found)


def _process_one(month: str, activity_id: int) -> dict:
    base_path = f"data/raw/{month}/{activity_id}"
    try:
        result = generate_and_upload_series(activity_id, base_path, overwrite=False)
        result["activity_id"] = activity_id
        result["month"] = month
        return result
    except Exception as exc:
        logger.exception("Series backfill failed for %s/%s", month, activity_id)
        return {
            "status": "failed",
            "activity_id": activity_id,
            "month": month,
            "path": series_blob_path(base_path, activity_id),
            "reason": str(exc),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill FIT series files on GCS.")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    if bucket is None:
        logger.error("GCS bucket is not configured.")
        return 1

    activities = _list_fit_activities()
    total = len(activities)
    logger.info("FIT activities found: %s", total)
    if total == 0:
        return 0

    written = 0
    skipped = 0
    failed = 0
    gzip_added = 0
    failures: list[dict] = []
    done = 0
    lock = threading.Lock()

    workers = max(1, int(args.workers))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(_process_one, month, activity_id)
            for month, activity_id in activities
        ]
        for future in as_completed(futures):
            result = future.result()
            with lock:
                done += 1
                status = result.get("status")
                if status == "written":
                    written += 1
                    gzip_added += int(result.get("gzip_bytes") or 0)
                elif status == "skipped":
                    skipped += 1
                else:
                    failed += 1
                    failures.append(result)
                    logger.error(
                        "FAILED %s/%s: %s",
                        result.get("month"),
                        result.get("activity_id"),
                        result.get("reason"),
                    )
                if done % PROGRESS_EVERY == 0 or done == total:
                    logger.info(
                        "Progress %s/%s written=%s skipped=%s failed=%s gzip_added=%s",
                        done,
                        total,
                        written,
                        skipped,
                        failed,
                        gzip_added,
                    )

    logger.info(
        "Done written=%s skipped=%s failed=%s gzip_added=%s",
        written,
        skipped,
        failed,
        gzip_added,
    )
    for item in failures:
        logger.info(
            "failure %s/%s %s",
            item.get("month"),
            item.get("activity_id"),
            item.get("reason"),
        )
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
