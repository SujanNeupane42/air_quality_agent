WHEN: "forecast", "tomorrow", "tonight", "next hours", "next days", "will it get better", "this weekend".
1. The nearest forecast point within 25 miles of the place, among the distinct points
   (forecast.drop_duplicates(["lat", "lon"])). Report its coordinates and distance; it is a forecast point, not a
   station (data dictionary). No point within 25 miles: say so; do not use a far one.
2. Print how many future values the point has and the time of the last one: that is how far this run reaches.
   A question beyond it is answered with "the forecast reaches until <local time>", not with the last value.
3. "now", "today", "tomorrow", "this week" are counted on the clock of the place, not in UTC. Each value is one
   3-hour step. Put it on the place's clock for the answer:
     local = forecast["datetime_utc"].dt.tz_convert(tz_name)        # tz_name from geocode
   "Tomorrow" is the local calendar day after today: select by local.dt.date and say how many of its 8 steps exist.
4. Windows: the next-24-hour mean is the mean of the next 8 future values, the next-48-hour mean of the next 16.
   With fewer values, report the mean of what exists as an "N x 3 = M-hour mean", never as a 24- or 48-hour mean.
   Give the first and last local time of the window.
5. aqi and daily_aqi are quoted, never averaged (average pm25 instead); "tomorrow's daily_aqi" is the UTC day's.
6. Name the model run (model_run_date) with the values. The file holds no earlier runs, so "how good is the
   forecast" cannot be answered here.
7. Many points (a country, a map): one value per distinct point (step 1). For a period, average each point's
   future values in that period and state how many steps went in.
