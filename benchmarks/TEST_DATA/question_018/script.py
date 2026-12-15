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
latest_df = pd.read_parquet("/data/latest.parquet")
FILE_SYNCED = pd.Timestamp(latest_df["synced_at_utc"].iloc[0])
stations = latest_df[latest_df["is_reference_grade"]].rename(columns={"locations_id": "station_id", "datetime_utc": "measured_utc"}).reset_index(drop=True)
print(f"{len(stations)} reference-grade stations; file synced {FILE_SYNCED}")

by_country = stations.groupby("country")["pm25"].agg(n_stations="size", median_pm25="median", mean_pm25="mean").reset_index()
ranked = (by_country[by_country["n_stations"] >= 10].sort_values(["median_pm25", "mean_pm25"], ascending=False)
          .reset_index(drop=True))
ranked[["country", "n_stations", "median_pm25"]].to_csv(OUT / "countries.csv", index=False)
print(ranked.round(2).to_string(index=False))
print("margin top1 - top2:", round(ranked.loc[0, "median_pm25"] - ranked.loc[1, "median_pm25"], 3),
      "| lowest two:", ranked.tail(2)["median_pm25"].round(3).tolist())
''')

run(r'''
fig, ax = plt.subplots(figsize=(10, 7))
labels = [f"{c} ({n})" for c, n in zip(ranked["country"], ranked["n_stations"])]
ax.barh(labels[::-1], ranked["median_pm25"][::-1])
ax.set_xlabel("median PM2.5 of the country's reference-grade stations (µg/m³)")
ax.set_title(f"Countries with at least 10 reference-grade stations, ranked by the median of their newest readings\n"
             f"(a statistic of the reporting monitors, not a country average; OpenAQ, file synced {FILE_SYNCED:%Y-%m-%d %H:%M} UTC)", fontsize=10)
ax.grid(axis="x", alpha=0.3)
fig.tight_layout()
fig.savefig(OUT / "chart.png", dpi=110)
''')
Image("outputs/chart.png", width=800)

run(r'''
result = {"file_synced": FILE_SYNCED.strftime("%Y-%m-%d %H:%M UTC"), "n_stations_total": len(stations), "n_countries_ranked": len(ranked),
          "top_country": ranked.loc[0, "country"], "top_median": float(ranked.loc[0, "median_pm25"]),
          "lowest_country": ranked.iloc[-1]["country"], "lowest_median": float(ranked.iloc[-1]["median_pm25"])}
pd.DataFrame({"name": list(result), "value": [str(v) for v in result.values()]}).to_csv(OUT / "result.csv", index=False)
print("RESULT: " + "; ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items()))
''')

run(r'''
check = duckdb.sql("""
    WITH s AS (SELECT locations_id AS station_id, lat, lon, pm25, datetime_utc AS measured_utc, country FROM latest WHERE is_reference_grade)
    SELECT country, count(*) AS n_stations, median(pm25) AS median_pm25, avg(pm25) AS mean_pm25
    FROM s GROUP BY country HAVING count(*) >= 10 ORDER BY median_pm25 DESC, mean_pm25 DESC""").df()
assert check["country"].tolist() == ranked["country"].tolist()
assert np.allclose(check["median_pm25"].values, ranked["median_pm25"].values, atol=1e-6)
assert duckdb.sql("SELECT count(*) FROM latest WHERE is_reference_grade").fetchone()[0] == result["n_stations_total"]
print("second route agrees on the ranking, the medians and the total")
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

