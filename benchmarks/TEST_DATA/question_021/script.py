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

CITIES = {"Seoul": (37.5665, 126.9780), "Busan": (35.1796, 129.0756), "Bangkok": (13.7563, 100.5018),
          "Chicago": (41.8781, -87.6298), "Mexico City": (19.4326, -99.1332), "Rio de Janeiro": (-22.9068, -43.1729)}
values, rows = {}, []
for city, (lat, lon) in CITIES.items():
    distance = miles(lat, lon, stations["lat"], stations["lon"])
    values[city] = stations.loc[distance <= 25, "pm25"]
    rows.append({"city": city, "n_stations": len(values[city]), "median_pm25": values[city].median() if len(values[city]) else None})
cities = pd.DataFrame(rows)
cities.to_csv(OUT / "cities.csv", index=False)                              # an empty median for a city without stations
highest = cities.dropna().sort_values("median_pm25", ascending=False)
print(cities.round(2).to_string(index=False))
print("highest:", highest["city"].iloc[0], "| margin to the next:", round(highest["median_pm25"].iloc[0] - highest["median_pm25"].iloc[1], 3))
''')

run(r'''
fig, ax = plt.subplots(figsize=(10, 6))
ax.boxplot([values[c] if len(values[c]) else [np.nan] for c in CITIES], tick_labels=[f"{c}\n(n = {len(values[c])})" for c in CITIES], whis=(0, 100))
ax.set_ylabel("PM2.5 (µg/m³)")
ax.set_title(f"Newest readings of the reference-grade stations within 25 miles of six city points (box = 25th-75th percentile, "
             f"whiskers = min and max)\nOpenAQ, file synced {FILE_SYNCED:%Y-%m-%d %H:%M} UTC", fontsize=10)
ax.grid(axis="y", alpha=0.3)
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=800)

run(r'''
KEYS = {"Seoul": "seoul", "Busan": "busan", "Bangkok": "bangkok", "Chicago": "chicago", "Mexico City": "mexico_city", "Rio de Janeiro": "rio_de_janeiro"}
result = {"file_synced": FILE_SYNCED.strftime("%Y-%m-%d %H:%M UTC")}
for row in cities.itertuples():
    result[f"{KEYS[row.city]}_n"] = int(row.n_stations)
    result[f"{KEYS[row.city]}_median"] = float(row.median_pm25) if row.n_stations else "none"
result["highest_city"] = highest["city"].iloc[0]
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(r'''
for city, (lat, lon) in CITIES.items():
    check = duckdb.sql(f"""
        WITH s AS (SELECT locations_id AS station_id, lat, lon, pm25, datetime_utc AS measured_utc, country FROM latest WHERE is_reference_grade),
        d AS (SELECT *, 3958.8 * 2 * asin(sqrt(pow(sin(radians(lat - ({lat})) / 2), 2) + cos(radians({lat})) * cos(radians(lat)) * pow(sin(radians(lon - ({lon})) / 2), 2))) AS dist FROM s)
        SELECT count(*) AS n, median(pm25) AS med FROM d WHERE dist <= 25""").df().iloc[0]
    row = cities[cities["city"] == city].iloc[0]
    assert int(check["n"]) == row["n_stations"], city
    assert row["n_stations"] == 0 or abs(check["med"] - row["median_pm25"]) < 1e-6, city
print("second route agrees for all six cities")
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

