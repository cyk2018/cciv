"""Earthquakes in and around China, from the USGS ComCat catalogue.

ComCat is the public catalogue of the US Geological Survey: one CSV with every
event since 1900, its place, depth and magnitude.

The catalogue is queried in five-year windows: the whole country matches ~72,000
events since 1900, and the service refuses any search that matches more than
20,000.  Each window is cached as its own CSV; process() reads them all and
merges the records into one list.
"""

from __future__ import annotations

import csv
import io

from ..core.source import Source, SourceInfo

BASE = "https://earthquake.usgs.gov/fdsnws/event/1/query?format=csv"
START = "1900-01-01"
END = "2026-12-31"
MIN_MAG = 4.0

# lon_min, lat_min, lon_max, lat_max — the Chinese mainland and its neighbours.
BBOX = (73.0, 3.0, 136.0, 54.0)

# The service caps a single search at 20,000 events; five years is comfortably
# below that (the busiest window, 2005-2010, matches ~11,400).
WINDOW_YEARS = 5


def windows() -> list[tuple[str, str]]:
    """The (start, end) windows the catalogue is queried in."""
    out = []
    year = int(START[:4])
    last = int(END[:4])
    while year <= last:
        nxt = year + WINDOW_YEARS
        out.append((f"{year}-01-01", f"{nxt}-01-01" if nxt <= last else END))
        year = nxt
    return out


def query_url(start: str, end: str) -> str:
    return (
        BASE
        + f"&starttime={start}&endtime={end}&minmagnitude={MIN_MAG}"
        + f"&minlatitude={BBOX[1]}&maxlatitude={BBOX[3]}"
        + f"&minlongitude={BBOX[0]}&maxlongitude={BBOX[2]}"
    )


def window_file(start: str, end: str) -> str:
    """The name a window's CSV is cached under."""
    return f"comcat_cn_{start[:4]}-{end[:4]}.csv"


class UsgsQuakesCn(Source):
    info = SourceInfo(
        id="usgs_quakes_cn",
        title="地震目录（USGS ComCat，全国）",
        publisher="美国地质调查局（USGS）",
        homepage="https://earthquake.usgs.gov/earthquakes/feed/",
        license="公有领域（美国政府作品）",
        description=(
            "1900–2026 年中国大陆及周边（东经 73–136 度、北纬 3–54 度）4.0 级以上地震的日期、"
            "震级、深度与震中。"
        ),
        used_for=["地震透镜", "城市视图灾害"],
    )

    def fetch(self, force: bool = False) -> None:
        for start, end in windows():
            self.download(query_url(start, end), window_file(start, end), force=force)

    def process(self) -> dict:
        rows = []
        seen = set()
        for path in sorted(self.raw_dir.glob("comcat_cn_*.csv")):
            text = path.read_text(encoding="utf-8", errors="replace")
            reader = csv.DictReader(io.StringIO(text))
            for r in reader:
                try:
                    lat = float(r["latitude"])
                    lon = float(r["longitude"])
                    mag = float(r["mag"]) if r.get("mag") else None
                    depth = float(r["depth"]) if r.get("depth") else None
                except (TypeError, ValueError):
                    continue
                event_id = r.get("id")
                # The windows share their boundary instants, so the same event can
                # turn up twice; keep the first copy of each id.
                if event_id:
                    if event_id in seen:
                        continue
                    seen.add(event_id)
                rows.append({
                    "time": r.get("time"),
                    "lat": lat,
                    "lon": lon,
                    "mag": mag,
                    "depth_km": depth,
                    "place": r.get("place"),
                    "id": event_id,
                })
        rows.sort(key=lambda x: (x["time"] or ""))
        return {
            "vintage": "USGS ComCat 目录，1900–2026 年，M4.0 以上",
            "quakes": rows,
            "_files": [p.name for p in sorted(self.raw_dir.glob("comcat_cn_*.csv"))],
        }
