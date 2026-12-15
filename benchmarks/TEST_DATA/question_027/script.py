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

africa = [r for r in records if r.attributes["CONTINENT"] == "Africa" and r.attributes["ISO_A2_EH"] != "-99"]
day2 = steps[steps["day"] == 2].groupby(["lat", "lon"])["pm25"].mean().rename("day2_mean").reset_index()
day2["iso"] = None
for record in africa:
    inside = shapely.contains_xy(record.geometry, day2["lon"].values, day2["lat"].values)
    assert day2.loc[inside, "iso"].isna().all(), "a point inside two countries"
    day2.loc[inside, "iso"] = record.attributes["ISO_A2_EH"]
members = day2.dropna(subset=["iso"])
by_country = members.groupby("iso")["day2_mean"].agg(n_points="size", day2_mean="mean").reset_index()
ranked = by_country[by_country["n_points"] >= 5].sort_values("day2_mean", ascending=False).reset_index(drop=True)
ranked.to_csv(OUT / "countries.csv", index=False)
print(f"{len(africa)} African records; {len(members)} points inside a country; {len(ranked)} countries with 5+ points")
print(ranked.round(2).to_string(index=False))
print("margins: top two", ranked.head(2)["day2_mean"].round(3).tolist(), "| bottom two", ranked.tail(2)["day2_mean"].round(3).tolist())
''')

run('''by_country''')

run(r'''
names = {r.attributes["ISO_A2_EH"]: r.attributes["NAME"] for r in africa}
labels = [f"{names[iso]} ({iso}, {n} pts)" for iso, n in zip(ranked["iso"], ranked["n_points"])]
fig, ax = plt.subplots(figsize=(9, 0.35 * len(ranked) + 2))
ax.barh(labels[::-1], ranked["day2_mean"][::-1], color="tab:brown")
ax.set_xlabel(f"mean over the country's forecast points of the day-2 ({(DAY1 + pd.Timedelta(days=1)):%Y-%m-%d} UTC) mean PM2.5 (µg/m³)")
ax.set_title(f"Countries of Africa ranked by the GEOS-FP ML forecast for day 2, run {MODEL_RUN_DATE}\n"
             "(Natural Earth borders, countries with at least 5 points; a statistic of the points, not an area mean)", fontsize=10)
ax.grid(axis="x", alpha=0.3)
ax.tick_params(axis="y", labelsize=8)
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=700)

run(r'''
result = {"model_run_date": MODEL_RUN_DATE, "n_countries": len(ranked), "top_iso": ranked.loc[0, "iso"], "top_day2_mean": float(ranked.loc[0, "day2_mean"]),
          "lowest_iso": ranked.iloc[-1]["iso"], "lowest_day2_mean": float(ranked.iloc[-1]["day2_mean"])}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(timeout=300, code=r'''
sql_day2 = duckdb.sql(f"""SELECT lat, lon, avg(pm25) AS day2_mean FROM (SELECT lat, lon, datetime_utc, avg(pm25) AS pm25 FROM forecast
    WHERE model_run_date = '{MODEL_RUN_DATE}' AND datetime_utc::DATE = DATE '{MODEL_RUN_DATE}' + 1 GROUP BY 1, 2, 3) GROUP BY 1, 2""").df()
geometry = {r.attributes["ISO_A2_EH"]: r.geometry for r in africa}
sql_day2["iso"] = [next((iso for iso, g in geometry.items() if g.contains(shapely.Point(lon, lat))), None) for lat, lon in zip(sql_day2["lat"], sql_day2["lon"])]
check = sql_day2.dropna(subset=["iso"]).groupby("iso")["day2_mean"].agg(n="size", m="mean").reset_index()
check = check[check["n"] >= 5].sort_values("m", ascending=False).reset_index(drop=True)
assert check["iso"].tolist() == ranked["iso"].tolist() and np.allclose(check["m"].values, ranked["day2_mean"].values, atol=1e-9)
print("second route agrees on the membership, the ranking and the means")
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

