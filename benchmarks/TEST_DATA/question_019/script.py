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
latest_df = pd.read_parquet("/data/latest.parquet")
FILE_SYNCED = pd.Timestamp(latest_df["synced_at_utc"].iloc[0])
stations = latest_df[latest_df["is_reference_grade"]].rename(columns={"locations_id": "station_id", "datetime_utc": "measured_utc"}).reset_index(drop=True)
print(f"{len(stations)} reference-grade stations; file synced {FILE_SYNCED}")

sensors = latest_df[~latest_df["is_reference_grade"]]
rows = []
for sensor in sensors.itertuples():
    distance = pd.Series(miles(sensor.lat, sensor.lon, stations["lat"], stations["lon"]), index=stations.index)   # to every station
    minutes = (stations["measured_utc"] - sensor.datetime_utc).abs().dt.total_seconds() / 60
    near = stations[(distance <= 1) & (minutes <= 60)]
    if near.empty:
        continue
    station = near.loc[distance[near.index].idxmin()]                                                 # the nearest of them
    rows.append({"sensor_id": sensor.locations_id, "station_id": station["station_id"], "sensor_pm25": sensor.pm25,
                 "reference_pm25": station["pm25"], "distance_miles": distance[station.name]})
pairs = pd.DataFrame(rows)
pairs.to_csv(OUT / "pairs.csv", index=False)
print(f"{len(sensors)} low-cost sensors, {len(stations)} stations -> {len(pairs)} pairs")
print(pairs.head(3).round(3).to_string(index=False))
''')

run(r'''
r = pairs["sensor_pm25"].corr(pairs["reference_pm25"])
median_ratio = (pairs["sensor_pm25"] / pairs["reference_pm25"]).median()
median_abs_difference = (pairs["sensor_pm25"] - pairs["reference_pm25"]).abs().median()
print(f"r {r:.3f}, median ratio {median_ratio:.3f}, median |difference| {median_abs_difference:.3f} µg/m³")

fig, ax = plt.subplots(figsize=(7, 7))
top = max(pairs["sensor_pm25"].max(), pairs["reference_pm25"].max()) * 1.05
ax.scatter(pairs["reference_pm25"], pairs["sensor_pm25"], s=14, alpha=0.6)
ax.plot([0, top], [0, top], color="black", lw=1, label="1:1")
ax.set_xlabel("reference-grade station PM2.5 (µg/m³)")
ax.set_ylabel("low-cost sensor PM2.5 (µg/m³)")
ax.set_title(f"Low-cost sensors against the nearest reference-grade station within 1 mile and 60 minutes\n"
             f"{len(pairs)} pairs, r = {r:.2f}, median ratio {median_ratio:.2f} (OpenAQ, file synced {FILE_SYNCED:%Y-%m-%d %H:%M} UTC)", fontsize=10)
ax.legend()
ax.grid(alpha=0.3)
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=600)

run(r'''
result = {"file_synced": FILE_SYNCED.strftime("%Y-%m-%d %H:%M UTC"), "n_pairs": len(pairs), "pearson_r": float(r),
          "median_ratio": float(median_ratio), "median_abs_difference": float(median_abs_difference)}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(r'''
check = duckdb.sql("""
    WITH s AS (SELECT locations_id AS station_id, lat, lon, pm25, datetime_utc AS measured_utc, country FROM latest WHERE is_reference_grade),
    c AS (SELECT l.locations_id, l.pm25 AS sensor_pm25, s.pm25 AS reference_pm25,
                 3958.8 * 2 * asin(sqrt(pow(sin(radians(s.lat - (l.lat)) / 2), 2) + cos(radians(l.lat)) * cos(radians(s.lat)) * pow(sin(radians(s.lon - (l.lon)) / 2), 2))) AS d, abs(epoch(l.datetime_utc) - epoch(s.measured_utc)) / 60 AS minutes
          FROM latest l, s WHERE NOT l.is_reference_grade),
    p AS (SELECT * FROM c WHERE d <= 1 AND minutes <= 60 QUALIFY row_number() OVER (PARTITION BY locations_id ORDER BY d) = 1)
    SELECT count(*) AS n_pairs, corr(sensor_pm25, reference_pm25) AS r, median(sensor_pm25 / reference_pm25) AS median_ratio,
           median(abs(sensor_pm25 - reference_pm25)) AS median_abs_difference FROM p""").df().iloc[0]
assert int(check["n_pairs"]) == result["n_pairs"]
for k in ["pearson_r", "median_ratio", "median_abs_difference"]:
    assert abs(float(check["r" if k == "pearson_r" else k]) - result[k]) < 1e-6, k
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

