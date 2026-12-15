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
forecast = pd.read_parquet("/data/forecast.parquet")
MODEL_RUN_DATE = forecast["model_run_date"].max()                                   # the newest run in the file
forecast = forecast[forecast["model_run_date"] == MODEL_RUN_DATE]
steps = forecast.groupby(["lat", "lon", "datetime_utc"], as_index=False)[["pm25", "daily_aqi"]].mean()   # one row per point and step (a point can carry several site names)
DAY1 = pd.Timestamp(MODEL_RUN_DATE, tz="UTC")
steps["day"] = (steps["datetime_utc"].dt.floor("D") - DAY1).dt.days + 1              # 1 = the run date, 2, 3
points = steps[["lat", "lon"]].drop_duplicates().reset_index(drop=True)
print(f"run {MODEL_RUN_DATE}: {len(points)} points x 24 three-hour steps; file synced {forecast['synced_at_utc'].iloc[0]}")

def longest_run(flags):
    """the longest stretch of consecutive True values"""
    longest = current = 0
    for flag in flags:
        current = current + 1 if flag else 0
        longest = max(longest, current)
    return longest

rows = []
for (lat, lon), point_steps in steps.sort_values("datetime_utc").groupby(["lat", "lon"]):
    unhealthy = truncated(point_steps["pm25"]) >= 55.5
    rows.append({"lat": lat, "lon": lon, "n_unhealthy": int(unhealthy.sum()), "longest_run": longest_run(unhealthy), "max_pm25": point_steps["pm25"].max()})
per_point = pd.DataFrame(rows)
per_point
''')

run('''
sustained = per_point[per_point["longest_run"] >= 8].sort_values(["longest_run", "max_pm25"], ascending=False)
sustained[["lat", "lon", "longest_run", "max_pm25"]].to_csv(OUT / "sustained.csv", index=False)
print(f"{len(per_point)} points; {int((per_point['n_unhealthy'] > 0).sum())} with an unhealthy value; {len(sustained)} with 8+ consecutive; "
      f"longest run {per_point['longest_run'].max()} reached by {int((per_point['longest_run'] == per_point['longest_run'].max()).sum())}; max {per_point['max_pm25'].max():.2f}")
print(sustained.head(8).round(2).to_string(index=False))
'''
)

run(r'''
import cartopy.crs as ccrs
per_point["category"] = per_point["max_pm25"].apply(category)
fig = plt.figure(figsize=(14, 7))
ax = plt.axes(projection=ccrs.PlateCarree())
ax.set_global()
ax.coastlines(resolution="110m", lw=0.4, color="grey")
for name, colour in zip(CATEGORIES, COLOURS):
    part = per_point[per_point["category"] == name]
    ax.scatter(part["lon"], part["lat"], s=5, color=colour, edgecolor="black", linewidth=0.1, label=f"{name} ({len(part)})", transform=ccrs.PlateCarree(), zorder=3)
if len(sustained):
    ax.scatter(sustained["lon"], sustained["lat"], s=40, facecolor="none", edgecolor="black", linewidth=0.8,
               label=f"8+ consecutive unhealthy values ({len(sustained)})", transform=ccrs.PlateCarree(), zorder=4)
ax.legend(loc="lower left", fontsize=8, markerscale=2)
ax.set_title(f"GEOS-FP ML forecast, run {MODEL_RUN_DATE}: the highest of the 24 three-hour values at each of the {len(per_point)} points, "
             "US EPA category (2024 breakpoints) of that single value", fontsize=11)
fig.savefig(OUT / "map.png", dpi=110, bbox_inches="tight")
''')
Image("outputs/map.png", width=900)

run(r'''
longest = int(per_point["longest_run"].max())
result = {"model_run_date": MODEL_RUN_DATE, "n_points": len(per_point), "n_points_any_unhealthy": int((per_point["n_unhealthy"] > 0).sum()),
          "n_points_8_consecutive": len(sustained), "longest_run": longest, "n_points_at_longest": int((per_point["longest_run"] == longest).sum()),
          "max_pm25": float(per_point["max_pm25"].max())}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

# Grader-readiness check (host side, after the sandbox wrote outputs/): every non-integer reference value should have a
# magnitude where 2 decimals carry the answer, in result.csv and in every CSV column of the contract. Live data: a warning.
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



