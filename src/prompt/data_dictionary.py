DATA_DICTIONARY = """
### data dictionary — three datasets of surface PM2.5 in µg/m³, read-only under /data
They are three different things: latest = measurements at monitors, forecast = machine learning model output at fixed points,
history = a CNN model estimate on a grid. Each is a pandas-readable parquet path and a DuckDB view of the same name.
Timestamp columns are pandas datetime64 in microseconds (latest, forecast) or milliseconds (history), never
nanoseconds: take a time difference as the difference of two timestamps and .dt.total_seconds(), or compare
with pd.Timedelta; never cast a timestamp to int64 and divide by 1e9 or 60e9, that reads a 2-hour gap as 0.12 minutes.

**latest** — /data/latest.parquet (LATEST) — measured PM2.5 from OpenAQ, replaced every hour.
One row per station: its newest valid PM2.5 value, measured at most 4 hours before the sync time (synced_at_utc).
Older values are dropped at sync time, so every row is a recent reading. How many stations and countries are in
the file changes from hour to hour: count them, never assume a number.
- locations_id (int, OpenAQ location id, unique), sensors_id (int), station (str, name; empty for a few),
  country (str, ISO two-letter code: IN, US), provider (str, who reports it: AirNow, EEA, CPCB, AirGradient,
  Clarity ...), lat, lon (decimal degrees)
- is_reference_grade (bool): True = reference monitor of an official network; False = low-cost sensor
- pm25 (float), datetime_utc (timestamp, UTC: when it was measured), tz_name (the station's time zone),
  datetime_local (str: the same moment on the station's clock, with its UTC offset)
- synced_at_utc (str): when the file was written; the same in every row
Facts:
- Age: at most 4 hours at sync time, so up to about 5 hours when the file is read an hour later. A time stamp
  after now is a station clock error.
- Values: non-positive values and the fill values -1, 999, -999, 9999 were removed at sync time. There is no
  upper limit: a value above 500 is possible (dust, smoke).
- One value per station: no time series, no 24-hour mean, no "yesterday". Most values are hourly means.
- A station that has not reported in the last 4 hours is not in the file: "no station near a place" can mean
  "no recent reading there". Several stations can share the same coordinates.

**forecast** — /data/forecast.parquet (FORECAST) — a machine-learning PM2.5 forecast made from NASA GEOS-FP
fields, one model run per day, replaced when a new run appears. One row per forecast point and 3-hour value.
- lat, lon (decimal degrees): a forecast point is a distinct lat, lon pair; that is its only identity
- site_name (str): the feed's label for the point, a place name or a code such as DE_29; neither unique nor an
  id, for your orientation only, never in the answer. In the answer a point is "the forecast point at <lat>,
  <lon>, N miles from <place>"; geocode("lat, lon") names the place at it when the question needs a name.
- datetime_utc (timestamp, UTC): the time the value is for; eight per UTC day: 01:30, 04:30, ... 22:30
- pm25 (float): the forecast value for that 3-hour step
- aqi (int): the US EPA AQI formula (2024 breakpoints) applied to that single 3-hour value by the feed;
  daily_aqi (int): the same formula applied to the mean of the eight values of that UTC day
- model_run_date (str, YYYY-MM-DD: the date of the model run that produced the row), synced_at_utc (str: when
  the file was written)
Facts:
- A forecast point is a fixed location where the model was trained (a monitoring site), not a live monitor:
  its values are model output. Whether a measurement exists there is a question for latest.
- Several site names can share one lat, lon pair (the same point under two or three labels): take the distinct
  lat, lon pairs before counting points or averaging over them, else a shared point counts two or three times.
- A run covers three UTC days, 72 hours: 24 values per point, eight per UTC day. How many of them still lie in the future depends on the time now: count them.
  Values with datetime_utc before now are past forecast steps, not measurements.
- For a few hours after a new run arrives, points can be on two model runs: model_run_date is per row, and the
  state block lists the run date(s) in the file.
- The model's inputs are GEOS-FP aerosol and meteorology fields on a grid of 0.25° latitude x 0.3125° longitude.
  Forecast points inside the same GEOS-FP cell share the same inputs and usually have the same values.

**history** — /data/MERRA2_ARCHIVE/<year>/data.parquet (HISTORY is the glob over all 26 years) — MERRA-2 CNN
surface PM2.5: hourly model estimates averaged to one daily mean per land grid cell, 2000-01-01 to 2025-12-31.
579 million rows (60,935 cells x 9,497 days), 22 million per year, sorted by ilat, ilon, datetime.
- ilat (int, 0-360), ilon (int, 0-575): the cell's row and column in the MERRA-2 grid
- datetime (timestamp without time zone: the UTC day at 00:00)
- MERRA2_CNN_Surface_PM25 (float): mean of the 24 hourly values of that UTC day
Facts:
- The grid is regular, 0.5° latitude x 0.625° longitude, so there is no table of cells:
    centre of a cell:           lat = -90 + 0.5 * ilat          lon = -180 + 0.625 * ilon
    cell that contains a point: ilat = round((lat + 90) / 0.5)  ilon = round((lon + 180) / 0.625) % 576
  A cell reaches 0.25° north and south and 0.3125° east and west of its centre. It is about 35 miles north to
  south everywhere, and 43 miles east to west at the equator, narrowing towards the poles (33 miles at 40°N,
  22 miles at 60°N).
- Land only: the 60,935 cells with any land in MERRA-2, from 60°S to 84.5°N (ilat 60 to 349). No ocean, no
  Antarctica. A cell with no rows is open sea or an island too small for the grid: there is no history there.
  A coastal cell can be mostly water.
- Complete: every cell has every day; there are no missing values. Zeros are real model output (3.6 % of all
  values, nearly all north of 58°N). Values range from 0 to 957; the median is about 4.
- One value stands for the whole cell: every place inside a cell shares it, and a city and its surroundings
  are one number. It is a model estimate (reanalysis plus a neural network trained on monitors), not a measurement.
- Daily means only: no hour of the day. Nothing after 2025-12-31: between that day and now there is no data
  (latest holds only the newest value of each station).
"""
