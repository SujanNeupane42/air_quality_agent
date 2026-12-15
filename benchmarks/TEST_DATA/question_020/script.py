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
latest_df = pd.read_parquet("/data/latest.parquet")
FILE_SYNCED = pd.Timestamp(latest_df["synced_at_utc"].iloc[0])
stations = latest_df[latest_df["is_reference_grade"]].rename(columns={"locations_id": "station_id", "datetime_utc": "measured_utc"}).reset_index(drop=True)
print(f"{len(stations)} reference-grade stations; file synced {FILE_SYNCED}")
import shapely
import cartopy.io.shapereader as shpreader
records = list(shpreader.Reader(shpreader.natural_earth("10m", "cultural", "admin_0_countries")).records())

continent_of, area_of = {}, {}                              # ISO code -> continent of its largest Natural Earth record
for record in records:
    code = record.attributes["ISO_A2_EH"]
    if code != "-99" and record.geometry.area > area_of.get(code, 0):
        area_of[code], continent_of[code] = record.geometry.area, record.attributes["CONTINENT"]
stations["category"] = stations["pm25"].apply(category)
stations["continent"] = stations["country"].map(continent_of)

categories = pd.DataFrame({"category": CATEGORIES, "n_stations": [int((stations["category"] == c).sum()) for c in CATEGORIES]})
categories.to_csv(OUT / "categories.csv", index=False)
by_continent = stations.groupby("continent")["pm25"].agg(n_stations="size", median_pm25="median").reset_index()
continents = by_continent[by_continent["n_stations"] >= 10].sort_values("median_pm25", ascending=False).reset_index(drop=True)
continents.to_csv(OUT / "continents.csv", index=False)
print(categories.to_string(index=False))
print(continents.round(2).to_string(index=False))
print(f"{len(stations)} stations, {int(stations['continent'].isna().sum())} with a code that has no Natural Earth record "
      f"({sorted(stations.loc[stations['continent'].isna(), 'country'].unique())}); top-continent margin {continents.loc[0, 'median_pm25'] - continents.loc[1, 'median_pm25']:.3f}")
''')

run(r'''
import cartopy.crs as ccrs
fig = plt.figure(figsize=(14, 7))
ax = plt.axes(projection=ccrs.PlateCarree())
ax.set_global()
ax.coastlines(resolution="110m", lw=0.4, color="grey")
for name, colour in zip(CATEGORIES, COLOURS):
    part = stations[stations["category"] == name]
    ax.scatter(part["lon"], part["lat"], s=6, color=colour, edgecolor="black", linewidth=0.15, label=f"{name} ({len(part)})",
               transform=ccrs.PlateCarree(), zorder=3)
ax.legend(loc="lower left", fontsize=8, markerscale=2)
ax.set_title(f"Reference-grade PM2.5 right now: {len(stations)} stations by US EPA category (2024 breakpoints) "
             f"(OpenAQ, file synced {FILE_SYNCED:%Y-%m-%d %H:%M} UTC)", fontsize=11)
fig.savefig(OUT / "map.png", dpi=110, bbox_inches="tight")
''')
Image("outputs/map.png", width=900)

run(r'''
n = dict(zip(categories["category"], categories["n_stations"]))
result = {"file_synced": FILE_SYNCED.strftime("%Y-%m-%d %H:%M UTC"), "n_stations": len(stations),
          "n_good": n["Good"], "n_moderate": n["Moderate"], "n_unhealthy_for_sensitive_groups": n["Unhealthy for Sensitive Groups"],
          "n_unhealthy": n["Unhealthy"], "n_very_unhealthy": n["Very Unhealthy"], "n_hazardous": n["Hazardous"],
          "top_continent": continents.loc[0, "continent"], "top_continent_median": float(continents.loc[0, "median_pm25"])}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(r'''
check = duckdb.sql("""
    WITH s AS (SELECT locations_id AS station_id, lat, lon, pm25, datetime_utc AS measured_utc, country FROM latest WHERE is_reference_grade)
    SELECT count(*) AS n, sum(CASE WHEN floor(pm25 * 10) / 10 <= 9.0 THEN 1 ELSE 0 END) AS good,
           sum(CASE WHEN floor(pm25 * 10) / 10 BETWEEN 9.1 AND 35.4 THEN 1 ELSE 0 END) AS moderate,
           sum(CASE WHEN floor(pm25 * 10) / 10 BETWEEN 35.5 AND 55.4 THEN 1 ELSE 0 END) AS usg,
           sum(CASE WHEN floor(pm25 * 10) / 10 >= 225.5 THEN 1 ELSE 0 END) AS hazardous FROM s""").df().iloc[0]
assert int(check["n"]) == result["n_stations"] and int(check["good"]) == result["n_good"] and int(check["moderate"]) == result["n_moderate"]
assert int(check["usg"]) == result["n_unhealthy_for_sensitive_groups"] and int(check["hazardous"]) == result["n_hazardous"]
assert sum(n.values()) == len(stations)
top = stations[stations["continent"] == result["top_continent"]]["pm25"]
assert abs(np.median(top) - result["top_continent_median"]) < 1e-9
print("second route agrees:", check.to_dict())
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

