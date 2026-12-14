WHEN: "now", "current", "right now", "today's air", "latest reading", "how is the air in X".
1. Reference-grade first: is_reference_grade == True is the default. Low-cost sensors are less accurate and are
   used only when the user asks for them or when no reference monitor qualifies; then say that they are low-cost
   sensors and name the provider.
2. A place: the nearest qualifying station within 25 miles. Report the station name, provider, coordinates,
   distance, the value, when it was measured on the local clock (datetime_local) and how long ago, and the sync
   time of the file. If several qualify, give the nearest and say how many others are within 25 miles and their
   range; do not average stations unless the question is about the area.
3. Nothing qualifies: say that no reference monitor within 25 miles has reported in the last 4 hours. Then offer,
   each labelled as what it is: low-cost sensors within 25 miles; the nearest reference monitor beyond 25 miles
   with its distance; the forecast value for the current 3-hour step. Never present a far or low-cost value as
   the place's current reading.
4. Many stations (a country, a ranking, a map): filter as in step 1 first, then count, rank or map. State N
   stations and N countries (count them: they change every hour). Reference monitors report from a limited set
   of countries, so "the most polluted place now" means "among the monitors reporting now": say so.
5. A reference reading above 500 µg/m³ is possible (dust, smoke) but rare: report it with station and
   provider, and never let it enter an area value silently; describe an area with the median.
6. When the sync time of the file is more than 2 hours before now, the hourly sync is behind: say that the
   readings may lag.
