WHEN: before drawing a map: "map", "where", "show the region", "spatial pattern", "hotspots".
A map is a figure: the figures skill applies; this adds what is special about maps.
1. Give with the map the numbers nobody can read off colours: the min and the max with the coordinates of their
   cells or points, and a mean only when the question asks for one (area-weighted for cells). Do not geocode the
   extremes: a place name for them only when the question asks where.
2. Area: the bounding box of the place from geocode, widened by about 10 % (ax.set_extent). ccrs.PlateCarree()
   for regions, ccrs.Robinson() with ax.set_global() for the globe. A box also shows the neighbours: write "in and
   around", or draw the border of the area on top with ax.add_geometries([poly], crs=ccrs.PlateCarree(), ...).
3. Grid (history): put the values into the full grid and draw it; cells without a value stay NaN, so the sea is
   blank, not zero:
     grid = np.full((361, 576), np.nan);  grid[df["ilat"], df["ilon"]] = df["pm25"]
     ax.pcolormesh(lons, lats, grid, transform=ccrs.PlateCarree(), shading="nearest")      # lons, lats: the 576 and 361 cell centres
4. Points (latest, forecast): ax.scatter with transform=ccrs.PlateCarree(), sorted so the high values are drawn
   last. Say N points and which ones (fresh reference stations unless asked otherwise; one forecast point per
   location).
5. Outlines, all in the sandbox: ax.coastlines("50m"), ax.add_feature(cfeature.BORDERS.with_scale("50m")), and
   cfeature.STATES, LAND, OCEAN, LAKES the same way. Scales: "110m" for the globe, "50m" for countries and
   continents, "10m" for states and cities (slower, about 10 s). Nothing else can be loaded: no rivers, no map
   tiles, no terrain.
6. Colours: levels on a sequential map, the scale capped near the 98th percentile with extend="max" on the colour
   bar. EPA categories in the six EPA colours, the edges at the lower bound of each category:
     edges  = [0, 9.1, 35.5, 55.5, 125.5, 225.5, 1000]
     colors = ["#00E400", "#FFFF00", "#FF7E00", "#FF0000", "#8F3F97", "#7E0023"]      # ListedColormap(colors), BoundaryNorm(edges, 6)
   A difference or a trend on a diverging map centred on zero; say in the colour bar label what positive means.
   Several panels share one colour scale and one colour bar.
7. Latitude and longitude labels: gl = ax.gridlines(draw_labels=True, linewidth=0.2); gl.top_labels = gl.right_labels = False
   Two traps with these labels, both measured in this sandbox:
   - fig.savefig(..., bbox_inches="tight") then saves only the colour bar, the map itself is cropped away.
     Fix: set the title with an explicit position, ax.set_title("...", y=1.01), and the tight save keeps the whole
     map. fig.canvas.draw() before the save does NOT help.
   - never call fig.tight_layout() on a map with gridline labels: it ends in a GEOSException at save time
     ("Points of LinearRing do not form a closed linestring"). The figure then stays open and unsaved.
8. Figure check for a map: where the highest and the lowest values are, against the table; a map that is blank,
   one single colour, without coastlines, or with the data outside the frame is a FAIL.
