#!/usr/bin/env python3
"""
NASA/AERONET PM2.5 forecast sync. Runs on the HOST via cron and overwrites DATA/forecast.parquet.

This is VAYU's sync/sync_forecast.py with two changes:
  - no archive: no raw geojson history, no per-run log files, nothing to prune;
  - the three network files are written as ONE long table, one row per forecast point and
    3-hour value (the feed has one row per point and UTC day with eight value columns).

NASA publishes ONE new model run per day per network (EMBASSY / OpenAQ / AAQE) at an
unpredictable time, so this script polls often (cron: every hour, 3 light requests) and
only WRITES when something changed:

    1. For each network, search back from today (up to MAX_DAYS_BACK days) for the newest
       {date}_forecast.geojson.
    2. Compare (model run date, content sha256) with sync/state/forecast_manifest.json.
       Nothing changed in any network -> log "unchanged" and touch nothing, so
       synced_at_utc in the file only moves on a REAL new model run.
    3. Something changed -> rebuild the long table from all three networks and atomically
       replace DATA/forecast.parquet, then update the manifest.

Failure behavior: a network that cannot be fetched keeps its rows from the previous file.
Exit 0 unless ALL networks failed.

Logs: printed to stderr; the cron line appends them to sync/logs/sync_forecast.log.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

# --- Configuration -----------------------------------------------------------
PROJECT_DIR = Path(__file__).resolve().parents[1]       
OUT_FILE = PROJECT_DIR / "DATA" / "forecast.parquet"    # the sandbox reads it as /data/forecast.parquet
STATE_DIR = PROJECT_DIR / "sync" / "state"             
FULL_FILE = STATE_DIR / "forecast_full.parquet"         # same table with network + point_id; only used to keep a failed network's rows
ENDPOINTS = {                                           # one file per network and day: {url}{YYYYMMDD}_forecast.geojson
    "EMBASSY": "https://aeronet.gsfc.nasa.gov/aws_aq_forecast/DoS/",
    "OpenAQ": "https://aeronet.gsfc.nasa.gov/aws_aq_forecast/OpenAQ/",
    "AAQE": "https://aeronet.gsfc.nasa.gov/aws_aq_forecast/AAQE/",
}
MAX_DAYS_BACK = 3         # how many days to search backward for the newest file
FETCH_TIMEOUT = 60        # seconds per request
MAX_ATTEMPTS = 3          # per URL: retried on 5xx/timeouts (404 = try previous day)
SLOTS = ["130", "430", "730", "1030", "1330", "1630", "1930", "2230"]   # the eight 3-hour values of a UTC day: 01:30 ... 22:30

logger = logging.getLogger("sync_forecast")


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)sZ %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stderr,
    )
    logging.Formatter.converter = time.gmtime  


def parse_geojson_text(text: str) -> dict | None:
    """Tolerant parse: NaN/Infinity tokens in the numeric feed map to None instead of failing."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        try:
            return json.loads(text, parse_constant=lambda _: None)
        except json.JSONDecodeError as exc:
            snippet = text[max(0, exc.pos - 80): exc.pos + 80]
            logger.error("geojson parse failed at pos %s: %r", exc.pos, snippet)
            return None


def fetch_newest_run(base_url: str):
    """Search back from today for the newest published forecast file.

    Returns (raw_text, parsed_dict, date) or (None, None, None) when no file
    exists in the window (NASA can lag; not an error by itself).
    """
    for days_ago in range(MAX_DAYS_BACK):
        date = datetime.now(timezone.utc) - timedelta(days=days_ago)
        url = f"{base_url}{date.strftime('%Y%m%d')}_forecast.geojson"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                r = requests.get(url, timeout=FETCH_TIMEOUT)
            except (requests.exceptions.Timeout,
                    requests.exceptions.ConnectionError) as exc:
                logger.warning("fetch failed (attempt %s/%s) %s: %s",
                               attempt, MAX_ATTEMPTS, url, exc)
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 200:
                parsed = parse_geojson_text(r.text)
                if parsed and parsed.get("features"):
                    logger.info("found %s (%s features)", url, len(parsed["features"]))
                    return r.text, parsed, date
                logger.warning("file at %s had no parseable features", url)
                break  # malformed/empty for this date -> try previous day
            if r.status_code >= 500:
                logger.warning("HTTP %s (attempt %s/%s) %s",
                               r.status_code, attempt, MAX_ATTEMPTS, url)
                time.sleep(2 ** attempt)
                continue
            logger.info("HTTP %s %s", r.status_code, url)  # 404 = not published yet
            break
    return None, None, None


