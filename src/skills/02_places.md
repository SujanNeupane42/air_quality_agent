WHEN: the question names a place (city, address, landmark, state, country, region) or gives coordinates.
1. geocode every place of the question in one call. Read the result before using it: the matched name and its
   kind (is "Georgia" the country or the state?), the coordinates, the bounding box. If the match is not what the
   user meant, call again with the state or country added. State the resolved name in the answer.
   Coordinates given by the user are used as they are. geocode("lat, lon") names the place at a point: use it to
   name a hotspot (a cell, a station) found in the data.
2. Distance = the haversine formula (great-circle distance on a sphere), in miles. With all four angles in radians:
     a = sin((lat2 - lat1) / 2)**2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2)**2
     miles = 3958.8 * 2 * arcsin(sqrt(a))
   Write it with numpy so that one call gives the distance from a place to every station. Never a distance in
   degrees.
3. A point place (city, address, landmark) in latest or forecast: the distance from the place to every station,
   or to every distinct forecast point, then the nearest one that qualifies. Default radius 25 miles. Beyond it a station or point does not represent the place: say that none
   is within 25 miles and how far the nearest one is, instead of using it silently.
4. A point place in history: the cell that contains it (the formula in the data dictionary). No radius: the place
   shares its value with everything inside the cell. Two cases to check:
   - On a cell edge: cell centres are every 0.5° of latitude and 0.625° of longitude, so the edges lie halfway
     between two centres. A point exactly on an edge belongs to two cells (four at a corner). Test:
     (lat + 90) / 0.5 or (lon + 180) / 0.625 has a fractional part of exactly 0.5. Then tell the user the place
     is on a cell boundary, name both cells, and give the number for both.
   - No rows: the cell is sea (or an island too small for the grid). Say that the place has no land cell of its
     own, then use the cell with rows whose centre is nearest to the place (great-circle distance from the place
     to the cell centres: the 8 neighbours first, wider when they are sea too) and give that cell, its centre and
     the distance.
5. A big city has many stations and can spread over 2-4 cells; its geocoded point is the centre. "PM2.5 in Delhi"
   from one station is that station's value, not a city mean: say so, or use every station inside the bounding
   box when the question is about the city as a whole.
6. An area (country, state, region): the bounding box from geocode selects candidates, the border decides.
   Country and state borders are in the sandbox (Natural Earth, nothing to download):
     import shapely, cartopy.io.shapereader as shpreader
     recs = list(shpreader.Reader(shpreader.natural_earth("10m", "cultural", "admin_0_countries")).records())
     poly = shapely.union_all([r.geometry for r in recs if r.attributes["ISO_A2_EH"] == "IN"])   # the country code geocode gave
     inside = df[shapely.contains_xy(poly, df["lon"], df["lat"])]                                # df: stations, points or cells
   Country attributes: NAME_LONG, ISO_A2_EH (two letters, as in latest.country), CONTINENT, SUBREGION (UN regions,
   e.g. "Southern Asia"). States and provinces: natural_earth("10m", "cultural", "admin_1_states_provinces_lakes")
   with name, admin (the country's name) and iso_3166_2 (the state code geocode gives, e.g. IN-PB).
   A country's border includes its overseas parts (France includes French Guiana): say so, or keep only the cells
   inside the bounding box of the mainland. For whole countries in latest, the country column is quicker than
   the border.
7. Every land cell, for an area or the globe: one day of history lists them once (quick):
     cells = duckdb.sql("SELECT ilat, ilon FROM history WHERE datetime = DATE '2025-01-01'").df()
   A cell belongs to an area when its centre is inside the border. About 12,000 coastal cells have their centre
   in the sea and belong to no country: intended, they are mostly water. Small countries have few cells; state N.
8. A box given as latitude and longitude bounds: a cell belongs to the box when its centre is inside it, edges
   included. Centres lie on whole and half degrees of latitude and on multiples of 0.625° of longitude, so a
   bound on such a value runs exactly through a row or column of centres: those cells count; say how many sit on
   an edge. In SQL the box is a BETWEEN on the indices: ilat from ceil((south + 90) / 0.5) to
   floor((north + 90) / 0.5), ilon from ceil((west + 180) / 0.625) to floor((east + 180) / 0.625).
