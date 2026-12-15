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

rows = []
for station in stations.itertuples():
    distance = pd.Series(miles(station.lat, station.lon, stations["lat"], stations["lon"]), index=stations.index)
    distance = distance.drop(station.Index)                                              # every other station
    if distance.min() > 10:
        continue
    neighbour = stations.loc[distance.idxmin()]
    rows.append({"station_id": station.station_id, "neighbour_id": neighbour["station_id"], "distance_miles": distance.min(),
                 "station_pm25": station.pm25, "neighbour_pm25": neighbour["pm25"]})
pairs = pd.DataFrame(rows)
pairs.to_csv(OUT / "pairs.csv", index=False)
pairs["abs_difference"] = (pairs["station_pm25"] - pairs["neighbour_pm25"]).abs()
print(f"{len(stations)} stations, {len(pairs)} with a neighbour within 10 miles; "
      f"{int((pairs['distance_miles'] < 0.03).sum())} pairs closer than 50 m (the same monitor listed by two providers)")
print(pairs.head(3).round(3).to_string(index=False))
''')

run(r'''
mean_abs_difference = pairs["abs_difference"].mean()
r = pairs["station_pm25"].corr(pairs["neighbour_pm25"])
print(f"mean |difference| {mean_abs_difference:.3f} µg/m³, r {r:.3f}")

pairs["bin"] = pd.cut(pairs["distance_miles"], bins=range(0, 11), include_lowest=True)          # (0, 1], (1, 2], ... (9, 10]
by_bin = pairs.groupby("bin", observed=False)["abs_difference"].agg(n_pairs="size", mean_abs_difference="mean")
labels = [f"{i}-{i + 1}\nn={n}" for i, n in enumerate(by_bin["n_pairs"])]                   # "0-1", "1-2", ... with the pair count
print(by_bin.round(2).to_string())

fig, ax = plt.subplots(figsize=(9, 5.5))
ax.bar(labels, by_bin["mean_abs_difference"])
ax.set_xlabel("distance to the nearest other station (miles)")
ax.set_ylabel("mean absolute PM2.5 difference (µg/m³)")
ax.set_title(f"Each reference-grade station against its nearest neighbour within 10 miles: {len(pairs)} pairs, by distance bin\n"
             f"OpenAQ, file synced {FILE_SYNCED:%Y-%m-%d %H:%M} UTC", fontsize=10)
ax.grid(axis="y", alpha=0.3)
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=800)

run(r'''
result = {"file_synced": FILE_SYNCED.strftime("%Y-%m-%d %H:%M UTC"), "n_stations": len(stations), "n_pairs": len(pairs),
          "mean_abs_difference": float(mean_abs_difference), "pearson_r": float(r)}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(r'''
check = duckdb.sql("""
    WITH s AS (SELECT locations_id AS station_id, lat, lon, pm25, datetime_utc AS measured_utc, country FROM latest WHERE is_reference_grade),
    p AS (SELECT a.station_id, a.pm25 AS station_pm25, b.pm25 AS neighbour_pm25, 3958.8 * 2 * asin(sqrt(pow(sin(radians(b.lat - (a.lat)) / 2), 2) + cos(radians(a.lat)) * cos(radians(b.lat)) * pow(sin(radians(b.lon - (a.lon)) / 2), 2))) AS d
          FROM s a JOIN s b ON a.station_id <> b.station_id
          QUALIFY row_number() OVER (PARTITION BY a.station_id ORDER BY d) = 1)
    SELECT count(*) AS n_pairs, avg(abs(station_pm25 - neighbour_pm25)) AS mean_abs_difference, corr(station_pm25, neighbour_pm25) AS r
    FROM p WHERE d <= 10""").df().iloc[0]
assert int(check["n_pairs"]) == result["n_pairs"]
assert abs(check["mean_abs_difference"] - result["mean_abs_difference"]) < 1e-6 and abs(check["r"] - result["pearson_r"]) < 1e-6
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


sb.stop(NAME)                                            
(FOLDER / "exec.sock").unlink(missing_ok=True)
print("files:", sorted(p.name for p in (FOLDER / "outputs").iterdir()))

