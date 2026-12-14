WHEN: a country, state, continent, bounding box or the globe: "average over", "rank countries", "which state",
"where is it highest", "how much of the country is above ...".
1. The cells of the area: by the border test for a country or state, by the bounds for a box, edges included
   (places skill). State N cells; with fewer than 5, say that the mean rests on N cells.
2. An area mean in history is area-weighted. The cells are equal in degrees, not in size: a cell's area is
   proportional to cos(lat), so a cell at 60°N covers half the area of a cell at the equator and a plain mean of
   cells gives it twice the weight its area deserves. Weight each cell by w = cos(radians(lat)):
   mean = sum(pm25 * w) / sum(w). It matters for the globe, continents and large northern countries, hardly
   inside a small country. Say that it is a mean over land area, not a population-weighted exposure: there is no
   population data here.
3. Shares and areas: "how much of the land (or the region) is above a level" is a share of the land area, with
   the same weights; "how many cells" or "share of the cells" is a plain count. Say which one the number is. An
   absolute area in km²: a cell is 0.5 x 111.32 km from south to north and 0.625 x 111.32 x cos(lat) km from
   west to east; multiply these factors in the code, never a rounded constant; sum the cells.
4. Ranking areas (countries, states): assign every cell to its area once (loop over the polygons, test only the
   cells inside each polygon's bounding box: all countries take about 2 s), keep that table (ilat, ilon, area, w),
   join it to history and GROUP BY area. One year for all countries: 1 s. All 26 years in one query: about half
   a minute, so call run_python with timeout=110.
5. Stations or forecast points in an area: counts, medians and ranges, never "the average of the country":
   monitors stand where cities are, not evenly over the area. State N and that it is a statistic of the network.