def geojson_to_long(parsed: dict, network: str, model_run_date: str) -> pd.DataFrame:
    """One row per forecast point and 3-hour value.

    The feed has one feature per point and UTC day, with the eight 3-hour values of that day in
    eight columns: 3HR_PM_CONC_CNN(130) ... 3HR_PM_CONC_CNN(2230), the number being HHMM in UTC.
    """
    rows = []
    for feature in parsed["features"]:
        row = (feature.get("properties") or {}).copy()
        coords = (feature.get("geometry") or {}).get("coordinates") or [None, None]
        row["lon"] = coords[0]
        row["lat"] = coords[1]
        rows.append(row)
    wide = pd.DataFrame(rows)
    day = pd.to_datetime(wide["UTC_DATE"].astype(str), utc=True)  
    parts = []
    for slot in SLOTS:
        hours, minutes = int(slot) // 100, int(slot) % 100         # "1330" -> 13 h 30 min
        parts.append(pd.DataFrame({
            "network": network,
            "point_id": wide["Station"].astype(str),
            "site_name": wide["Site_Name"],
            "lat": wide["lat"],
            "lon": wide["lon"],
            "datetime_utc": day + pd.Timedelta(hours=hours, minutes=minutes),
            "pm25": pd.to_numeric(wide[f"3HR_PM_CONC_CNN({slot})"], errors="coerce"),
            "aqi": pd.to_numeric(wide[f"3HR_AQI({slot})"], errors="coerce"),
            "daily_aqi": pd.to_numeric(wide["DAILY_AQI"], errors="coerce"),
            "model_run_date": model_run_date,
        }))
    return pd.concat(parts, ignore_index=True)


def atomic_write(path: Path, writer) -> None:
    tmp = path.with_name(path.name + ".tmp")
    writer(tmp)
    os.replace(tmp, path) 


def run() -> int:
    started = datetime.now(timezone.utc)
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    setup_logging()

    # Never let two runs overlap (e.g. a hung run + the next cron tick).
    lock_file = open(STATE_DIR / "sync_forecast.lock", "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        logger.info("another sync_forecast run is still in progress; skipping this tick")
        return 0

    logger.info("run started (networks=%s, max_days_back=%s)", list(ENDPOINTS), MAX_DAYS_BACK)

    manifest_path = STATE_DIR / "forecast_manifest.json"
    try:
        manifest: dict = json.loads(manifest_path.read_text())
    except (OSError, ValueError):
        manifest = {}
    previous_file = pd.read_parquet(FULL_FILE) if FULL_FILE.exists() else None

    frames = []          # the long table of each network
    changed = False      # True when any network has a new model run
    failures = 0
    for network, base_url in ENDPOINTS.items():
        try:
            raw_text, parsed, date = fetch_newest_run(base_url)
            if raw_text is None:
                raise RuntimeError(f"no forecast file found in the last {MAX_DAYS_BACK} days")

            model_run_date = date.strftime("%Y-%m-%d")
            content_sha = hashlib.sha256(raw_text.encode()).hexdigest()
            frame = geojson_to_long(parsed, network, model_run_date)
            previous = manifest.get(network) or {}
            if previous.get("model_run_date") == model_run_date and previous.get("sha256") == content_sha:
                logger.info("%s: unchanged (model run %s)", network, model_run_date)
            else:
                changed = True
                manifest[network] = {
                    "model_run_date": model_run_date,
                    "sha256": content_sha,
                    "points": int(frame["point_id"].nunique()),
                    "rows": len(frame),
                    "fetched_at_utc": started.isoformat(timespec="seconds"),
                }
                logger.info("%s: NEW model run %s (%s points, %s rows)",
                            network, model_run_date, manifest[network]["points"], len(frame))
            frames.append(frame)
        except Exception:
            failures += 1
            logger.error("%s: FAILED (its rows of the previous file are kept):\n%s",
                         network, traceback.format_exc())
            if previous_file is not None:
                kept = previous_file[previous_file["network"] == network]
                frames.append(kept.drop(columns="synced_at_utc"))

    if failures == len(ENDPOINTS):
        logger.error("all networks failed; %s left as it is", OUT_FILE.name)
        return 1
    if not changed and previous_file is not None and OUT_FILE.exists():
        logger.info("no new model run; %s left as it is", OUT_FILE.name)
        return 0

    forecast = pd.concat(frames, ignore_index=True)
    forecast = forecast.sort_values(["network", "point_id", "datetime_utc"], ignore_index=True)
    forecast["synced_at_utc"] = started.isoformat(timespec="seconds")

    cols_to_keep = ["site_name", "lat", "lon", "datetime_utc", "pm25", "aqi", "daily_aqi", "model_run_date", "synced_at_utc"]
    forecast1 = forecast[cols_to_keep].copy()
    atomic_write(OUT_FILE, lambda tmp: forecast1.to_parquet(tmp, index=False))
    atomic_write(FULL_FILE, lambda tmp: forecast.to_parquet(tmp, index=False))
    atomic_write(manifest_path, lambda tmp: tmp.write_text(json.dumps(manifest, indent=2)))
    logger.info("exported %s rows (%s forecast points) -> %s",
                len(forecast), forecast.groupby("network")["point_id"].nunique().sum(), OUT_FILE)
    logger.info("run finished in %.1fs (%s/%s networks failed)",
                (datetime.now(timezone.utc) - started).total_seconds(), failures, len(ENDPOINTS))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:
        if logging.getLogger().handlers:
            logger.error("run FAILED:\n%s", traceback.format_exc())
        else:
            print(traceback.format_exc(), file=sys.stderr)
        sys.exit(1)
