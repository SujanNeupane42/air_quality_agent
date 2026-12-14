WHEN: before the first query of an analysis.
1. Open only the dataset the question needs: a history question never opens latest or forecast, and a
   current-conditions question never touches history. latest and forecast are small: when the question needs
   one, read the whole file with pandas, pd.read_parquet(LATEST). State the sync time (from the state block) of
   each file the answer used.
2. history is 579 million rows: never pd.read_parquet a yearly file (one year alone takes a large part of the
   sandbox's memory as a DataFrame). Let DuckDB aggregate and bring back only the result:
     df = duckdb.sql("SELECT ... FROM history WHERE ...").df()
   duckdb.sql(...) alone is a query that has not run; .df() runs it. Always use duckdb.sql: it carries the memory
   limit and the views; do not open another connection. DuckDB may use 3 GB of the sandbox's 4 GB; pandas,
   figures and your variables share the rest. A query that needs more than DuckDB's limit ends with an
   out-of-memory error (the kernel survives). Python rarely gives memory back after del, so not loading is the
   only real protection: read the memory line at the end of every run_python result.
3. Fast and slow in history:
   - one cell: WHERE ilat = 237 AND ilon = 412 gives all its days at once. Filter on the integers ilat and ilon,
     never on a latitude computed in the query.
   - a period: WHERE datetime >= DATE '2020-01-01' AND datetime < DATE '2021-01-01' is fast for all cells of a
     year. WHERE year(datetime) = 2020 reads every file: many times slower. year() and month() are fine in
     SELECT and GROUP BY.
   - many cells (a country, a list of places): put them in a small DataFrame with columns ilat, ilon and join it:
     FROM history JOIN my_cells USING (ilat, ilon). DuckDB reads a pandas DataFrame by its variable name. The
     join is fast even over all years; an (ilat, ilon) IN (...) list is several times slower.
   - the whole archive, every cell and every year, in one GROUP BY: the slowest query there is, tens of seconds.
     Call run_python with timeout=110.
4. What kills the sandbox (all variables are lost): median(), quantile() and approx_quantile() keep every value
   in memory, and DuckDB's memory limit does not stop them. They are fine for one cell, for a country, and for
   all cells of one year. For all cells over all years, run them in bands of grid rows and concatenate (all land
   lies in ilat 60 to 349, so bands of 40 rows make 8 queries):
     parts = [duckdb.sql(f"SELECT ... FROM history WHERE ilat BETWEEN {lo} AND {lo + 39} GROUP BY ...").df() for lo in range(60, 350, 40)]
   A window function (a rolling mean) over all cells: one year at a time; all years at once ends with an
   out-of-memory error.
5. Aggregate before the data leaves DuckDB, to what the question needs: years for a span of many years, months for
   one to three years, days only for one cell or a short window.
6. The value column is float32: write MERRA2_CNN_Surface_PM25::DOUBLE AS pm25 when daily rows go to pandas, so
   means and printed values are exact. avg() and sum() in DuckDB already return doubles.
