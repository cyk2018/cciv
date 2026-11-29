"""A minimal Mapbox Vector Tile reader (standard library only).

Only what the map needs: layers, feature attributes and geometry, decoded
from the protobuf wire format into plain Python objects.
"""

from __future__ import annotations

import struct


def _varint(buf: bytes, pos: int):
    result = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


def _fields(buf: bytes):
    """Yield (field_number, wire_type, value) for a protobuf message."""
    pos = 0
    n = len(buf)
    while pos < n:
        key, pos = _varint(buf, pos)
        field, wire = key >> 3, key & 7
        if wire == 0:
            val, pos = _varint(buf, pos)
            yield field, wire, val
        elif wire == 1:
            yield field, wire, buf[pos : pos + 8]
            pos += 8
        elif wire == 2:
            length, pos = _varint(buf, pos)
            yield field, wire, buf[pos : pos + length]
            pos += length
        elif wire == 5:
            yield field, wire, buf[pos : pos + 4]
            pos += 4
        else:
            raise ValueError(f"unsupported protobuf wire type {wire}")


def _packed(buf: bytes):
    pos = 0
    out = []
    while pos < len(buf):
        v, pos = _varint(buf, pos)
        out.append(v)
    return out


def _zz(v: int) -> int:
    return (v >> 1) ^ -(v & 1)


def _value(buf: bytes):
    for field, wire, val in _fields(buf):
        if field == 1:
            return val.decode("utf-8")
        if field == 2:
            return struct.unpack("<f", val)[0]
        if field == 3:
            return struct.unpack("<d", val)[0]
        if field == 4:
            return val
        if field == 5:
            return val
        if field == 6:
            return _zz(val)
        if field == 7:
            return bool(val)
    return None


def _decode_geometry(cmds: list[int]):
    """Decode MVT geometry commands into a list of rings of (x, y) tile units."""
    rings = []
    ring = []
    x = y = 0
    i = 0
    while i < len(cmds):
        cmd = cmds[i]
        i += 1
        op = cmd & 7
        count = cmd >> 3
        if op == 1:  # MoveTo
            for _ in range(count):
                dx = _zz(cmds[i])
                dy = _zz(cmds[i + 1])
                i += 2
                x += dx
                y += dy
                if ring:
                    rings.append(ring)
                ring = [(x, y)]
        elif op == 2:  # LineTo
            for _ in range(count):
                dx = _zz(cmds[i])
                dy = _zz(cmds[i + 1])
                i += 2
                x += dx
                y += dy
                ring.append((x, y))
        elif op == 3:  # ClosePath
            if ring:
                ring.append(ring[0])
                rings.append(ring)
                ring = []
    if ring:
        rings.append(ring)
    return rings


def _decode_feature(buf: bytes, keys: list[str], values: list):
    fid = None
    ftype = 0
    tags = []
    geom = []
    for field, wire, val in _fields(buf):
        if field == 1 and wire == 0:
            fid = val
        elif field == 2 and wire == 2:
            tags = _packed(val)
        elif field == 3 and wire == 0:
            ftype = val
        elif field == 4 and wire == 2:
            geom = _packed(val)
    attrs = {}
    for i in range(0, len(tags) - 1, 2):
        k = tags[i]
        v = tags[i + 1]
        if k < len(keys) and v < len(values):
            attrs[keys[k]] = values[v]
    return {"id": fid, "type": ftype, "attrs": attrs, "rings": _decode_geometry(geom)}


def decode_tile(data: bytes):
    """Decode a .pbf tile into {layer_name: [feature, ...]}."""
    layers = {}
    for field, wire, val in _fields(data):
        if field != 3 or wire != 2:
            continue
        name = None
        feature_bufs = []
        keys = []
        values = []
        for lf, lw, lv in _fields(val):
            if lf == 1 and lw == 2:
                name = lv.decode("utf-8")
            elif lf == 2 and lw == 2:
                feature_bufs.append(lv)
            elif lf == 3 and lw == 2:
                keys.append(lv.decode("utf-8"))
            elif lf == 4 and lw == 2:
                values.append(_value(lv))
        if name:
            features = [_decode_feature(b, keys, values) for b in feature_bufs]
            layers[name] = features
    return layers
