"""One command from the game's Paz folder to the map tiles.

    python build.py --paz "C:/Pearlabyss/BlackDesert/Paz"
    python build.py --paz "C:/Pearlabyss/BlackDesert/Paz" --publish

Needs Python 3.10+, numpy and Pillow (`pip install -r requirements.txt`). It reads the client's
radar images (`rader_X_Y.dds`, 128 px per 12,800-unit world sector) with bdopaz.py and writes
tiles/{z}/{x}_{y}.webp for zooms 1-7 plus tiles/version.json. The game is only read.
--publish force-pushes tiles/ to the gh-pages branch of `origin` (history is not kept).

Grid. A world sector is 12,800 x 12,800 cm; the client's radar image of one is 128 x 128 px, so one pixel is 100 cm.
That is zoom 7: a 256 px tile holds 2 x 2 sectors, sector (sx, sy) lands in tile x = (sx + 134) // 2, y = (140 - sy) // 2
(x grows east, y grows south). The pixel of world (0, 0) is (17152, 18048) at zoom 7, (34304, 36096) at zoom 8, so with
world x, z in cm the zoom 8 pixel is (34304 + x / 50, 36096 - z / 50): exactly what bdo-sieges (`gameToPixel`) uses. The
origin was measured against the tiles bdo-sieges used before (nodewar.gg), which are the same radar images in the same
place. Zoom 7 is the radar's own resolution; the map stretches it for deeper zooms. Every lower zoom is the one above
halved. A sector without an image, and the HIDDEN_SECTORS (radar images that hold placeholder art or junk), show open
sea; the rest of the viewable area is filled with plain sea tiles. The sector layout and the HIDDEN_SECTORS list come from
iSayZes/BDO-PAZ-Browser (MIT, (c) 2026 SayZes).
"""
from __future__ import annotations

import argparse
import io
import json
import os
import random
import re
import shutil
import stat
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image

import bdopaz

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".cache"
TILES = ROOT / "tiles"

MIN_ZOOM, NATIVE_ZOOM = 1, 7
SECTOR_PX, TILE_PX = 128, 256
X_SHIFT, Y_SHIFT = 134, 140  # sector (sx, sy) -> tile ((sx + X_SHIFT) // 2, (Y_SHIFT - sy) // 2)
SEA = (30, 54, 56)
# The area a viewer can show (bdo-sieges: MAX_BOUNDS) in zoom-7 pixels; all of it gets tiles, open sea included.
VIEW_WIDTH, VIEW_HEIGHT = 32000, 30720
QUALITY = 82

RADAR = re.compile(
    r"^ui_texture/new_ui_common_forlua/widget/rader/minimap_data_pack/rader_(-?\d+)_(-?\d+)\.dds$", re.I
)
# Open sea sectors drawn where a tile has a sector without a radar image.
SEA_FILLERS = tuple((x, 64) for x in range(-20, -8))
# Radar images with placeholder art or junk, drawn as sea: inclusive (min x, min y, max x, max y).
HIDDEN_SECTORS = (
    (-63, 75, 114, 91), (-134, 81, -125, 140), (-124, 125, -80, 140), (-80, 139, -74, 140),
    (-73, 140, -68, 140), (-62, 92, -24, 125), (-23, 92, 114, 140), (-73, -11, -54, 76),
    (-108, 56, -74, 70), (-134, -75, -74, 65), (-90, 71, -74, 74), (-73, -75, -56, -14),
    (-50, -75, -35, -53), (-34, -75, 24, -70), (-17, -55, -17, -55), (-22, -61, -22, -61),
    (-4, -59, -4, -59), (110, -75, 114, 66), (-55, -75, -51, -35), (-20, -59, -17, -58),
    (-20, -69, 2, -60), (3, -69, 16, -64), (77, -75, 109, -25), (69, -75, 76, -39),
    (66, -75, 70, -42), (65, -75, 65, -64), (60, -75, 64, -70), (59, -75, 65, -73),
    (3, -63, 4, -62), (8, -63, 9, -63), (10, -63, 14, -61), (55, -75, 59, -73),
    (103, -24, 109, -13), (98, -24, 103, -24), (101, -23, 102, -23), (102, -22, 102, -22),
    (-50, -52, -50, -47),
)

_paz_dir: Path | None = None


def hidden(sx: int, sy: int) -> bool:
    return any(a <= sx <= c and b <= sy <= d for a, b, c, d in HIDDEN_SECTORS)


def save(im: Image.Image, z: int, x: int, y: int) -> None:
    folder = TILES / str(z)
    folder.mkdir(parents=True, exist_ok=True)
    im.save(folder / f"{x}_{y}.webp", "WEBP", quality=QUALITY, method=4)


def _init_worker(paz_dir: Path) -> None:
    global _paz_dir
    _paz_dir = paz_dir


