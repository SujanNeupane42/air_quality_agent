import sys
from pathlib import Path
from IPython.display import Image
sys.path.insert(0, "../../..")                           # the project folder, so that src and sandbox import
import src                                               # puts sandbox/ on the path
from src import config                                   # config/config.yaml: sandbox limits, tool timeout
import sandbox as sb                                     # start / exec_code / stop a sandbox container

FOLDER = Path.cwd()                                      # this question's folder = the container's /workspace
NAME = FOLDER.name                                       # the container's name = the folder's name (question_NNN)
sb.CONV_DIR = FOLDER.parent                              # sb mounts CONV_DIR/<NAME> as /workspace

def run(code, timeout=config.TOOL_TIMEOUT):
    """One cell in the sandbox, as the agent's run_python tool runs it: prints what came back; an error stops the run
    and the container (so that a failed run leaves no container behind)."""
    r = sb.exec_code(NAME, code, timeout=timeout)
    print(r.get("stdout", ""), end="")
    if r.get("result") is not None:
        print(r["result"])
    if r["error"]:
        print(r.get("stderr", ""), end="")
        sb.stop(NAME)
        raise RuntimeError(r["error"])
    print(f"[{r['elapsed_s']} s | {r['rss_mb']} of {r['memory_limit_mb']} MB | figures {r['figures']} | new files {r['new_files']}]")

env = sb.start(NAME, **config.SANDBOX)                   # a fresh container: memory, cpus, workspace cap, idle stop
print(f"sandbox up: {env['memory_limit_mb']} MB, {env['cpus']} CPUs, no network; pre-loaded: numpy, pandas, matplotlib, duckdb and the views latest, forecast, history")


run(r'''
from pathlib import Path
OUT = Path("/workspace/outputs")
OUT.mkdir(exist_ok=True)

def miles(lat1, lon1, lat2, lon2):
    """great-circle distance in miles (haversine, Earth radius 3958.8 miles); numpy broadcasting"""
    lat1, lon1, lat2, lon2 = (np.radians(np.asarray(v, dtype=float)) for v in (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * np.arcsin(np.sqrt(a))

CATEGORIES = ["Good", "Moderate", "Unhealthy for Sensitive Groups", "Unhealthy", "Very Unhealthy", "Hazardous"]
UPPER = [9.0, 35.4, 55.4, 125.4, 225.4]                                  # upper bound of each category but the last
COLOURS = ["#00E400", "#FFFF00", "#FF7E00", "#FF0000", "#8F3F97", "#7E0023"]

def truncated(values):
    """the EPA scale truncates a concentration to one decimal before classing it: floor(10 x value) / 10"""
    return np.floor(np.asarray(values, dtype=float) * 10) / 10

def category(value):
    t = float(truncated(value))
    for name, upper in zip(CATEGORIES, UPPER):
        if t <= upper:
            return name
    return "Hazardous"
latest_df = pd.read_parquet("/data/latest.parquet")
FILE_SYNCED = pd.Timestamp(latest_df["synced_at_utc"].iloc[0])
stations = latest_df[latest_df["is_reference_grade"]].rename(columns={"locations_id": "station_id", "datetime_utc": "measured_utc"}).reset_index(drop=True)
print(f"{len(stations)} reference-grade stations; file synced {FILE_SYNCED}")

SEOUL = (37.5665, 126.9780)
stations["distance_miles"] = miles(SEOUL[0], SEOUL[1], stations["lat"], stations["lon"])
near = stations[stations["distance_miles"] <= 25].sort_values("distance_miles").reset_index(drop=True)
assert len(near) > 0, "no reference-grade station within 25 miles of Seoul in this file"
near[["station_id", "distance_miles", "pm25"]].to_csv(OUT / "stations.csv", index=False)
print(len(near), "stations within 25 miles; nearest three:")
print(near.head(3).round(3).to_string(index=False))
''')

