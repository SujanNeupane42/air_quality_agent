#!/usr/bin/env python3
"""
Hourly OpenAQ "latest PM2.5" sync. Runs on the HOST via cron and overwrites DATA/latest.parquet.

This is VAYU's sync/sync_latest.py without the archive: no hourly history copies, no per-run log
files, nothing to prune. The fetch, the validity rules and the columns are unchanged.

What one run does (see sync/README.md for setup):
    1. Re-fetches metadata for EVERY OpenAQ pm25 location (reference monitors
       AND low-cost sensors) — every run, never cached, so stations OpenAQ
       adds/removes appear within the hour (~20 API requests).
    2. Fetches the newest PM2.5 value per station worldwide via the bulk
       /parameters/2/latest endpoint with NO time filter (~30-60 API
       requests). One value per sensor = its newest; several sensors at one
       location -> the newest wins.
    3. Drops invalid values (sentinels -1/999/-999/9999, non-positive; no
       upper cap) and values measured more than MAX_AGE_HOURS (4) before the
       run started, and exports every remaining station, each flagged by the
       is_reference_grade column (OpenAQ's isMonitor). So every row of the
       file is a reading at most 4 hours old at sync time; datetime_utc says
       when each value was measured.
    4. Precomputes each station's local measurement time (TimezoneFinder,
       cached per station in sync/state/tz_cache.json).
    5. Atomically replaces DATA/latest.parquet.

Failure behavior: ANY error leaves the previous latest.parquet untouched.
Exit code 0 = success/skip, 1 = failed run.

Logs: printed to stderr; the cron line appends them to sync/logs/sync_latest.log.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

# --- Configuration -----------------------------------------------------------
PROJECT_DIR = Path(__file__).resolve().parents[1]      # .../air_quality_agent
OUT_FILE = PROJECT_DIR / "DATA" / "latest.parquet"    # the sandbox reads it as /data/latest.parquet
STATE_DIR = PROJECT_DIR / "sync" / "state"           
PAGE_SIZE = 1000
PM25_PARAMETER_ID = 2
API_BASE = "https://api.openaq.org/v3"
REQUEST_TIMEOUT = 30
MAX_ATTEMPTS = 4         
PAUSE_BETWEEN_REQUESTS = 5   
SENTINEL_VALUES = {-1.0, 999.0, -999.0, 9999.0}
MAX_AGE_HOURS = 4       

logger = logging.getLogger("sync_latest")


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)sZ %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stderr,
    )
    logging.Formatter.converter = time.gmtime 


# --- HTTP with retries -------------------------------------------------------
def make_session() -> requests.Session:
    api_key = os.environ.get("OPENAQ_API_KEY", "")
    if not api_key:
        env_file = PROJECT_DIR / ".env"
        if env_file.exists():
            for line in env_file.read_text().splitlines():
                if line.strip().startswith("OPENAQ_API_KEY="):
                    api_key = line.split("=", 1)[1].strip().strip("'\"")
                    break
    if not api_key:
        raise RuntimeError(f"OPENAQ_API_KEY not found in the environment or in {PROJECT_DIR / '.env'}")
    session = requests.Session()
    session.headers.update({"X-API-Key": api_key})
    return session


def get_json(session: requests.Session, path: str, **params) -> dict:
    """GET with Retry-After-aware 429 handling and backoff on 5xx/timeouts."""
    url = f"{API_BASE}{path}"
    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            r = session.get(url, params=params, timeout=REQUEST_TIMEOUT)
            if r.status_code == 429:
                wait = int(r.headers.get("Retry-After", 10) or 10)
                logger.warning("429 rate-limited on %s (attempt %s/%s); sleeping %ss",
                               path, attempt, MAX_ATTEMPTS, wait)
                time.sleep(wait)
                continue
            if r.status_code >= 500:
                logger.warning("HTTP %s on %s (attempt %s/%s)",
                               r.status_code, path, attempt, MAX_ATTEMPTS)
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
            return r.json()
        except (requests.exceptions.Timeout,
                requests.exceptions.ConnectionError,
                ValueError) as exc:  # ValueError = malformed JSON body
            last_error = exc
            logger.warning("Request failed on %s (attempt %s/%s): %s",
                           path, attempt, MAX_ATTEMPTS, exc)
            time.sleep(2 ** attempt)
    raise RuntimeError(f"OpenAQ request kept failing: {path} ({last_error})")


def paginate(session: requests.Session, path: str, **params) -> tuple[list, int]:
    """Fetch every page (limit=PAGE_SIZE) until a short page; return (rows, requests)."""
    rows, page = [], 1
    while True:
        time.sleep(PAUSE_BETWEEN_REQUESTS)
        payload = get_json(session, path, limit=PAGE_SIZE, page=page, **params)
        batch = payload.get("results", []) or []
        rows.extend(batch)
        if len(batch) < PAGE_SIZE:
            return rows, page
        page += 1


# --- Steps -------------------------------------------------------------------
def fetch_pm25_locations(session: requests.Session) -> pd.DataFrame:
    """Metadata for EVERY OpenAQ pm25 location — refetched EVERY run.

    Covers reference-grade monitors AND low-cost air sensors in one sweep;
    OpenAQ's ``isMonitor`` flag becomes the exported ``is_reference_grade``
    column."""
    raw, n_requests = paginate(session, "/locations", parameters_id=PM25_PARAMETER_ID)
    locs = pd.DataFrame(
        {
            "locations_id": r.get("id"),
            "station": r.get("name"),
            "country": (r.get("country") or {}).get("code"),
            "provider": (r.get("provider") or {}).get("name"),
            "is_reference_grade": bool(r.get("isMonitor")),
            "ref_lat": (r.get("coordinates") or {}).get("latitude"),
            "ref_lon": (r.get("coordinates") or {}).get("longitude"),
        }
        for r in raw
    )
    n_reference = int(locs["is_reference_grade"].sum())
    logger.info(
        "pm25 locations fetched: %s (%s reference-grade, %s low-cost) in %s requests",
        len(locs), n_reference, len(locs) - n_reference, n_requests,
    )
    return locs


def fetch_latest_values(session: requests.Session) -> tuple[pd.DataFrame, dict]:
    """Newest pm25 value per station (all station types), no time filter.

    Every sensor's newest value comes back regardless of age; values older
    than MAX_AGE_HOURS at run time are dropped here, so a station whose
    newest value is older than that is not in the file."""
    raw, n_requests = paginate(session, f"/parameters/{PM25_PARAMETER_ID}/latest")
    frame = pd.DataFrame(
        {
            "locations_id": r.get("locationsId"),
            "sensors_id": r.get("sensorsId"),
            "pm25": r.get("value"),
            "datetime_utc": (r.get("datetime") or {}).get("utc"),
            "lat": (r.get("coordinates") or {}).get("latitude"),
            "lon": (r.get("coordinates") or {}).get("longitude"),
        }
        for r in raw
    )
    counts = {"sensors_fetched": len(frame), "requests": n_requests}
    if frame.empty:
        return frame, counts

    frame["datetime_utc"] = pd.to_datetime(frame["datetime_utc"], utc=True, errors="coerce")
    counts["dropped_no_datetime"] = int(frame["datetime_utc"].isna().sum())
    frame = frame.dropna(subset=["datetime_utc"])

    values = pd.to_numeric(frame["pm25"], errors="coerce")
    sentinel = values.isin(list(SENTINEL_VALUES))
    nonpositive = ~sentinel & (values.isna() | (values <= 0))
    counts["dropped_sentinel"] = int(sentinel.sum())
    counts["dropped_nonpositive_or_nan"] = int(nonpositive.sum())
    frame = frame[~sentinel & ~nonpositive]

    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=MAX_AGE_HOURS)
    too_old = frame["datetime_utc"] < cutoff
    counts[f"dropped_older_than_{MAX_AGE_HOURS}h"] = int(too_old.sum())
    frame = frame[~too_old]

    # One row per station: several pm25 sensors can report at a location -> newest wins.
    before = len(frame)
    frame = frame.sort_values("datetime_utc").drop_duplicates("locations_id", keep="last")
    counts["deduped_extra_sensors"] = before - len(frame)
    counts["stations_valid"] = len(frame)
    return frame.reset_index(drop=True), counts


def attach_local_time(frame: pd.DataFrame) -> pd.DataFrame:
    """Add tz_name + datetime_local per station, with a persistent tz cache.

    Timezone lookups are the slow part (TimezoneFinder), so results are cached in
    tz_cache.json keyed by locations_id — only stations never seen before cost a
    lookup. If timezonefinder is unavailable, local time falls back to UTC.
    """
    cache_path = STATE_DIR / "tz_cache.json"
    try:
        tz_cache: dict = json.loads(cache_path.read_text())
    except (OSError, ValueError):
        tz_cache = {}

    missing = [
        (int(row.locations_id), float(row.lat), float(row.lon))
        for row in frame.itertuples()
        if str(int(row.locations_id)) not in tz_cache
        and pd.notna(row.lat) and pd.notna(row.lon)
    ]
    if missing:
        try:
            from timezonefinder import TimezoneFinder
            tf = TimezoneFinder()
            for loc_id, lat, lon in missing:
                tz_cache[str(loc_id)] = tf.timezone_at(lat=lat, lng=lon) or "UTC"
            logger.info("timezone lookups computed for %s new stations", len(missing))
        except Exception as exc:
            logger.warning("timezone lookup unavailable (%s); using UTC for %s stations",
                           exc, len(missing))
            for loc_id, _lat, _lon in missing:
                tz_cache.setdefault(str(loc_id), "UTC")
        tmp = cache_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(tz_cache))
        os.replace(tmp, cache_path)

    tz_names, local_times = [], []
    for row in frame.itertuples():
        tz_name = tz_cache.get(str(int(row.locations_id)), "UTC")
        try:
            local_dt = row.datetime_utc.astimezone(ZoneInfo(tz_name))
        except Exception:
            tz_name, local_dt = "UTC", row.datetime_utc
        tz_names.append(tz_name)
        local_times.append(local_dt.isoformat())
    out = frame.copy()
    out["tz_name"] = tz_names
    out["datetime_local"] = local_times
    return out


def atomic_write_parquet(frame: pd.DataFrame, path: Path) -> None:
    tmp = path.with_suffix(".parquet.tmp")
    frame.to_parquet(tmp, index=False)
    os.replace(tmp, path)  # atomic on POSIX: readers see old or new, never partial


def run() -> int:
    started = datetime.now(timezone.utc)
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    setup_logging()

    # Never let two runs overlap (e.g. a hung run + the next cron tick).
    lock_file = open(STATE_DIR / "sync_latest.lock", "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        logger.info("another sync_latest run is still in progress; skipping this tick")
        return 0

    logger.info("run started (valid values at most %sh old; out=%s)", MAX_AGE_HOURS, OUT_FILE)

    session = make_session()
    locations = fetch_pm25_locations(session)
    if locations.empty:
        raise RuntimeError("pm25 location list came back empty; aborting run")

    latest, counts = fetch_latest_values(session)
    for key, value in counts.items():
        logger.info("latest fetch: %s = %s", key, value)
    if latest.empty:
        raise RuntimeError("no valid pm25 values at all; aborting run "
                           "(previous file left in place)")

    # Every station with a valid value of the last MAX_AGE_HOURS is exported (flagged by
    # is_reference_grade); only rows whose location has vanished from the metadata between the two fetches drop out.
    merged = locations.merge(latest, on="locations_id", how="inner")
    n_reference = int(merged["is_reference_grade"].sum())
    logger.info(
        "stations with a valid value: %s exported (%s reference-grade, "
        "%s low-cost; %s dropped with no location metadata)",
        len(merged), n_reference, len(merged) - n_reference,
        counts["stations_valid"] - len(merged),
    )
    if n_reference == 0:
        raise RuntimeError("zero reference-grade stations after intersect; aborting run")

    merged["lat"] = merged["lat"].fillna(merged["ref_lat"])
    merged["lon"] = merged["lon"].fillna(merged["ref_lon"])
    merged = merged.drop(columns=["ref_lat", "ref_lon"])
    before_coords = len(merged)
    merged = merged.dropna(subset=["lat", "lon"])
    if len(merged) < before_coords:
        logger.info("dropped %s stations with no coordinates from either source",
                    before_coords - len(merged))

    merged = attach_local_time(merged)
    merged["synced_at_utc"] = started.isoformat(timespec="seconds")
    column_order = ["locations_id", "sensors_id", "station", "country", "provider",
                    "is_reference_grade", "pm25", "datetime_utc", "tz_name",
                    "datetime_local", "lat", "lon", "synced_at_utc"]
    merged = merged[column_order]

    atomic_write_parquet(merged, OUT_FILE)
    logger.info("exported %s stations -> %s", len(merged), OUT_FILE)
    logger.info("run finished OK in %.1fs",
                (datetime.now(timezone.utc) - started).total_seconds())
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:
        # Any failure: the previous latest.parquet is untouched; record and fail.
        if logging.getLogger().handlers:
            logger.error("run FAILED:\n%s", traceback.format_exc())
        else:
            print(traceback.format_exc(), file=sys.stderr)
        sys.exit(1)
