WHEN: "safe", "healthy", "guideline", "standard", "limit", "category", "AQI", "how many days above", "exceed".
1. US EPA PM2.5 categories, the 2024 scale, by concentration in µg/m³ (truncate the value to one decimal first):
     Good 0.0-9.0 | Moderate 9.1-35.4 | Unhealthy for Sensitive Groups 35.5-55.4 | Unhealthy 55.5-125.4 |
     Very Unhealthy 125.5-225.4 | Hazardous 225.5 and above
   Give the category and its range. When the user asks for an AQI: forecast has the feed's aqi and daily_aqi; for
   latest and history say that this project reports concentrations and categories, not an index.
2. Every PM2.5 value can be given its category: an hourly reading of latest, a 3-hour forecast value, a 24-hour
   forecast mean, a daily mean of history. Say which of these the value is.
3. Levels, in µg/m³:
     24-hour: US EPA standard 35; WHO 2021 guideline 15.
     annual:  US EPA standard 9.0 (set in 2024; 12.0 before); WHO 2021 guideline 5.
   A 24-hour level is compared only with a 24-hour mean: a complete next-24-hour forecast mean (8 values) or a
   daily mean of history. An annual level only with the mean of a full calendar year of daily means. Never with a
   single reading, a 3-hour value, a partial window or one month. Another standard (EU, India, China ...) only
   with the value the user gives, or stated as your assumption.
4. Days above a level: count the history days above it per year (N of 365 or 366) and as a percentage; state the
   level. These are UTC-day means of a grid cell: a monitor inside the cell exceeds more often, because a cell
   mean smooths peaks. It is a description, not a regulatory count.
5. Health wording stays with the category's standard meaning — Good: satisfactory. Moderate: acceptable; unusually
   sensitive people may notice effects. Unhealthy for Sensitive Groups: sensitive groups should reduce prolonged
   or heavy outdoor exertion. Unhealthy: everyone should reduce prolonged or heavy outdoor exertion. Very
   Unhealthy: avoid prolonged outdoor exertion. Hazardous: avoid outdoor exertion. Nothing beyond that.
6. Whether a place legally meets a standard cannot be decided here: the standards' own forms are multi-year
   averages and high percentiles over regulatory monitors. Write "above" or "below the level of the standard",
   not "violates" or "complies".