run(r'''
nearest = near.iloc[0]
local_time = (nearest["measured_utc"] + pd.Timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")
nearest_category = category(nearest["pm25"])
print(f"nearest: station {int(nearest['station_id'])}, {nearest['distance_miles']:.2f} miles, {nearest['pm25']:.2f} µg/m³ at {local_time} KST -> {nearest_category}")

fig, ax = plt.subplots(figsize=(9, 5.5))
ax.scatter(near["distance_miles"], near["pm25"], s=18)
ax.scatter([nearest["distance_miles"]], [nearest["pm25"]], s=70, color="tab:red", label="nearest station")
ax.axhline(near["pm25"].median(), color="grey", ls="--", lw=1, label=f"median of the {len(near)} stations: {near['pm25'].median():.1f}")
ax.set_xlabel("distance from central Seoul (miles)")
ax.set_ylabel("PM2.5 (µg/m³)")
ax.set_title(f"Reference-grade stations within 25 miles of central Seoul, newest readings (OpenAQ, file synced {FILE_SYNCED:%Y-%m-%d %H:%M} UTC)", fontsize=10)
ax.legend()
ax.grid(alpha=0.3)
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=800)

run(r'''
result = {"file_synced": FILE_SYNCED.strftime("%Y-%m-%d %H:%M UTC"), "nearest_station_id": int(nearest["station_id"]),
          "nearest_distance_miles": float(nearest["distance_miles"]), "nearest_pm25": float(nearest["pm25"]),
          "nearest_time_local": local_time, "nearest_category": nearest_category,
          "n_stations": len(near), "median_pm25": float(near["pm25"].median())}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(r'''
check = duckdb.sql("""
    WITH s AS (SELECT locations_id AS station_id, lat, lon, pm25, datetime_utc AS measured_utc, country FROM latest WHERE is_reference_grade),
    d AS (SELECT *, 3958.8 * 2 * asin(sqrt(pow(sin(radians(lat - (37.5665)) / 2), 2) + cos(radians(37.5665)) * cos(radians(lat)) * pow(sin(radians(lon - (126.9780)) / 2), 2))) AS distance_miles FROM s)
    SELECT count(*) AS n_stations, median(pm25) AS median_pm25, min(distance_miles) AS nearest_distance_miles,
           arg_min(station_id, distance_miles) AS nearest_station_id FROM d WHERE distance_miles <= 25""").df().iloc[0]
assert int(check["n_stations"]) == result["n_stations"] and int(check["nearest_station_id"]) == result["nearest_station_id"]
assert abs(check["median_pm25"] - result["median_pm25"]) < 1e-6 and abs(check["nearest_distance_miles"] - result["nearest_distance_miles"]) < 1e-6
print("second route agrees:", check.round(4).to_dict())
''')

import re
import pandas as pd
from pathlib import Path

MIN_MAGNITUDE = 0.1
too_small = []
for name, value in pd.read_csv(Path("outputs/result.csv"), dtype=str, keep_default_na=False).values:
    try:
        x = float(value)
    except ValueError:                                         # a date, a code, a name, none
        continue
    if not re.fullmatch(r"-?\d+", value.strip()) and abs(x) < MIN_MAGNITUDE:
        too_small.append(f"result.csv {name} = {value}")
for csv in sorted(Path("outputs").glob("*.csv")):
    if csv.name == "result.csv":
        continue
    frame = pd.read_csv(csv, keep_default_na=False)
    for column in frame.columns:
        values = pd.to_numeric(frame[column], errors="coerce").dropna()
        if len(values) and not (values == values.round()).all() and values.abs().median() < MIN_MAGNITUDE:
            too_small.append(f"{csv.name} column {column}: median |value| = {values.abs().median():.4f}")
if too_small:
    print("WARNING, small for a 2-decimal comparison on this run: " + "; ".join(too_small))
else:
    print(f"grader-ready: every reference number is an integer or has a magnitude of at least {MIN_MAGNITUDE}")


sb.stop(NAME)                                            # the container goes; the files in outputs/ stay
(FOLDER / "exec.sock").unlink(missing_ok=True)
print("files:", sorted(p.name for p in (FOLDER / "outputs").iterdir()))