def render_native(job) -> int:
    """One zoom-7 tile from its four sectors."""
    x, y, sources = job
    canvas = Image.new("RGB", (TILE_PX, TILE_PX), SEA)
    for index, entry in enumerate(sources):
        if entry is None:
            continue
        sector = Image.open(io.BytesIO(bdopaz.read_entry(_paz_dir, entry))).convert("RGB")
        if sector.size != (SECTOR_PX, SECTOR_PX):
            sector = sector.resize((SECTOR_PX, SECTOR_PX), Image.Resampling.BOX)
        canvas.paste(sector, ((index % 2) * SECTOR_PX, (index // 2) * SECTOR_PX))
    save(canvas, NATIVE_ZOOM, x, y)
    return 1


def render_parent(job) -> int:
    z, x, y = job
    canvas = Image.new("RGB", (TILE_PX * 2, TILE_PX * 2), SEA)
    for i in (0, 1):
        for j in (0, 1):
            child = TILES / str(z + 1) / f"{2 * x + i}_{2 * y + j}.webp"
            if child.exists():
                canvas.paste(Image.open(child).convert("RGB"), (TILE_PX * i, TILE_PX * j))
    save(canvas.resize((TILE_PX, TILE_PX), Image.Resampling.LANCZOS), z, x, y)
    return 1


def fill_sea() -> int:
    """A sea tile wherever the view has no map: GitHub Pages cannot answer a missing tile with a shared one."""
    buffer = io.BytesIO()
    Image.new("RGB", (TILE_PX, TILE_PX), SEA).save(buffer, "WEBP", lossless=True)
    sea, added = buffer.getvalue(), 0
    for z in range(MIN_ZOOM, NATIVE_ZOOM + 1):
        folder = TILES / str(z)
        folder.mkdir(parents=True, exist_ok=True)
        size = TILE_PX << (NATIVE_ZOOM - z)  # a tile of this zoom in zoom-7 pixels
        for x in range(-(-VIEW_WIDTH // size)):
            for y in range(-(-VIEW_HEIGHT // size)):
                tile = folder / f"{x}_{y}.webp"
                if not tile.exists():
                    tile.write_bytes(sea)
                    added += 1
    return added


def run_jobs(pool: ProcessPoolExecutor, fn, jobs: list, label: str) -> None:
    start = time.time()
    for done, _ in enumerate(pool.map(fn, jobs, chunksize=16), 1):
        if done % 2000 == 0:
            print(f"  {label}: {done:,}/{len(jobs):,}", flush=True)
    print(f"{label}: {len(jobs):,} tiles, {time.time() - start:.0f} s", flush=True)


def publish() -> None:
    origin = subprocess.run(
        ["git", "remote", "get-url", "origin"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()
    pub = CACHE / "publish"
    if pub.exists():
        # git keeps its objects read-only, and Windows does not delete such files.
        for f in pub.rglob("*"):
            f.chmod(stat.S_IWRITE | stat.S_IREAD)
        shutil.rmtree(pub)
    shutil.copytree(TILES, pub)
    (pub / ".nojekyll").write_text("")

    def git(*args: str) -> None:
        print("$ git", *args, flush=True)
        subprocess.run(["git", *args], cwd=pub, check=True)

    git("init", "-q", "-b", "gh-pages")
    git("add", "-A")
    git("-c", "user.name=tiles", "-c", "user.email=tiles@localhost", "commit", "-q", "-m", "tiles")
    git("push", "--force", origin, "gh-pages")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--paz", required=True, help="the game's Paz folder (the one with pad00000.meta)")
    ap.add_argument("--publish", action="store_true", help="push tiles/ to the gh-pages branch of origin")
    args = ap.parse_args()

    paz = Path(args.paz)
    meta = paz / "pad00000.meta"
    if not meta.exists():
        print(f"pad00000.meta not found in {paz}: point --paz at the game's Paz folder")
        return 1

    entries = bdopaz.read_meta(meta)
    version = bdopaz.client_version(meta)
    radar = {}
    for e in entries:
        m = RADAR.match(e.path)
        if m:
            radar[(int(m[1]), int(m[2]))] = e
    if not radar:
        print("no radar images in this client")
        return 1
    print(f"client {version}: {len(entries):,} files, {len(radar):,} radar images", flush=True)

    visible = {s: e for s, e in radar.items() if not hidden(*s)}

    def source(sx: int, sy: int):
        e = visible.get((sx, sy))
        return e if e is not None else visible.get(random.Random(f"{sx},{sy}").choice(SEA_FILLERS))

    # Zoom-7 tiles that hold at least one visible sector; a sector without an image shows open sea.
    tiles = {((sx + X_SHIFT) // 2, (Y_SHIFT - sy) // 2) for sx, sy in visible}
    jobs = []
    for x, y in sorted(tiles):
        left, top = 2 * x - X_SHIFT, Y_SHIFT - 2 * y  # the tile's top-left sector
        jobs.append((x, y, (source(left, top), source(left + 1, top), source(left, top - 1), source(left + 1, top - 1))))

    shutil.rmtree(TILES, ignore_errors=True)
    workers = max(1, min(8, (os.cpu_count() or 2) - 1))
    with ProcessPoolExecutor(workers, initializer=_init_worker, initargs=(paz,)) as pool:
        run_jobs(pool, render_native, jobs, "zoom 7")
        level = set(tiles)
        for z in range(NATIVE_ZOOM - 1, MIN_ZOOM - 1, -1):
            level = {(x // 2, y // 2) for x, y in level}
            run_jobs(pool, render_parent, [(z, x, y) for x, y in sorted(level)], f"zoom {z}")

    print(f"sea: {fill_sea():,} tiles")
    (TILES / "version.json").write_text(json.dumps({"client": version}) + "\n")
    files = list(TILES.rglob("*.webp"))
    size = sum(f.stat().st_size for f in files)
    print(f"Done: client {version}, {len(files):,} tiles, {size / 1e6:.0f} MB in {TILES}")

    if args.publish:
        publish()
    return 0


if __name__ == "__main__":
    sys.exit(main())
