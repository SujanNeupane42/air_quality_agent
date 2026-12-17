"""Download the VIIRS images of this folder from NASA Worldview Snapshots.

NOAA-21 VIIRS true colour (corrected reflectance), one PNG per day. Every image covers exactly the map area of
the question, 23 to 62 N and 128 to 62 W, at 0.05 degrees per pixel (1320 x 780 pixels), north at the top.
An image that is already here is not downloaded again.

Run:  python download_viirs.py
"""
from pathlib import Path
from urllib.request import urlretrieve

FOLDER = Path(__file__).parent
SOUTH, WEST, NORTH, EAST = 23, -128, 62, -62
DAYS = ["2026-07-14", "2026-07-15", "2026-07-16", "2026-07-17"]

for day in DAYS:
    image = FOLDER / f"{day}.png"
    if not image.exists():
        urlretrieve("https://wvs.earthdata.nasa.gov/api/v1/snapshot?REQUEST=GetSnapshot"
                    f"&TIME={day}&BBOX={SOUTH},{WEST},{NORTH},{EAST}&CRS=EPSG:4326"
                    "&LAYERS=VIIRS_NOAA21_CorrectedReflectance_TrueColor&WRAP=day"
                    "&FORMAT=image/png&WIDTH=1320&HEIGHT=780", image)
    print(image.name, round(image.stat().st_size / 1e6, 1), "MB")
