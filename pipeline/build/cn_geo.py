"""Shared helpers for the national builders: the projection, the hex grid and
the lookups from a county or province to its hexes."""

from __future__ import annotations

from ..core.geo import Albers, MapProjection
from ..core.hexgrid import HexGrid
from ..core.store import load_interim


def world():
    return load_interim("_world")


def projection(w) -> MapProjection:
    p = w["projection"]
    return MapProjection(
        min_x=p["min_x"],
        max_y=p["max_y"],
        margin=w["margin"],
        projection=Albers(p["lat1"], p["lat2"], p["lat0"], p["lon0"]),
    )


def grid(w) -> HexGrid:
    g = w["grid"]
    return HexGrid(g["radius"], g["cols"], g["rows"])


def county_cells(w) -> dict[int, list[int]]:
    """County index -> the hexes it owns."""
    out: dict[int, list[int]] = {}
    for i, c in enumerate(w["county"]):
        if c < 0:
            continue
        out.setdefault(c, []).append(i)
    return out


def province_cells(w) -> dict[int, list[int]]:
    """Province (state) index -> the hexes it owns."""
    out: dict[int, list[int]] = {}
    for i, o in enumerate(w["owner"]):
        if o < 0:
            continue
        out.setdefault(o, []).append(i)
    return out


def land_cell_for(grid_obj: HexGrid, w, lon: float, lat: float, owner_of=None) -> int:
    """The hex containing (lon, lat), preferring a Chinese cell."""
    proj = projection(w)
    x, y = proj(lon, lat)
    cell = grid_obj.cell_at(x, y)
    if cell < 0:
        return -1
    owner = owner_of if owner_of is not None else w["owner"]
    if owner[cell] >= 0:
        return cell
    from collections import deque

    seen = {cell}
    q = deque([(cell, 0)])
    while q:
        c, d = q.popleft()
        if d >= 6:
            continue
        for n in grid_obj.neighbours(c):
            if n in seen:
                continue
            seen.add(n)
            if owner[n] >= 0:
                return n
            q.append((n, d + 1))
    return cell
