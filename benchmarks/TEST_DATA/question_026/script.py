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

box = steps[steps["lat"].between(-35, 38) & steps["lon"].between(-18, 52)]
day1 = box[box["day"] == 1].groupby(["lat", "lon"])["pm25"].mean().rename("day1_mean")
day3 = box[box["day"] == 3].groupby(["lat", "lon"])["pm25"].mean().rename("day3_mean")
per_point = pd.concat([day1, day3], axis=1).reset_index()
per_point["change"] = per_point["day3_mean"] - per_point["day1_mean"]
per_point.to_csv(OUT / "points.csv", index=False)
n_rise = int((per_point["day3_mean"] > 1.2 * per_point["day1_mean"]).sum())
n_fall = int((per_point["day3_mean"] < 0.8 * per_point["day1_mean"]).sum())
print(f"{len(per_point)} points: {n_rise} rise, {n_fall} fall, mean change {per_point['change'].mean():.2f} µg/m³")
''')

run(r'''
import cartopy.crs as ccrs
from matplotlib.colors import TwoSlopeNorm
limit = float(per_point["change"].abs().quantile(0.98))
fig = plt.figure(figsize=(11, 10))
ax = plt.axes(projection=ccrs.PlateCarree())
ax.set_extent([-18, 52, -35, 38], crs=ccrs.PlateCarree())
ax.coastlines(resolution="50m", lw=0.5, color="grey")
sc = ax.scatter(per_point["lon"], per_point["lat"], c=per_point["change"], cmap="RdBu_r", norm=TwoSlopeNorm(vcenter=0, vmin=-limit, vmax=limit),
                s=16, edgecolor="black", linewidth=0.2, transform=ccrs.PlateCarree(), zorder=3)
fig.colorbar(sc, ax=ax, shrink=0.6, pad=0.02).set_label("day-3 mean minus day-1 mean (µg/m³), colour range = 2nd-98th percentile")
ax.set_title(f"GEOS-FP ML forecast, run {MODEL_RUN_DATE}: change of the daily mean from day 1 ({DAY1:%Y-%m-%d}) to day 3 "
             f"({(DAY1 + pd.Timedelta(days=2)):%Y-%m-%d}) at the {len(per_point)} points in 35 S-38 N, 18 W-52 E", fontsize=10)
fig.savefig(OUT / "map.png", dpi=110, bbox_inches="tight")
''')
Image("outputs/map.png", width=800)

run(r'''
result = {"model_run_date": MODEL_RUN_DATE, "n_points": len(per_point), "n_rise": n_rise, "n_fall": n_fall, "mean_change": float(per_point["change"].mean())}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(r'''
check = duckdb.sql(f"""
    WITH p AS (SELECT lat, lon, datetime_utc, avg(pm25) AS pm25 FROM forecast WHERE model_run_date = '{MODEL_RUN_DATE}'
               AND lat BETWEEN -35 AND 38 AND lon BETWEEN -18 AND 52 GROUP BY 1, 2, 3),
    d AS (SELECT lat, lon, avg(pm25) FILTER (datetime_utc::DATE = DATE '{MODEL_RUN_DATE}') AS day1,
                 avg(pm25) FILTER (datetime_utc::DATE = DATE '{MODEL_RUN_DATE}' + 2) AS day3 FROM p GROUP BY 1, 2)
    SELECT count(*) AS n, sum(CASE WHEN day3 > 1.2 * day1 THEN 1 ELSE 0 END) AS n_rise, sum(CASE WHEN day3 < 0.8 * day1 THEN 1 ELSE 0 END) AS n_fall,
           avg(day3 - day1) AS mean_change FROM d""").df().iloc[0]
assert int(check["n"]) == result["n_points"] and int(check["n_rise"]) == result["n_rise"] and int(check["n_fall"]) == result["n_fall"]
assert abs(check["mean_change"] - result["mean_change"]) < 1e-9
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

