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
forecast = pd.read_parquet("/data/forecast.parquet")
MODEL_RUN_DATE = forecast["model_run_date"].max()                                   # the newest run in the file
forecast = forecast[forecast["model_run_date"] == MODEL_RUN_DATE]
steps = forecast.groupby(["lat", "lon", "datetime_utc"], as_index=False)[["pm25", "daily_aqi"]].mean()   # one row per point and step (a point can carry several site names)
DAY1 = pd.Timestamp(MODEL_RUN_DATE, tz="UTC")
steps["day"] = (steps["datetime_utc"].dt.floor("D") - DAY1).dt.days + 1              # 1 = the run date, 2, 3
points = steps[["lat", "lon"]].drop_duplicates().reset_index(drop=True)
print(f"run {MODEL_RUN_DATE}: {len(points)} points x 24 three-hour steps; file synced {forecast['synced_at_utc'].iloc[0]}")

BANGKOK = (13.7563, 100.5018)
points["distance_miles"] = miles(BANGKOK[0], BANGKOK[1], points["lat"], points["lon"])
point = points.sort_values("distance_miles").iloc[0]
rows = steps[(steps["lat"] == point["lat"]) & (steps["lon"] == point["lon"])].sort_values("datetime_utc").reset_index(drop=True)
pd.DataFrame({"step": range(1, 25), "datetime_utc": rows["datetime_utc"].dt.strftime("%Y-%m-%d %H:%M"), "pm25": rows["pm25"]}).to_csv(OUT / "steps.csv", index=False)
print(f"nearest point {point['lat']}, {point['lon']} at {point['distance_miles']:.2f} miles (next: {points['distance_miles'].nsmallest(2).iloc[1]:.2f} miles)")
print(rows[["datetime_utc", "day", "pm25", "daily_aqi"]].round(2).to_string(index=False))
''')

run(r'''
day2 = rows[rows["day"] == 2]
max_time_utc = day2.loc[day2["pm25"].idxmax(), "datetime_utc"]
max_time_local = (max_time_utc + pd.Timedelta(hours=7)).strftime("%H:%M")
print(f"day 2 = {(DAY1 + pd.Timedelta(days=1)):%Y-%m-%d} UTC: mean {day2['pm25'].mean():.2f}, min {day2['pm25'].min():.2f}, "
      f"max {day2['pm25'].max():.2f} at {max_time_utc:%H:%M} UTC = {max_time_local} ICT; daily_aqi {int(day2['daily_aqi'].iloc[0])}")

fig, ax = plt.subplots(figsize=(10, 5))
ax.plot(rows["datetime_utc"], rows["pm25"], marker="o")
ax.axvspan(DAY1 + pd.Timedelta(days=1), DAY1 + pd.Timedelta(days=2), color="tab:orange", alpha=0.12, label="day 2 (UTC)")
ax.set_ylabel("forecast PM2.5 (µg/m³)")
ax.set_xlabel("time (UTC)")
ax.set_title(f"GEOS-FP ML forecast at the point {point['lat']}, {point['lon']} ({point['distance_miles']:.1f} miles from Bangkok), run {MODEL_RUN_DATE}", fontsize=10)
ax.legend()
ax.grid(alpha=0.3)
fig.autofmt_xdate()
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=800)

run(r'''
result = {"model_run_date": MODEL_RUN_DATE, "point_lat": float(point["lat"]), "point_lon": float(point["lon"]), "distance_miles": float(point["distance_miles"]),
          "day2_mean": float(day2["pm25"].mean()), "day2_min": float(day2["pm25"].min()), "day2_max": float(day2["pm25"].max()),
          "day2_max_time_local": max_time_local, "daily_aqi_day2": int(day2["daily_aqi"].iloc[0])}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(r'''
check = duckdb.sql(f"""
    WITH p AS (SELECT lat, lon, datetime_utc, avg(pm25) AS pm25, any_value(daily_aqi) AS daily_aqi FROM forecast
               WHERE model_run_date = '{MODEL_RUN_DATE}' GROUP BY 1, 2, 3),
    d AS (SELECT *, 3958.8 * 2 * asin(sqrt(pow(sin(radians(lat - (13.7563)) / 2), 2) + cos(radians(13.7563)) * cos(radians(lat)) * pow(sin(radians(lon - (100.5018)) / 2), 2))) AS dist FROM p)
    SELECT avg(pm25) AS day2_mean, max(pm25) AS day2_max, any_value(daily_aqi) AS daily_aqi, count(*) AS n, min(dist) AS dist
    FROM d WHERE dist = (SELECT min(dist) FROM d) AND datetime_utc::DATE = DATE '{MODEL_RUN_DATE}' + 1""").df().iloc[0]
assert int(check["n"]) == 8 and abs(check["dist"] - result["distance_miles"]) < 1e-9
assert abs(check["day2_mean"] - result["day2_mean"]) < 1e-9 and abs(check["day2_max"] - result["day2_max"]) < 1e-9 and int(check["daily_aqi"]) == result["daily_aqi_day2"]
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

