"""Node and territory polygons from the game client.

    # every barrier of the client, under its own name, into a separate (dev) file
    python nodes.py --paz "C:/Pearlabyss/BlackDesert/Paz" barriers --out ../bdo-sieges/src/data/dev/barriers.json

    # take the chosen barriers into a data file: NODE_ID=BARRIER_NAME (replaces the polygon, or adds the node)
    python nodes.py --paz "C:/Pearlabyss/BlackDesert/Paz" update 622=17_new 1338=21_new --file ../bdo-sieges/src/data/nodes.json
    python nodes.py --paz "C:/Pearlabyss/BlackDesert/Paz" update 702=2_major_new --file ../bdo-sieges/src/data/siege-nodes.json

The polygons are the walls of the Node War regions: `gamecommondata/villagesiegebarrier/*.barrier`. The folder holds a lot
of leftovers of old versions (`6.barrier` next to `6_new.barrier`, copies under other numbers), and a file name says nothing
about the node, so nothing is picked for you: `barriers` writes them all and the siege map shows them in dev mode
(src/components/map/barriers-layer.tsx), where you pick the ones you need by name.

`update` changes only what it is told to: the polygon of a node that is in the file, or a whole entry for one that is not
(`location` = the node's waypoint in `mapdata_realexplore2.bwp`, the same world coordinates the siege map uses). The rest
of the file stays as it was, down to the line endings. `--dry-run` writes nothing, `--simplify CM` thins the points out.

`barriers` also adds two hints per barrier, from the game's own tables: `area`, the Node War area number under the polygon
(`worldmapsiegeregionforconquest.bss`), and `nodes`, the node ids of that area (`villagesiegeinfo.bss` + `regioninfo.bss`).
Several barriers can share them; they are hints, not a choice.

Names are not part of the polygons: the game keeps the name of a node in its localization (`ads/languagedata_<lang>.loc`
next to the Paz folder, zlib; LOC type 29, key = the node id), which is where the siege map's `names.node.<id>` come from.

The barrier parser follows the project's earlier local/parse_barriers.js; the file layouts, iSayZes/BDO-PAZ-Browser (MIT).
"""
from __future__ import annotations

import argparse
import difflib
import json
import math
import re
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import bdopaz

BARRIER_DIR = "gamecommondata/villagesiegebarrier/"
GRID = "gamecommondata/binary/worldmapsiegeregionforconquest.bss"
# The grid: 8 x 8 cells of 16 m per sector of 12,800 cm, from sector (-160, -88) (region_info.xml SectorInfo).
SECTOR_X0, SECTOR_Z0, CELL_CM, CELLS_PER_SECTOR = -160, -88, 1600, 8
SECTORS_X, SECTORS_Z = 272, 248
NODE_WAR = re.compile(r"\d+_new$")
TERRITORY = re.compile(r"\d+_major_new$")
MIN_GRID_SHARE = 0.4  # a Node War barrier is mostly one area of the grid


# ---------------------------------------------------------------- game data

