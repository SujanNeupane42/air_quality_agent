WHEN: "event", "episode", "worst days", "extreme", "smoke", "dust storm", "when was it highest", "how unusual".
1. In history "high" is relative to the cell's own record. Default: a day is high when it exceeds the cell's 95th
   percentile for that calendar month over all years, or a level the user gives. State the threshold.
2. An episode is a run of at least 2 consecutive high days, unless the question sets the length. Report each with
   its start and end date, length in days, mean and peak daily value; the longest episode is the earliest one when
   several share the length; the worst is the one with the highest peak.
3. How unusual a value is: its percentile among all days of the same calendar month in the cell's record (about
   780 days per month over 26 years).
4. A named event without dates ("the 2023 wildfire smoke in New York"): do not guess the dates. Look at the daily
   series around the period the user names and let the data set the dates; if nothing stands out, say so.
5. The daily mean of a grid cell is far below the peak a monitor in the plume records: say so. "Is it unusual
   now" is a cross-dataset question (that skill).
