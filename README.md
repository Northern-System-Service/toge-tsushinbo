# Toge no Tsushinbo (峠の通信簿)

**English** | [日本語](README.ja.md)

A web map that grades Japan's national roads, prefectural roads, and similar roads by how likely they are to cause car sickness and how hard they are to drive, calculated from the shape of the roads. You don't need to install anything; just open it in a browser.

The map's interface is in Japanese. This README gives the Japanese button labels together with their meaning.

**Map:** https://northern-system-service.github.io/toge-tsushinbo/

## What it does

The map shows the ranking for each prefecture and the top 100 for all of Japan. There are two rankings, car sickness and driving difficulty. Choose a road in a ranking to replay the elevation and curves as if you were driving it.

## How to use

### Map

![The map page. The numbers match the steps below](docs/usage_map.png)

The pink circled numbers (①–⑤) in the image match the steps below (the navy and red numbers are road ranks).

1. **① Click the box labeled 「全国」 (All of Japan)** and choose the prefecture whose ranking you want to see. With 「全国」 selected, the top 100 for all of Japan are shown.
2. **② Use the 「カーブ」 (Curves) and 「走りにくさ」 (Driving difficulty) buttons** to switch between the car sickness ranking and the driving difficulty ranking.
3. **③ Click a road in the ranking list** or a line on the map. A card appears at the bottom of the screen with the road's scores (such as the motion sickness dose), length, and road width. The card's 「Google マップで見る」 (Open in Google Maps) and 「ストリートビュー」 (Street View) links show what the real road looks like.
4. **④ Click the 「▶ 再現」 (Replay) button on the card** to see the elevation and curves as if you were driving the road.
5. **⑤ Click 「設定」 (Settings)** to change the assumptions of the calculation (see "Settings" below).

## Running it locally

These steps run the map on your own computer. You don't need them if you only want to use the published map.

The calculated data is included in `web/public/data/`, so you don't need to run the calculation.