class Client:
    """The client's files, read on demand."""

    def __init__(self, paz: Path) -> None:
        self.paz = paz
        self.entries = {e.path: e for e in bdopaz.read_meta(paz / "pad00000.meta")}
        self.version = bdopaz.client_version(paz / "pad00000.meta")
        self._cache: dict[str, object] = {}

    def read(self, path: str) -> bytes:
        return bdopaz.read_entry(self.paz, self.entries[path])

    def once(self, key: str, build):
        if key not in self._cache:
            self._cache[key] = build()
        return self._cache[key]

    def barriers(self) -> dict[str, list[tuple[float, float]]]:
        """Barrier name (the file name without .barrier) -> its polygon; files without one are left out."""
        def build():
            out = {}
            for path, entry in sorted(self.entries.items()):
                if path.startswith(BARRIER_DIR) and path.endswith(".barrier"):
                    poly = parse_barrier(bdopaz.read_entry(self.paz, entry))
                    if len(poly) >= 3:
                        out[path[len(BARRIER_DIR):-len(".barrier")]] = poly
            return out
        return self.once("barriers", build)

    def node_areas(self) -> dict[int, list[int]]:
        """Node id -> Node War area numbers: regioninfo.bss (region -> node_key) joined with villagesiegeinfo.bss."""
        def build():
            region_node = {}
            d = self.read("gamecommondata/binary/regioninfo.bss")
            pos = 8
            for _ in range(struct.unpack_from("<I", d, 4)[0]):
                region = struct.unpack_from("<H", d, pos)[0]
                node = struct.unpack_from("<H", d, pos + 0x6F)[0]
                keys = struct.unpack_from("<I", d, pos + 0xD2)[0]
                vectors = struct.unpack_from("<I", d, pos + 0xD6 + 2 * keys)[0]
                if node:
                    region_node[region] = node
                pos += 389 + 2 * keys + 12 * vectors
            if pos != struct.unpack_from("<I", d, len(d) - 8)[0]:
                raise ValueError("regioninfo.bss: the record walk does not end at the string table, the layout changed")
            v = self.read("gamecommondata/binary/villagesiegeinfo.bss")
            pos = 8
            out: dict[int, list[int]] = {}
            for _ in range(struct.unpack_from("<I", v, 4)[0]):
                n = struct.unpack_from("<I", v, pos + 8)[0]
                regions = struct.unpack_from(f"<{n}H", v, pos + 12)
                area = struct.unpack_from("<H", v, pos + 12 + 2 * n)[0]
                for region in regions:
                    if region in region_node:
                        out.setdefault(region_node[region], []).append(area)
                pos += 14 + 2 * n
            if pos != struct.unpack_from("<I", v, len(v) - 8)[0]:
                raise ValueError("villagesiegeinfo.bss: the row walk does not end at the string table, the layout changed")
            return out
        return self.once("node_areas", build)

    def barrier_areas(self) -> dict[str, int]:
        """Node War barrier -> the area number that fills most of it on the grid (barriers that are none are left out)."""
        def build():
            d = self.read(GRID)
            w, h = SECTORS_X * CELLS_PER_SECTOR, SECTORS_Z * CELLS_PER_SECTOR
            if len(d) != 16 + w * h:
                raise ValueError(f"{GRID}: {len(d)} bytes, expected {16 + w * h}; the layout changed")
            grid = np.frombuffer(d, np.uint8, offset=16).reshape(h, w)  # rows run from the south
            out = {}
            for name, poly in self.barriers().items():
                if not NODE_WAR.fullmatch(name):
                    continue
                img = Image.new("1", (w, h), 0)
                ImageDraw.Draw(img).polygon(
                    [((x - SECTOR_X0 * 12800) / CELL_CM, (z - SECTOR_Z0 * 12800) / CELL_CM) for x, z in poly], fill=1
                )
                mask = np.asarray(img, bool)
                cells = grid[mask]
                values, counts = np.unique(cells[cells > 0], return_counts=True)
                if values.size and counts.max() / max(1, mask.sum()) >= MIN_GRID_SHARE:
                    out[name] = int(values[counts.argmax()])
            return out
        return self.once("barrier_areas", build)

    def waypoints(self) -> dict[int, tuple[float, float]]:
        """Node id -> (x, z) of its waypoint in the worldmap graph."""
        def build():
            d = self.read("gamecommondata/waypoint_binary/mapdata_realexplore2.bwp")
            if d[:4] != b"PABR":
                raise ValueError("mapdata_realexplore2.bwp is not a PABR file")
            row = struct.Struct("<IIfffBBB")
            out = {}
            for i in range(struct.unpack_from("<I", d, 4)[0]):
                key, _index, x, _y, z, *_ = row.unpack_from(d, 8 + i * row.size)
                out[key] = (x, z)
            return out
        return self.once("waypoints", build)


