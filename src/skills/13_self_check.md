WHEN: always, before the answer. Order: numbers -> figure, if one is warranted -> figure check -> answer.
1. The second route for the headline result, for example: an annual mean from the daily rows instead of from the
   monthly table; the nearest station by sorting all distances instead of an idxmin; a 24-hour forecast mean from
   the 8 rows printed; a country mean for one year from the per-cell table instead of one SQL sum. If the two
   differ beyond rounding, find out why, fix it and check again: never explain a mismatch away.
2. Plausibility for these datasets: PM2.5 is never negative; history values lie between 0 and about 960; a fresh
   reading above 500 is rare; a latest reading is at most about 5 hours old (4 at sync time) and not in the future; forecast
   values used are after now; history dates lie between 2000-01-01 and 2025-12-31; the station or forecast point
   is within the radius you state; the grid cell centre is within 0.25° latitude and 0.3125° longitude of the
   place; N is consistent from step to step (rows before and after every filter and join); a result that looks
   too clean or too extreme deserves one more look.
3. The "Checked:" line names each check and, for each figure, what you read off it and that it matched, e.g.
   "Checked: annual means recomputed from daily rows (match to 2 decimals); 9,497 days in, 26 years out; figure
   <file> read back: max <value> in <year>, min <value> in <year>, both equal the table."
4. When the question names the files and their columns, read that clause once more before the answer and compare
   every CSV header with it word for word; a column named differently is renamed, not explained. The file names and the columns (for CSV files) have to match exactly with what user requests at all times.
