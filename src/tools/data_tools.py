import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from timezonefinder import TimezoneFinder

from .. import config

MAX_PLACES = config.GEOCODER["max_places_per_call"]

_TIMEZONES = TimezoneFinder()     # coordinates -> time zone name, offline
_FOUND = {}                       # place as typed -> Nominatim's best match (None = no match); kept for the session
_last_request = 0.0               # time of the last request to Nominatim


def _search(place):
    '''Nominatim's best match for one place (a dict), or None when it finds nothing.'''
    global _last_request
    wait = 1.0 - (time.time() - _last_request)          # Nominatim allows one request per second
    if wait > 0:
        time.sleep(wait)
    response = requests.get(config.GEOCODER["url"], timeout=20,
                            params={"q": place, "format": "jsonv2", "limit": 1, "addressdetails": 1, "accept-language": "en"},
                            headers={"User-Agent": config.GEOCODER["user_agent"]})
    _last_request = time.time()
    response.raise_for_status()
    matches = response.json()
    return matches[0] if matches else None


def _describe(place, match):
    '''The lines the model reads for one place.'''
    lat, lon = float(match["lat"]), float(match["lon"])
    address = match.get("address", {})
    state_codes = [value for key, value in sorted(address.items()) if key.startswith("ISO3166-2")]   # e.g. ["IN-PB"]
    state = address.get("state", "unknown") + (f" ({state_codes[0]})" if state_codes else "")
    south, north, west, east = [float(x) for x in match["boundingbox"]]
    tz_name = _TIMEZONES.timezone_at(lat=lat, lng=lon) or "UTC"
    local_now = datetime.now(ZoneInfo(tz_name))
    offset = local_now.strftime("%z")                    # "+0530"
    return (f"{place} -> {match['display_name']} ({match.get('addresstype', 'place')})\n"
            f"  lat {lat:.4f}, lon {lon:.4f} | country {address.get('country', 'unknown')} "
            f"({address.get('country_code', '??').upper()}) | state {state}\n"
            f"  bounding box: south {south:.4f}, north {north:.4f}, west {west:.4f}, east {east:.4f}\n"
            f"  time zone {tz_name} (UTC{offset[:3]}:{offset[3:]}), local time now {local_now:%Y-%m-%d %H:%M %A}")


def geocode(places: list[str]) -> str:
    '''Look up places by name: cities, addresses, landmarks, states, countries. For each one returns the matched
    name and its kind (city, state, country ...), latitude and longitude, country and state with their ISO codes,
    the bounding box (south, north, west, east) and the time zone with the local time now.
    Add the state or country when a name is ambiguous ("Springfield, Illinois", "Punjab, Pakistan"): only the best
    match is returned. A "lat, lon" string ("28.61, 77.21") returns the place at that point, e.g. to name a hotspot.
    Pass all places of the question in one call, at most 10 per call. This is the only tool with internet access.
    Limits: it knows places (OpenStreetMap), not stations, forecast points or grid cells: finding those is your
    code; one best match per place, so a wrong guess for an ambiguous name is silent unless you read the kind and
    country it returns; the point is a city's centre, the bounding box an administrative outline (a country's
    includes overseas parts), neither is a radius; a network error returns "lookup failed" (call again); one
    lookup per second, so one call for all places.

    Args:
        places: the place names to look up ("Delhi, India", "Punjab, Pakistan", "Mauna Loa Observatory") or
            "lat, lon" strings ("28.61, 77.21"); all places of the question in one list, at most 10.
    '''
    lines = []
    for place in places[:MAX_PLACES]:
        try:
            if place not in _FOUND:
                _FOUND[place] = _search(place)
        except requests.RequestException as e:           # network error, timeout, HTTP error: tell the model, do not crash the turn
            lines.append(f"{place} -> lookup failed ({type(e).__name__}); call geocode again for this place")
            continue
        if _FOUND[place] is None:
            lines.append(f"{place} -> no match; try another spelling, or add the state or country")
        else:
            lines.append(_describe(place, _FOUND[place]))
    if len(places) > MAX_PLACES:
        lines.append(f"only the first {MAX_PLACES} of {len(places)} places were looked up; call geocode again for the rest")
    return "\n".join(lines)