def parse_barrier(data: bytes) -> list[tuple[float, float]]:
    """The polygon of a .barrier file: 14-float records, the wall segments have y_low -70000 and y_high 70000."""
    f = np.frombuffer(data, dtype="<f4", count=len(data) // 4)
    hit = np.nonzero(np.abs(f + 70000) < 100)[0]
    if not hit.size:
        return []
    pts = []
    i = int(hit[0]) - 2
    while i + 14 <= f.size:
        if abs(f[i + 9] - 70000) < 1000 and abs(f[i + 2] + 70000) < 1000:
            pts.append((round_half_up(float(f[i + 1])), round_half_up(float(f[i + 3]))))
        i += 14
    return pts


def round_half_up(v: float) -> float:
    return math.floor(v * 10 + 0.5) / 10  # JS Math.round(v * 10) / 10, as the project's earlier parser did


def simplify(poly, tolerance: float):
    """Douglas-Peucker on a closed ring; tolerance in cm (0 keeps every point)."""
    if tolerance <= 0 or len(poly) < 4:
        return list(poly)
    pts = np.array(poly, float)
    keep = np.zeros(len(pts), bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        p, q = pts[a], pts[b]
        seg = q - p
        length = float(np.hypot(*seg))
        rel = pts[a + 1:b] - p
        dist = np.hypot(*rel.T) if length == 0 else np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / length
        k = int(dist.argmax())
        if dist[k] > tolerance:
            keep[a + 1 + k] = True
            stack += [(a, a + 1 + k), (a + 1 + k, b)]
    return [tuple(p) for p in pts[keep]]


def kind_of(name: str) -> str:
    if TERRITORY.fullmatch(name):
        return "territory"
    if NODE_WAR.fullmatch(name):
        return "node"
    return "old"  # N.barrier: the previous layout of the regions (and the map frame)


# ---------------------------------------------------------------- the data file

def num(v: float) -> str:
    return str(int(v)) if v == int(v) else repr(v)


def polygon_block(points, nl: str, indent: str = "    ") -> str:
    inner = ("," + nl).join(f'{indent}  {{ "x": {num(x)}, "y": {num(z)} }}' for x, z in points)
    return f'"polygon": [{nl}{inner}{nl}{indent}]'


def entry_text(node: int, points, location, nl: str) -> str:
    x, z = location
    return nl.join([
        "  {",
        f'    "id": {node},',
        "    " + polygon_block(points, nl) + ",",
        f'    "location": {{ "fmt": "kr", "x": {num(round_half_up(x))}, "y": {num(round_half_up(z))} }}',
        "  }",
    ])


def update_text(text: str, node: int, points, location) -> tuple[str, str]:
    """(new text, 'replaced' | 'added'): the polygon of a node in the file, else a new entry at the end."""
    nl = "\r\n" if "\r\n" in text else "\n"
    start = re.search(rf'^  \{{\r?\n    "id": {node},', text, re.M)
    if start:
        end = text.index(nl + "  }", start.end())
        body = text[start.start():end]
        pattern = re.compile(r'"polygon": \[.*?\r?\n    \]', re.S)
        if not pattern.search(body):
            raise ValueError(f"node {node} has no polygon block in the file")
        return text[:start.start()] + pattern.sub(lambda _m: polygon_block(points, nl), body, count=1) + text[end:], "replaced"
    if location is None:
        raise ValueError(f"node {node} is not in the file and the game has no waypoint for it, so there is no location to add")
    tail = text.rstrip()
    if not tail.endswith("]"):
        raise ValueError("the file must be a JSON array")
    head = tail[:-1].rstrip()
    return head + ("," if head.endswith("}") else "") + nl + entry_text(node, points, location, nl) + nl + "]" + nl, "added"


# ---------------------------------------------------------------- commands

def cmd_barriers(client: Client, args) -> int:
    areas = client.barrier_areas()
    nodes_of_area: dict[int, list[int]] = {}
    for node, node_areas in client.node_areas().items():
        for area in node_areas:
            nodes_of_area.setdefault(area, []).append(node)
    out = []
    for name, poly in client.barriers().items():
        area = areas.get(name)
        out.append({
            "name": name,
            "kind": kind_of(name),
            "area": area,
            "nodes": sorted(nodes_of_area.get(area, [])) if area else [],
            "polygon": [{"x": x, "y": z} for x, z in simplify(poly, args.simplify)],
        })
    out.sort(key=lambda b: ({"territory": 0, "node": 1, "old": 2}[b["kind"]], int(re.match(r"-?\d+", b["name"])[0]), b["name"]))
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    # one barrier per line of header, points compact: the file is for looking at, not for editing
    lines = [json.dumps({k: v for k, v in b.items() if k != "polygon"}, ensure_ascii=False)[:-1] + ', "polygon": ' + json.dumps([[p["x"], p["y"]] for p in b["polygon"]], separators=(",", ":")) + "}" for b in out]
    path.write_text("[\n" + ",\n".join(lines) + "\n]\n", encoding="utf-8")
    print(f"client {client.version}: {len(out)} barriers -> {path} ({path.stat().st_size / 1e6:.1f} MB)")
    return 0


def cmd_update(client: Client, args) -> int:
    pairs = []
    for item in args.pairs:
        m = re.fullmatch(r"(\d+)=(\S+)", item)
        if not m:
            print(f"{item!r}: write NODE_ID=BARRIER_NAME, e.g. 622=17_new (the names are in the barriers file / the dev layer)")
            return 1
        pairs.append((int(m[1]), m[2]))
    barriers = client.barriers()
    for _, name in pairs:
        if name not in barriers:
            near = difflib.get_close_matches(name, list(barriers), n=5)
            print(f"no barrier named {name}" + (f"; similar: {', '.join(near)}" if near else ""))
            return 1
    path = Path(args.file)
    text = path.read_text(encoding="utf-8")
    for node, name in pairs:
        points = simplify(barriers[name], args.simplify)
        text, what = update_text(text, node, points, client.waypoints().get(node))
        print(f"node {node}: {what} from {name}, {len(points)} points" + ("" if len(points) == len(barriers[name]) else f" of {len(barriers[name])}"))
    if args.dry_run:
        print("dry run: nothing written")
    else:
        path.write_text(text, encoding="utf-8", newline="")
        print(f"written {path}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--paz", required=True, help="the game's Paz folder")
    sub = ap.add_subparsers(dest="cmd", required=True)
    bp = sub.add_parser("barriers", help="write every barrier of the client, by name, into a separate file")
    bp.add_argument("--out", required=True, help="e.g. ../bdo-sieges/src/data/dev/barriers.json")
    bp.add_argument("--simplify", type=float, default=0, help="Douglas-Peucker tolerance in cm (default 0: every point)")
    up = sub.add_parser("update", help="take barriers into a data file: NODE_ID=BARRIER_NAME ...")
    up.add_argument("pairs", nargs="+", metavar="NODE_ID=BARRIER", help="e.g. 622=17_new")
    up.add_argument("--file", required=True, help="src/data/nodes.json (or siege-nodes.json)")
    up.add_argument("--simplify", type=float, default=0, help="Douglas-Peucker tolerance in cm (default 0: every point)")
    up.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    paz = Path(args.paz)
    if not (paz / "pad00000.meta").exists():
        print(f"pad00000.meta not found in {paz}")
        return 1
    client = Client(paz)
    return cmd_barriers(client, args) if args.cmd == "barriers" else cmd_update(client, args)


if __name__ == "__main__":
    sys.exit(main())
