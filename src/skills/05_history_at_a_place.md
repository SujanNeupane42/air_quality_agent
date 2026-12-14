WHEN: the past at one place or a few: "in 2019", "last 10 years", "typical", "seasonal cycle", "monthly mean",
"annual mean", "which month is worst", "how was it during ...".
1. The grid cell of the place (places skill); state the cell centre. The statistics skill holds the defaults
   (which mean, percentiles, seasons); PM2.5 is right-skewed, so give the median next to the mean.
2. Periods: "last N years" counts back from 2025, the last complete year (last 10 years = 2016-2025). "This time
   of year" = the same calendar month(s) in the years of the archive.
3. Do not remove outliers or zeros: high days are real events and zeros are real model output; N is the number
   of days, no completeness rule is needed.
4. Two places in one cell have identical history: say so instead of comparing them.
5. Days are UTC days. Far from Greenwich a "day" is shifted against the local day by up to half a day: it matters
   for single-day questions, not for monthly or annual means.
