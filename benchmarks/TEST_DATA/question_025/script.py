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
import shapely
import cartopy.io.shapereader as shpreader
records = list(shpreader.Reader(shpreader.natural_earth("10m", "cultural", "admin_0_countries")).records())

korea = shapely.union_all([r.geometry for r in records if r.attributes["ISO_A2_EH"] == "KR"])
points["in_korea"] = shapely.contains_xy(korea, points["lon"].values, points["lat"].values)
korea_steps = steps.merge(points[points["in_korea"]][["lat", "lon"]], on=["lat", "lon"])
korea_steps["step_utc"] = korea_steps["datetime_utc"].dt.strftime("%H:%M")
korea_steps["step_local"] = (korea_steps["datetime_utc"] + pd.Timedelta(hours=9)).dt.strftime("%H:%M")
cycle = korea_steps.groupby(["step_utc", "step_local"])["pm25"].mean().reset_index().sort_values("step_utc").reset_index(drop=True)
cycle.to_csv(OUT / "cycle.csv", index=False)
''')

run('''steps''')

run('''cycle''')

run('''
peak, trough = cycle.loc[cycle["pm25"].idxmax()], cycle.loc[cycle["pm25"].idxmin()]
print(f"{int(points['in_korea'].sum())} points inside South Korea ({len(korea_steps) // 8} values per step: 3 days x {int(points['in_korea'].sum())} points)")
print(cycle.round(2).to_string(index=False))
print(f"peak {peak['step_local']} KST {peak['pm25']:.2f}, trough {trough['step_local']} KST {trough['pm25']:.2f}, amplitude {peak['pm25'] - trough['pm25']:.2f}; "
      f"steps sorted: {cycle.sort_values('pm25')[['step_local', 'pm25']].round(3).values.tolist()}")
''')



run(r'''
order = cycle.sort_values("step_local")
fig, ax = plt.subplots(figsize=(9, 5.5))
ax.plot(order["step_local"], order["pm25"], marker="o")
ax.set_xlabel("time of day, Korea Standard Time (UTC+9)")
ax.set_ylabel("forecast PM2.5 (µg/m³)")
ax.set_title(f"Daily cycle of the GEOS-FP ML forecast over South Korea, run {MODEL_RUN_DATE}\n"
             f"mean of each 3-hour step over {int(points['in_korea'].sum())} points and three days", fontsize=10)
ax.grid(alpha=0.3)
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=800)

run(r'''
result = {"model_run_date": MODEL_RUN_DATE, "n_points": int(points["in_korea"].sum()), "peak_step_local": peak["step_local"], "peak_mean": float(peak["pm25"]),
          "trough_step_local": trough["step_local"], "trough_mean": float(trough["pm25"]), "amplitude": float(peak["pm25"] - trough["pm25"])}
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





