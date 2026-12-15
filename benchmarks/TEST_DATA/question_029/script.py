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
forecast = pd.read_parquet("/data/forecast.parquet")
MODEL_RUN_DATE = forecast["model_run_date"].max()                                   # the newest run in the file
forecast = forecast[forecast["model_run_date"] == MODEL_RUN_DATE]
steps = forecast.groupby(["lat", "lon", "datetime_utc"], as_index=False)[["pm25", "daily_aqi"]].mean()   # one row per point and step (a point can carry several site names)
DAY1 = pd.Timestamp(MODEL_RUN_DATE, tz="UTC")
steps["day"] = (steps["datetime_utc"].dt.floor("D") - DAY1).dt.days + 1              # 1 = the run date, 2, 3
points = steps[["lat", "lon"]].drop_duplicates().reset_index(drop=True)
print(f"run {MODEL_RUN_DATE}: {len(points)} points x 24 three-hour steps; file synced {forecast['synced_at_utc'].iloc[0]}")

SEOUL = (37.5665, 126.9780)
stations["distance_miles"] = miles(SEOUL[0], SEOUL[1], stations["lat"], stations["lon"])
station = stations.sort_values("distance_miles").iloc[0]
NOW_DATE = station["measured_utc"].strftime("%Y-%m-%d")
points["distance_miles"] = miles(SEOUL[0], SEOUL[1], points["lat"], points["lon"])
point = points.sort_values("distance_miles").iloc[0]
day2 = steps[(steps["lat"] == point["lat"]) & (steps["lon"] == point["lon"]) & (steps["day"] == 2)]
day2_mean = day2["pm25"].mean()
DAY2_DATE = (DAY1 + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
print(f"now: station {int(station['station_id'])} at {station['distance_miles']:.2f} miles, {station['pm25']:.2f} µg/m³ measured {station['measured_utc']:%Y-%m-%d %H:%M} UTC")
print(f"day 2: point {point['lat']}, {point['lon']} at {point['distance_miles']:.2f} miles, day-2 ({DAY2_DATE}) mean of {len(day2)} values {day2_mean:.2f}")
''')

run(timeout=600, code=r'''
ilat, ilon = round((SEOUL[0] + 90) / 0.5), round((SEOUL[1] + 180) / 0.625) % 576
now_md, day2_md = NOW_DATE[5:], DAY2_DATE[5:]                                       # "MM-DD" of each date
history = duckdb.sql(f"""SELECT year(datetime) AS year, strftime(datetime, '%m-%d') AS month_day, MERRA2_CNN_Surface_PM25::DOUBLE AS pm25
                         FROM history WHERE ilat = {ilat} AND ilon = {ilon} AND strftime(datetime, '%m-%d') IN ('{now_md}', '{day2_md}')""").df()
table = history.pivot(index="year", columns="month_day", values="pm25").reset_index()
table["now_date_pm25"], table["day2_date_pm25"] = table[now_md], table[day2_md]          # the same column twice when the two dates coincide
assert len(table) == 26
table[["year", "now_date_pm25", "day2_date_pm25"]].to_csv(OUT / "history.csv", index=False)
print(f"cell {ilat}, {ilon} (centre {-90 + 0.5 * ilat}, {-180 + 0.625 * ilon}); dates {now_md} and {day2_md}")
print(table.round(2).to_string(index=False))
''')

run(r'''
fig, axes = plt.subplots(1, 2, figsize=(13, 5), sharey=True)
for ax, column, present, label in [(axes[0], "now_date_pm25", station["pm25"], f"now: nearest station {station['pm25']:.1f} µg/m³ ({NOW_DATE})"),
                                   (axes[1], "day2_date_pm25", day2_mean, f"day 2: forecast day-2 mean {day2_mean:.1f} µg/m³ ({DAY2_DATE})")]:
    ax.bar(table["year"], table[column], color="lightsteelblue", label="cell daily mean on this calendar date, 2000-2025")
    ax.axhline(table[column].mean(), color="grey", ls="--", lw=1, label=f"2000-2025 mean {table[column].mean():.1f}")
    ax.axhline(present, color="tab:red", lw=2, label=label)
    ax.set_xlabel("year")
    ax.legend(fontsize=8)
    ax.grid(axis="y", alpha=0.3)
axes[0].set_ylabel("PM2.5 (µg/m³)")
fig.suptitle(f"Seoul: the newest reading and the day-2 forecast against the same calendar dates in 2000-2025 (MERRA-2 CNN cell {-90 + 0.5 * ilat} N, {-180 + 0.625 * ilon} E)\n"
             "a single hourly reading and a 24-hour point forecast set against daily means of a grid cell", fontsize=10)
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=800)

run(r'''
year_2025 = table.set_index("year").loc[2025]
result = {"file_synced": FILE_SYNCED.strftime("%Y-%m-%d %H:%M UTC"), "model_run_date": MODEL_RUN_DATE,
          "now_pm25": float(station["pm25"]), "now_date": NOW_DATE, "now_2025": float(year_2025["now_date_pm25"]), "now_mean_2000_2025": float(table["now_date_pm25"].mean()),
          "day2_mean": float(day2_mean), "day2_date": DAY2_DATE, "day2_2025": float(year_2025["day2_date_pm25"]), "day2_mean_2000_2025": float(table["day2_date_pm25"].mean())}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(timeout=600, code=r'''
for md, key in [(now_md, "now"), (day2_md, "day2")]:
    check = duckdb.sql(f"""SELECT count(*) AS n, avg(MERRA2_CNN_Surface_PM25::DOUBLE) AS mean,
                           avg(MERRA2_CNN_Surface_PM25::DOUBLE) FILTER (year(datetime) = 2025) AS v2025
                           FROM history WHERE ilat = {ilat} AND ilon = {ilon} AND month(datetime) = {int(md[:2])} AND day(datetime) = {int(md[3:])}""").df().iloc[0]
    assert int(check["n"]) == 26 and abs(check["mean"] - result[f"{key}_mean_2000_2025"]) < 1e-9 and abs(check["v2025"] - result[f"{key}_2025"]) < 1e-9
print("second route agrees for both dates")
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

