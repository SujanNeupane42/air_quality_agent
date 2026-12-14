WHEN: a question that needs two or three datasets: "is today unusual", "forecast against measured", "how does
the forecast compare with the usual level", "now against the past".
1. A difference between two datasets mixes a real difference with differences of scale (a point, a grid cell),
   of averaging time (about one hour, 3 hours, a day) and of method (measured, modelled): say this with every
   such comparison, and do not call it the error or bias of one dataset.
2. Linking them:
   - station -> forecast point: the nearest point. Within half a mile it is the same site (many forecast points
     have a station of latest that near); otherwise say how far apart they are.
   - station or forecast point -> history: the cell that contains it.
   - by country: latest.country is the ISO two-letter code = ISO_A2_EH of the country borders.
3. Unusual for the season: compare with the cell's daily values of the same calendar month in all years (about
   780). A 24-hour forecast mean is compared with them directly; a single reading only with the caveat that one
   hour is set against daily means.
4. Forecast against measurement, now: pair each reference reading of latest with the forecast step nearest in time at
   the same site (time difference at most 1.5 hours). It is one moment: it describes today's agreement, it does
   not validate the model.
5. Never join latest or forecast with history into one time series: there is a gap from 2026-01-01 to now, and
   they are different products.
6. Many places: state for each place which station, forecast point and cell were used.
7. When the datasets disagree strongly at a place (a factor of 2 or more), report both numbers and the reasons
   the data itself shows (a distant station, an old reading, a low-cost sensor, a coastal or mountain cell); do
   not pick the one that fits the story.