1. **Get the code:** Click the green "Code" button at the top of this page and choose "Download ZIP". The data is large, so this takes a while. On Windows, right-click the downloaded ZIP and choose "Extract All" (you can also use `git clone`).
2. **Install Node.js:** Install the version marked "LTS" (the long-term stable version) from the [Node.js website](https://nodejs.org/). Version 22.12 or later is required.
3. **Open a command window** in the extracted folder (the folder that contains the `web` folder and `README.md`).
   - Windows: Open the folder in File Explorer, type `cmd` in the address bar, and press Enter (Command Prompt opens).
   - Mac: Open Terminal, type `cd ` (with a trailing space), drag the folder into the Terminal window, and press Enter.
4. **Paste the following three lines one at a time, pressing Enter after each:**

   ```
   cd web
   npm install
   npm run dev
   ```

   `npm install` takes a few minutes. After `npm run dev`, the window looks as if it has stopped, but it is running. Leave the window open.

5. **Open it in your browser:** Open the URL shown in the window (usually `http://localhost:5173/`).

To stop it, press Ctrl+C in the command window. On Windows, if you are asked "Terminate batch job (Y/N)?", press Y and then Enter. Next time, you only need to run `cd web` and `npm run dev`.

### Troubleshooting

| Problem | What to do |
|---|---|
| `npm` is not found | Node.js is not installed. After installing it, open a new command window |
| Running `npm` in PowerShell stops with a red error | Open Command Prompt as in step 3 and run it there |
| Double-clicking `index.html` does not work | You need to run `npm run dev` as above and open the URL it shows |
| The port is not `5173` | If another program is using port 5173, a different port is used. Open the URL that is shown |
| The background map or the replay elevation does not appear | They are loaded from GSI's servers, so you need an internet connection |

The rest of this README is for people who want to know how the calculation works or want to run it themselves.

## Roads covered

National roads, prefectural roads, and scenic toll roads (for example, roads named "... Skyline"). Expressways and municipal roads are not included. However, motor-vehicle-only roads drawn as national roads in OpenStreetMap (some expressway-class roads) are included. Roads recorded as closed to cars are excluded. Unpaved roads are handled differently by the two rankings: the car sickness ranking excludes them by default (you can include them in the settings), and the driving difficulty ranking always includes them. In terms of OpenStreetMap [tags](https://wiki.openstreetmap.org/wiki/Tags), these are roads with [`highway=trunk`, `highway=primary`, or `highway=secondary`](https://wiki.openstreetmap.org/wiki/Key:highway), and roads with `highway=tertiary` and `toll=yes`.

Because car sickness is measured by the strength of sway over five minutes, short roads that take less than five minutes to drive at the assumed speed are not in the car sickness rankings (they are in the driving difficulty rankings).

## How car sickness (curves) is scored

Roads with tight curves driven fast and for a long time score higher. The calculation has four steps.

1. **Measure the curves:** Place a point every 10 m along the road and compute how tight each curve is (the area right around intersections is excluded).
2. **Assume a driving speed:** The upper speed limit is the speed limit recorded in OpenStreetMap, or 60 km/h if there is none. On curves, the car is assumed to slow down so that the lateral acceleration does not exceed 3.0 m/s² (decelerating at 1.5 m/s², accelerating at 1.0 m/s²).
3. **Compute the "sway strength":** From the side-to-side motion, keep only the slow sway that takes 4 to 30 seconds for one right-left-right cycle, and call its magnitude the "sway strength" (m/s²).
4. **Form sections and rank them:** Join stretches where the five-minute sway strength is 1.4 m/s² or more into one section, and rank the sections. (Ranks are per section, not per road, so the same road can appear several times. The value 1.4 was chosen to give a reasonable number of sections.)

The color of the lines on the map shows the sway strength of a 2 km window centered on each 500 m piece. The width of the lines shows the road width: thin lines mean roads narrower than 5.5 m, and thick lines mean roads 13 m or wider.

### Settings

| Setting | Description |
|---|---|
| 狭い道は遅めに走る (Drive slower on narrow roads; on by default) | Single-lane roads (one lane shared by both directions, with no center line; `lanes=1` in OpenStreetMap) are capped at 50 km/h, and those narrower than 3 m at 40 km/h. The number of lanes comes from OpenStreetMap; only roads without a lane record are treated as single-lane if they are narrower than 5.5 m. (So roads recorded as two-lane do not get these lower caps, even if they are narrow.) |
| 長く続く揺れも数える (Count long-lasting sway; on by default) | Sorts by `motion sickness dose = sway strength over the whole section × √(time to drive the section in seconds)`. This is our own adaptation of the motion sickness dose value (MSDV) in ISO 2631-1 to lateral sway. When off, sections are sorted by the strength of the five minutes with the most sway |
| 未舗装の道も含める (Include unpaved roads) | Adds roads recorded as unpaved to the calculation, capped at 30 km/h |
| アップダウン（試作）(Ups and downs; experimental) | Reads the elevation every 10 m along the road from GSI's elevation tiles (10 m grid) and measures how much the gradient, smoothed over 200 m, fluctuates around the 1 km average gradient (%). 「順位に掛ける」 (Apply to the ranking) multiplies the ranking value by (1 + gradient fluctuation ÷ 5) (5 is a provisional value). 「アップダウンの順」 (Sort by ups and downs) sorts by gradient fluctuation, largest first |

## How driving difficulty is scored

This is our own grading, based on the suburban and mountain criteria of the Ministry of Land, Infrastructure, Transport and Tourism's "Road Drivability Map" (道路の走りやすさマップ). It does not reproduce the official evaluation.

Roads are cut into 500 m pieces and classified as follows. Here, "single-lane" means a road with one lane shared by both directions (no center line), not one lane in each direction.

| Grade | Condition |
|---|---|
| 走りやすい (Easy) | Two or more lanes, and curves with a radius under 150 m make up 10% or less of the length |
| やや走りやすい (Fairly easy) | Two or more lanes, and curves with a radius under 60 m make up 10% or less of the length |
| やや走りにくい (Fairly hard) | The remaining roads with two or more lanes, and single-lane roads that are not "Hard" |
| 走りにくい (Hard) | **Single-lane** pieces that meet any of the following: (a) curves with a radius under 30 m make up more than 10% of the length; (b) stretches narrower than 3 m make up 20% or more; (c) stretches narrower than 5.5 m make up half or more, **and** curves with a radius under 60 m make up more than 10%. Also any piece that is **half or more unpaved** |

- Roads narrower than 5.5 m are treated as single-lane even if they are recorded as two-lane (except one-way roads).
- Sections are ranked by a score that adds up single-lane, narrowness, sharp curves, unpaved, and the length of continuous single-lane road, compared by the average over the highest-scoring 2 km of each section.
- Sidewalks, shoulders, steep grades, guardrails, passing places, rockfall risk, and rough road surfaces are not considered.
- The number of lanes and the surface come from OpenStreetMap, and how often they are recorded differs by prefecture (lanes: 32–100%, surface: 22–100%). In prefectures with few records, single-lane or unpaved roads are more easily missed. The recording rate of each prefecture is in `records` (a ratio from 0 to 1) in `web/public/data/<prefecture>/difficulty.json`.

## Replay

Choose a section in a ranking and click 「▶ 再現」 (Replay) to see the elevation and curves as if you were driving it at the assumed speed. It works in every ranking, for both car sickness and driving difficulty, for all of Japan and for each prefecture.

- The speed and the side-to-side sway are calculated in the same way as the rankings. Driving difficulty sections use the speeds of 「狭い道は遅めに走る」 (Drive slower on narrow roads).
- The elevation is loaded by your browser directly from GSI's elevation tiles when the replay opens. At bridges and tunnels (recorded in OpenStreetMap), the elevations before and after are joined with a straight line.
## Recalculating

These steps are for rebuilding the rankings with new road data or changing how they are calculated. You don't need them to run the map.

- **Computer:** Tested on Linux (including WSL on Windows). It is designed to work on a Mac too, but this has not been tested. It does not work as is in Windows Command Prompt or PowerShell.
- **Python:** Version 3.12 or later is required (the libraries used cannot be installed on older versions). On Ubuntu you may first need `sudo apt install python3-venv`.
- **Free disk space:** 1–2 GB for one prefecture, 10 GB or more for all of Japan (the source data and intermediate files are large).
- **What it uses:** The calculation uses Python (GeoPandas, Shapely, SciPy, and others), map tiles are PMTiles created with GDAL, and the page uses MapLibre GL JS. PMTiles is a format that packs map "tiles" into a single file. The Python library pyogrio ships with GDAL built in, so you don't need to install GDAL separately. No tile server is used; everything runs from static files.

The programs are grouped into six parts.

1. `pipeline/01_extract.py`, `01b_places.py`, `02_merge.py`: extract national and prefectural roads, and the passes and municipalities used for section names, from OpenStreetMap, and join the roads by route number
2. `03_index.py`, `04_segments.py`: calculate the side-to-side sway and rank the sections
3. `05_width.py`, `09_difficulty.py`: determine road widths and driving difficulty
4. `12_updown.py`, `13_updown_all.py`: calculate the ups and downs (hilliness; experimental)
5. `06_catalog.py`, `07_tiles.py`, `10_borders.py`: create the national rankings, map tiles (PMTiles), and prefecture borders
6. `14_replay.py`, `15_replay_pack.py`: create the speed and sway every 10 m used by the replay

### Preparation

Run all commands from here on in the top folder of the repository (where `README.md` is). If you ran `cd web` in "Running it locally", go back with `cd ..` first. Kagawa, a small prefecture, takes about five minutes; prefectures with more roads take longer.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
mkdir -p data/raw data/work data/out
```

Download the following two datasets and put them in `data/raw/`. The National Land Numerical Information (国土数値情報) and the elevation tiles are downloaded automatically during the calculation.

- OpenStreetMap data for each region from [Geofabrik](https://download.geofabrik.de/asia/japan.html). In the row for the region containing the prefecture you want, download the `.osm.pbf` link. There are eight regions: hokkaido, tohoku, kanto, chubu, kansai, chugoku, shikoku, and kyushu (for example, `data/raw/kanto-latest.osm.pbf` for Gunma; the prefecture-to-file mapping is in `pipeline/config.py`)
- "Land" and "Minor Islands" from [Natural Earth](https://www.naturalearthdata.com/downloads/10m-physical-vectors/) (file names `ne_10m_land` and `ne_10m_minor_islands`). Extract each downloaded ZIP into a folder with the same name, such as `data/raw/natural_earth/ne_10m_land/ne_10m_land.shp`. They are used for prefecture borders, so they are needed only when you calculate two or more neighboring prefectures (not for a single prefecture)

### Calculating a prefecture

This example uses Gunma. For other prefectures, replace `gunma` with the prefecture name in `pipeline/config.py`. When rebuilding with new data, first delete `data/work/<prefecture>/` and `data/out/<prefecture>/` so that no earlier results remain. Run the steps in this order. If you redo any step, also redo everything from `run_difficulty.sh` on (driving difficulty and replay depend on whether the unpaved calculation exists).

```bash
pipeline/run_prefecture.sh gunma                    # car sickness ranking, road widths, map lines
pipeline/run_unpaved.sh gunma                       # setting that includes unpaved roads
pipeline/run_difficulty.sh gunma                    # driving difficulty
PREF=gunma .venv/bin/python pipeline/12_updown.py   # ups and downs
pipeline/run_replay.sh gunma                        # replay
```

The four scripts starting with `run_` print 「完了: gunma」 (Done: gunma) when they finish. In prefectures without unpaved roads, `run_unpaved.sh` ends with 「対象なし: gunma」 (Nothing to do: gunma), which is normal. If 「失敗」 (Failed) appears, the reason is written in a file starting with `log_` in `data/work/` (for example, `data/work/log_run_gunma.txt`). `12_updown.py` does not write a log file; its errors appear on screen.

### Combining prefectures (needed even for one prefecture)

This combines the calculated prefectures into the prefecture list, the national rankings, and the prefecture borders. The page reads the prefecture list first, so run the following four lines even if you calculated only one prefecture. To calculate all of Japan, run the five lines above for each of the 47 prefecture names in `PREFECTURES` in `pipeline/config.py`, and then run the following. `pipeline/run_updown_all.sh` and `pipeline/run_replay_all.sh` can rebuild the ups and downs and the replay data for all calculated prefectures at once.

```bash
.venv/bin/python pipeline/13_updown_all.py
.venv/bin/python pipeline/06_catalog.py
PREF=national .venv/bin/python pipeline/07_tiles.py
.venv/bin/python pipeline/10_borders.py
```

### Viewing the results

The results are created in `data/out/`. To view them, swap them in for the included data. The first line moves the original data to `data/published/`, and the second line makes the page read `data/out/`. Only the prefectures you calculated appear in the prefecture list.

Run the page in the same WSL (Linux) environment as the calculation. Install Node.js in WSL and run `npm install` and `npm run dev` in `web`. If you already ran `npm install` on Windows, delete `web/node_modules` and install again (the packages differ by operating system).

```bash
mv web/public/data data/published
ln -s ../../data/out web/public/data
```

To restore the original data:

```bash
rm web/public/data
mv data/published web/public/data
```

## Please note

- The rankings are estimates calculated from OpenStreetMap and other records and from assumed speeds. They do not measure actual car sickness or safety, and they are not evaluations by the government or road administrators.
- The speeds assumed in the calculation are not recommended driving speeds. Follow the legal speed limits and the signs on site. Do not operate the map while driving.
- The rankings do not judge whether a road is good or bad, and they do not encourage you to go and drive these roads. These are also everyday roads for local residents, so please keep noise down and do not speed.
- Road closures, including winter closures, are not reflected. Check road information before you go.
- Because of errors in the records, the data may differ from the actual roads. The accuracy of the data is not guaranteed.

## Contact and bug reports

- Please report bugs or comments about road rankings in this repository's Issues.
- Errors in road shapes, lane counts, surfaces, and so on can be fixed in [OpenStreetMap](https://www.openstreetmap.org/). Fixed records will be reflected the next time the data is rebuilt.

## License and data sources

The code (the programs in `pipeline/` and `web/`) is under the [MIT License](LICENSE). The calculated data (`web/public/data/`) is published as a database under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The LICENSE (MIT) does not apply to the data. When you use the data, credit the sources below in addition to following the ODbL terms. The screenshots in `docs/` and `web/public/ogp.png` contain GSI tiles and OpenStreetMap maps, so they are not under the MIT License and follow the respective terms (the GSI Content Terms of Use and the ODbL). The licenses of the packages bundled in the published map (such as MapLibre GL JS and PMTiles) are collected in `THIRD_PARTY_LICENSES.md`, which is created by the build (it is also placed in the published map). The files and fields are described (in Japanese) in [`web/public/data/README.md`](web/public/data/README.md). The original data sources are as follows.

- Roads: [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) (ODbL 1.0; data from November 26–30, 2026)
- Road widths: created by processing ["National Land Numerical Information (Road Data)" (国土数値情報（道路データ）), Ministry of Land, Infrastructure, Transport and Tourism](https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N13-2024.html) (as of September 2024, CC BY 4.0)
- Ups and downs: created by processing [GSI Tiles (elevation tiles, Fundamental Geospatial Data digital elevation model) (地理院タイル（標高タイル（基盤地図情報数値標高モデル））)](https://maps.gsi.go.jp/development/ichiran.html) (tiles usable with source attribution)
- Prefecture borders: created by clipping OpenStreetMap administrative boundaries with land areas from [Natural Earth](https://www.naturalearthdata.com/) (public domain)
- Background map: [GSI Tiles (地理院タイル)](https://maps.gsi.go.jp/development/ichiran.html) (pale map). At zoom levels 8 and below, the attribution required by GSI also applies:
  Shoreline data is derived from: United States. National Imagery and Mapping Agency. "Vector Map Level 0 (VMAP0)." Bethesda, MD: Denver, CO: The Agency; USGS Information Services, 1997.

Google, Google Maps, and Street View are trademarks of Google LLC. This project is not affiliated with or endorsed by Google.
