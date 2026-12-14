WHEN: any number computed from daily values: a mean, a median, a percentile, a season, a normal or an anomaly, a
change or a trend, a correlation, a count of days: the project's defaults for what the question leaves open.
1. Means: an annual, monthly or seasonal mean is the mean of all daily values of that period, every day equal;
   never a mean of monthly means. A mean over several years (a period, a season over 2001-2025) is the mean of all
   its days. The seasonal cycle, "normal" or climatology is the mean per calendar month (or per season) over all
   years of the period.
2. Spread: PM2.5 is right-skewed, so describe a distribution by the median next to the mean, and its spread by
   percentiles (p05, p95) or the interquartile range rather than by the standard deviation alone. Percentiles:
   linear interpolation between ranks (numpy's default, Hyndman-Fan type 7), written "95th percentile (p95)".
3. Seasons: the meteorological seasons DJF, MAM, JJA, SON. A winter is named after the year of its January:
   winter 2001 = December 2000 + January and February 2001. Winter and summer follow the hemisphere (south of the
   equator winter = JJA): name the months in the answer. The archive runs from January 2000 to December 2025, so
   the first complete winter is 2001 (winter 2000 has no December 1999) and December 2025 belongs to winter 2026:
   use complete seasons only, and say which season was dropped.
4. Levels: "above" and "exceeds" mean strictly greater (>); "at or above" means >=.
5. Changes: an anomaly is the value minus the climatology of the same calendar month (or season) over a stated
   reference period. The percent change between two periods is (late - early) / early x 100 with both periods
   named; the difference of two percentages is given in percentage points.
6. Trend: only with at least 10 annual values; with fewer, describe the change between two periods and do not
   call it a trend. Default: ordinary least squares of the annual means on the year (scipy.stats.linregress), the
   slope in µg/m³ per decade with its 95 % confidence interval and two-sided p-value; "significant" only when
   p < 0.05, otherwise "no significant trend". Look at the series first: when it turns (a rise, then a fall),
   report the two periods separately. The robust alternative, when asked for or with outlying years: the Theil-Sen
   slope and the Mann-Kendall test (scipy.stats.theilslopes, scipy.stats.kendalltau). History is a model estimate:
   a small trend is less certain than its p-value suggests.
7. Correlation: Pearson's r on the daily values, with n and the p-value (scipy.stats.pearsonr); Spearman's rho
   when the question asks for a rank or monotonic association. A correlation is not a cause.
8. Day of week: the weekday of the UTC date; weekend = Saturday and Sunday; weekend effect =
   (weekend mean - weekday mean) / weekday mean x 100.
9. Rounding: compute at full precision and round only in the answer (the decimals are in the rules). Round, never
   truncate; the EPA categories (standards skill) are the one place where a value is truncated.
