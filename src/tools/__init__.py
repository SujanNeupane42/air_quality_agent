"""
sandbox_tools.py   run_python, view_figure                                (touch the sandbox)
data_tools.py      geocode                                               (host-side, needs the internet; data-specific)
history_tools.py   fetch_turn                                            (reads SQLite)

There are no analysis tools: every number comes from code the model writes in the sandbox. A distance is such
code too: the haversine formula, in miles, is written in the places skill (src/skills/02_places.md).
"""
from pydantic_ai import Tool

from .sandbox_tools import run_python, view_figure
from .data_tools import geocode
from .history_tools import fetch_turn

TOOLS = [Tool(run_python,   sequential=True),       # never two code calls at once on one kernel
         Tool(geocode,      sequential=True),       # one request per second to Nominatim: never two calls at once
         view_figure, fetch_turn]
