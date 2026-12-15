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


run(timeout=300, code=r'''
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
forecast = pd.read_parquet("/data/forecast.parquet")
MODEL_RUN_DATE = forecast["model_run_date"].max()                                   # the newest run in the file
forecast = forecast[forecast["model_run_date"] == MODEL_RUN_DATE]
steps = forecast.groupby(["lat", "lon", "datetime_utc"], as_index=False)[["pm25", "daily_aqi"]].mean()   # one row per point and step (a point can carry several site names)
DAY1 = pd.Timestamp(MODEL_RUN_DATE, tz="UTC")
steps["day"] = (steps["datetime_utc"].dt.floor("D") - DAY1).dt.days + 1              # 1 = the run date, 2, 3
points = steps[["lat", "lon"]].drop_duplicates().reset_index(drop=True)
print(f"run {MODEL_RUN_DATE}: {len(points)} points x 24 three-hour steps; file synced {forecast['synced_at_utc'].iloc[0]}")
''')

run('''steps''')

run('''
rows = []
for station in stations.itertuples():
    distance = pd.Series(miles(station.lat, station.lon, points["lat"], points["lon"]), index=points.index)
    if distance.min() > 0.5:
        continue
    point = points.loc[distance.idxmin()]
    point_steps = steps[(steps["lat"] == point["lat"]) & (steps["lon"] == point["lon"])]
    hours_apart = (point_steps["datetime_utc"] - station.measured_utc).abs().dt.total_seconds() / 3600
    if hours_apart.min() > 1.5:
        continue
    nearest_steps = point_steps[hours_apart == hours_apart.min()]                  # one step, or two equally near: their mean
    rows.append({"station_id": station.station_id, "measured_pm25": station.pm25, "forecast_pm25": nearest_steps["pm25"].mean()})
pairs = pd.DataFrame(rows)
pairs.to_csv(OUT / "pairs.csv", index=False)
median_difference = (pairs["forecast_pm25"] - pairs["measured_pm25"]).median()
r = pairs["forecast_pm25"].corr(pairs["measured_pm25"])
print(f"{len(stations)} stations -> {len(pairs)} pairs; median forecast minus measured {median_difference:.3f} µg/m³, r {r:.3f}")
''')

run(r'''
fig, ax = plt.subplots(figsize=(7, 7))
top = max(pairs["forecast_pm25"].max(), pairs["measured_pm25"].max()) * 1.05
ax.scatter(pairs["measured_pm25"], pairs["forecast_pm25"], s=10, alpha=0.5)
ax.plot([0, top], [0, top], color="black", lw=1, label="1:1")
ax.set_xlim(0, top); ax.set_ylim(0, top)
ax.set_xlabel("measured PM2.5 at the reference-grade station (µg/m³, OpenAQ newest reading)")
ax.set_ylabel("forecast PM2.5 at the point, step nearest in time (µg/m³)")
ax.set_title(f"Forecast (run {MODEL_RUN_DATE}) against the newest measurements\n{len(pairs)} station-point pairs within 0.5 mile and 1.5 h: "
             f"r = {r:.2f}, median difference {median_difference:.1f} µg/m³\n(OpenAQ file synced {FILE_SYNCED:%Y-%m-%d %H:%M} UTC)", fontsize=9)
ax.legend()
ax.grid(alpha=0.3)
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=600)

run(r'''
result = {"file_synced": FILE_SYNCED.strftime("%Y-%m-%d %H:%M UTC"), "model_run_date": MODEL_RUN_DATE, "n_pairs": len(pairs),
          "median_difference": float(median_difference), "pearson_r": float(r)}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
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





