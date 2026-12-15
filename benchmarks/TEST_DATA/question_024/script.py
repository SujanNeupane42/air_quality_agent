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
forecast = pd.read_parquet("/data/forecast.parquet")
MODEL_RUN_DATE = forecast["model_run_date"].max()                                   # the newest run in the file
forecast = forecast[forecast["model_run_date"] == MODEL_RUN_DATE]
steps = forecast.groupby(["lat", "lon", "datetime_utc"], as_index=False)[["pm25", "daily_aqi"]].mean()   # one row per point and step (a point can carry several site names)
DAY1 = pd.Timestamp(MODEL_RUN_DATE, tz="UTC")
steps["day"] = (steps["datetime_utc"].dt.floor("D") - DAY1).dt.days + 1              # 1 = the run date, 2, 3
points = steps[["lat", "lon"]].drop_duplicates().reset_index(drop=True)
print(f"run {MODEL_RUN_DATE}: {len(points)} points x 24 three-hour steps; file synced {forecast['synced_at_utc'].iloc[0]}")

in_box = steps["lat"].between(24, 50) & steps["lon"].between(-125, -66)
day2 = steps[in_box & (steps["day"] == 2)]
per_point = day2.groupby(["lat", "lon"])["pm25"].mean().rename("day2_mean").reset_index()
per_point.to_csv(OUT / "points.csv", index=False)
share_above_15 = 100 * (per_point["day2_mean"] > 15).mean()
print(f"{len(per_point)} points in the box; day-2 means: mean {per_point['day2_mean'].mean():.2f}, median {per_point['day2_mean'].median():.2f}, "
      f"max {per_point['day2_mean'].max():.2f}; above 15: {share_above_15:.2f} %")
''')

run(r'''
fig, ax = plt.subplots(figsize=(9, 5.5))
ax.hist(per_point["day2_mean"], bins=40, edgecolor="white")
ax.axvline(15, color="tab:orange", ls="--", label="15 µg/m³ (WHO 2021 24-hour guideline)")
ax.set_xlabel(f"day-2 ({(DAY1 + pd.Timedelta(days=1)):%Y-%m-%d} UTC) mean forecast PM2.5 of a point (µg/m³)")
ax.set_ylabel("forecast points")
ax.set_title(f"GEOS-FP ML forecast, run {MODEL_RUN_DATE}: day-2 means of the {len(per_point)} points in 24-50 N, 125-66 W", fontsize=10)
ax.legend()
ax.grid(alpha=0.3)
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=800)

run(r'''
result = {"model_run_date": MODEL_RUN_DATE, "n_points": len(per_point), "day2_mean_of_points": float(per_point["day2_mean"].mean()),
          "day2_median_of_points": float(per_point["day2_mean"].median()), "share_day2_above_15": float(share_above_15),
          "max_day2_mean": float(per_point["day2_mean"].max())}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(r'''
check = duckdb.sql(f"""
    WITH p AS (SELECT lat, lon, datetime_utc, avg(pm25) AS pm25 FROM forecast WHERE model_run_date = '{MODEL_RUN_DATE}'
               AND lat BETWEEN 24 AND 50 AND lon BETWEEN -125 AND -66 AND datetime_utc::DATE = DATE '{MODEL_RUN_DATE}' + 1 GROUP BY 1, 2, 3),
    d AS (SELECT lat, lon, avg(pm25) AS day2 FROM p GROUP BY 1, 2)
    SELECT count(*) AS n, avg(day2) AS mean2, median(day2) AS med2, max(day2) AS max2, 100.0 * avg(CASE WHEN day2 > 15 THEN 1 ELSE 0 END) AS s15 FROM d""").df().iloc[0]
assert int(check["n"]) == result["n_points"] and abs(check["mean2"] - result["day2_mean_of_points"]) < 1e-9
assert abs(check["med2"] - result["day2_median_of_points"]) < 1e-9 and abs(check["max2"] - result["max_day2_mean"]) < 1e-9
assert abs(check["s15"] - result["share_day2_above_15"]) < 1e-9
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

