# bdo-map-tiles

World map tiles of Black Desert Online, built from the game client, and a tool that pulls node borders out of it. Made
for [bdo-tools](https://github.com/exi66/bdo-tools), usable by anything that needs a BDO map. Everything is read from
your own game installation; the game files are never modified.

Ready-made tiles are served by GitHub Pages (zoom 1–7, WebP); `version.json` holds the client version they were built from:

```
https://exi66.github.io/bdo-map-tiles/{z}/{x}_{y}.webp
```

## Using the tiles

They are 256 px tiles of the flat world map with the usual `{z}/{x}_{y}` naming, y growing south. Zoom 7 is the native
resolution of the client's radar images (1 px = 1 m); there is nothing finer, so a viewer should stop at 7 and stretch
(Leaflet: `maxNativeZoom: 7`). Open sea has plain tiles of its own over the whole area the bdo-tools map can show; a missing tile further out is open sea too.

```js
// Leaflet, flat map (L.CRS.Simple)
L.tileLayer('https://exi66.github.io/bdo-map-tiles/{z}/{x}_{y}.webp', { noWrap: true, maxNativeZoom: 7 });
```

How game coordinates map to tile pixels is described at the top of `build.py`.

## Requirements

Python 3.10+ and an installed game.

```sh
pip install -r requirements.txt
```

## Building the tiles

After a game patch, one command rebuilds the map. `--paz` is the game's `Paz` folder:

```sh
python build.py --paz "C:/Pearlabyss/BlackDesert/Paz"             # build into tiles/ (about a minute)
python build.py --paz "C:/Pearlabyss/BlackDesert/Paz" --publish   # build and publish to the gh-pages branch
```

Without `--publish` nothing is sent anywhere, so you can look at `tiles/` first. With `--publish` the tiles are
force-pushed to the `gh-pages` branch of `origin` (the tiles' history is not kept) and GitHub Pages serves them at the
URL above. To host them yourself, use `tiles/` as it is.

## Own server

After each publish a GitHub workflow (`.github/workflows/image.yml`) packs the tiles into the image
`ghcr.io/exi66/bdo-map-tiles:latest`: nginx on port 80, with longer browser caching than GitHub Pages. A missing tile is open sea: the server answers with one shared tile of the sea colour. With the secrets `DOKPLOY_API_KEY` and `DOKPLOY_URL`
and the variable `DOKPLOY_APP_ID` it then asks Dokploy to redeploy the application.

## Node borders

`nodes.py` extracts the borders of the Node War areas from the game and copies the ones you choose into the data files
of bdo-sieges. It never chooses for you: the game holds many borders, among them old copies, so you look first and name
the ones you want.

1. Write every border of the client into a separate file (the project ignores it in git and leaves it out of the build):

   ```sh
   python nodes.py --paz "C:/Pearlabyss/BlackDesert/Paz" barriers --out ../bdo-tools/apps/web/public/sieges/borders.json --simplify 200
   ```

2. The siege map of bdo-tools shows that file as the layer «Game borders», for everybody: borders are drawn with the
   names of their nodes and territories, and kinds are switched in the layers menu. A label is a hint taken from the
   game's tables, not a choice.

3. Put the ones you want into the main file, `NODE_ID=BARRIER_NAME`:

   ```sh
   python nodes.py --paz "C:/Pearlabyss/BlackDesert/Paz" update 622=17_new 1338=21_new --file ../bdo-tools/apps/web/src/sieges/data/nodes.json
   python nodes.py --paz "C:/Pearlabyss/BlackDesert/Paz" update 702=2_major_new --file ../bdo-tools/apps/web/src/sieges/data/siege-nodes.json
   ```

   If the node is already in the file only its polygon is replaced; if it is not, an entry is created. Nothing else in
   the file changes. `--dry-run` shows what would happen without writing, `--simplify CM` thins out the points (by
   default all are kept).

## Region grids

Besides the walls (`*.barrier`), the client marks zones on grids: `gamecommondata/binary/worldmap*typedata*.bss` and
`*siegeregionforconquest.bss`. A territory war zone that has no barrier of its own can be taken from there.

Format: a 16-byte header (`PABR`), then one byte per cell, 2176 x 1984 cells of 16 m, rows from the south. In game
coordinates (cm), for `worldmapmajorsiegeregiontypedata.bss`:

```
x = -160 * 12800 + column * 1600 + 17600
y =  -88 * 12800 + row * 1600
```

The `+ 17600` (11 cells) is measured, not documented anywhere: with it the territory barriers of Serendia, Calpheon and
Valencia lie on their zones (88-98 % of the barrier inside), without it only 51-85 %. Check it again after a patch, and
before using another grid: it was measured for this one only (`nodes.py` reads the Node War grid without it, for hints).

| Grid | What the values look like (client 3498) |
| --- | --- |
| `worldmapmajorsiegeregiontypedata.bss`, `worldmapmajorsiegeterritorytypedata.bss` | Territory war: 1 Serendia, 2 Calpheon, 4 Valencia; 255 none. No zone was found for Balenos or Mediah |
| `worldmapsiegeregionforconquest.bss` | Node War areas, 39 values |
| `worldmapoceansiegeregionforconquest.bss` | Naval war areas, 19 values |
| `worldmapterritorytypedata.bss`, `worldmapterritorytypedataforconquest.bss` | Territories of the world, 16 and 11 values |
| `worldmapfieldtypedata.bss` | Field types, 12 values |

Only the first row has been checked against the map; the rest are named after their files. Other walls are in
`gamecommondata/edaniabarrier/` and `gamecommondata/hardcorechannelbarrier/`.

### Serendia Territory

The territory war grid has a Serendia zone, but it looks out of date, so the outline in bdo-tools
(`siege-nodes.json`, node 300) is not traced from it. It is three parts: the barrier `1_major_new` in the north-west, the
barrier `12_new` in the middle, around the castle, and the eastern part as drawn on nwstats.ru (approximate: they mark it
as taken from a screenshot). nwstats pixels become game coordinates by `x = (px - 68600) * 25`,
`y = (72200 - py) * 25`. The game has no waypoint for node 300; its location (1700, -98400) is from nwstats too.

## License

The code is [MIT](LICENSE). The map images are game assets, © Pearl Abyss; this is an unofficial tool for a fan project.
