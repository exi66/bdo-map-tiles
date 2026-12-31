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
   python nodes.py --paz "C:/Pearlabyss/BlackDesert/Paz" barriers --out ../bdo-sieges/src/data/dev/barriers.json
   ```

2. In bdo-sieges run `pnpm dev` and switch on the dev layer **«Барьеры игры (dev)»** (bottom left; the app's interface is
   Russian). Borders are drawn with their names and can be filtered by name, area number (`обл.`) or node id (`нода`). A
   label such as `17_new · обл. 13 · нода 622` is a hint taken from the game's tables, not a choice.

3. Put the ones you want into the main file, `NODE_ID=BARRIER_NAME`:

   ```sh
   python nodes.py --paz "C:/Pearlabyss/BlackDesert/Paz" update 622=17_new 1338=21_new --file ../bdo-sieges/src/data/nodes.json
   python nodes.py --paz "C:/Pearlabyss/BlackDesert/Paz" update 702=2_major_new --file ../bdo-sieges/src/data/siege-nodes.json
   ```

   If the node is already in the file only its polygon is replaced; if it is not, an entry is created. Nothing else in
   the file changes. `--dry-run` shows what would happen without writing, `--simplify CM` thins out the points (by
   default all are kept).

## License

The code is [MIT](LICENSE). The map images are game assets, © Pearl Abyss; this is an unofficial tool for a fan project.
