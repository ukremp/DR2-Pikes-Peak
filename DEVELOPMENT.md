# Pikes Peak for DiRT Rally 2.0: developer guide

Working notes for whoever continues the Pikes Peak stage: how it is built, what the game requires, what was
learned the hard way, and what is left. `README.md` is the user guide (how to use the installer); the release package carries the same file.

**Status (2026-12-15).** The stage is accepted as it looks: `pikes\objects21` (objects20 plus three borrowed lighting
files for the stage conditions selectors) with stock DR2 road rain (`build_rain.py`), installed as
`pikes\usa__pikes_peak.nefs`, SHA-256 `DACB107B40D4B2F8469C10AD261717C2FAB2777D21AB27DCAC85665AC36391C3`; gravel
overlay `pikes\usa__pikes_peak_gravel.nefs` `10684A4440C953617ED1EC4C06F32CB57C44C60579E61BBE2BD987C009419D74`.
Plugin E17 (no co-driver, Tarmac / Gravel surface). Confirmed in game. Work from
here is polish. The wider "Hill Climb" patch for DR2 is not finished (section 10).

---

## 1. Ground rules

These come from the owner and hold for every change:

- The built folder (`_pikes_peak_poc` with `pikes\`, `menu\`, `work\` and the archives) is never shared: it
  contains material from both games. The source, the package and the installer contain none and may be shared.
- **Do not convert DR1 objects.** Every DR1 object, tree, crowd or prop is replaced by the closest **stock DR2
  analogue placed at DR1's spot** (position, rotation, size, id, visibility slot). The single agreed exception
  is DR1's "PIKES PEAK HILL CLIMB" hay bale (`pke_haybale_a`), converted on request. DR1 data may decide
  *where* and *how much*, never *what is drawn*.
- New England (`usa_rally_01`) stays stock. No game file is modified; the only addition is `xinput9_1_0.dll`.
- Pikes times are never posted to RaceNet (the plugin blocks `TimeTrial.PostTime`). Test offline.
- The plugin logs host and path only, never headers, bodies or tokens.
- Never send crash reports: copy the dump if needed, then close the CrashRpt window without sending.
- Do not touch `_graphics_controls_work`.

## 2. How it runs

- **Plugin** `xinput9_1_0.dll` (source `plugin_src\pikes_plugin.c`, settings `pikes_plugin.ini`, log
  `plugin.log`): replaces menu files (`menu\`), mounts `pikes_frontend.nefs`, redirects the mount of
  `locations\usa__pikes_peak.nefs` to `pikes\usa__pikes_peak.nefs`, sets up the Time Trial from the Pikes screen,
  and blocks uploads for location `pikes_peak`. `Run-Enable.cmd` / `Run-Disable.cmd` install or remove it.
  Build: `work\toolchain\llvm-mingw-*\bin\x86_64-w64-mingw32-clang -O2 -Wall -shared -o <dir>\xinput9_1_0.dll
  plugin_src\pikes_plugin.c` (output file must be named `xinput9_1_0.dll`, it names itself inside; set TMP to a
  folder on the output's drive or lld fails to move its temp file), then copy to `plugin\`, put its SHA-256 in `hashes.json`
  (`plugin`) and run `Run-Enable.cmd`. Only the current build (E17) is kept; earlier test builds (E3, E4c,
  E10-E16) were sent to the Recycle Bin on 2026-11-22/26 and 2026-12-12/15. Keep the previous build next to a new one until it
  is confirmed.
- **All classes in the Pikes car select (E11, 2026-11-22):** the Time Trial car list (`*0x1416952d0`) is rebuilt
  by `0x1403e0750 (list, flag)`, which takes the classes of one discipline (catalogue table `0xf848713d` links
  classes to disciplines `0x744671e9`: 1 rally, 2 rallycross, 3 landrush, ...) and adds all their cars
  (`0x1403e05f0`). The car select builds one tab per class from that list (`FUN_140358e00`, state+0x270). The
  plugin detours `0x1403e0750` and, during a Pikes session only, repeats its clear and passes the classes of every
  discipline (deduplicated; landrush has no cars). Logged as `Pikes car list: N classes (...), M cars`. Switch:
  `pikes_plugin.ini [pikes] all_classes` (0 = stock rally-only list). Normal Time Trial is unchanged.
  Confirmed in game on 2026-11-22 (rallycross tabs shown, rallycross cars drive the stage); part of the patch.
- **Stage conditions (E12, 2026-11-22; design `docs\2026-11-22-pikes-stage-conditions-design.md`):** the PIKES PEAK
  tile opens `tt_stage_select_pikes` (state `4170000003`, class `StateTimeTrialStageSelect`; `build_menu.py`), a
  copy of the Time Trial stage select whose Location Conditions list is replaced by **Time of day** (Dawn / Day /
  Dusk / Night, data `pikes_time_index`) and **Conditions** (Clear, dry surface / Cloudy, wet surface,
  `pikes_surface_index`). After the Time Trial confirm the plugin (`pikes_conditions`) reads both and writes the
  conditions preset (type `0x0b779432`) to `gs+0x330`; on any read or lookup failure it logs and keeps the game's
  choice. Logged as `Pikes conditions: <time> / <surface> -> preset N`.
- **Last choice remembered (E13, 2026-11-26):** each Pikes confirm saves the two indices (`pikes_plugin.ini [pikes]
  last_time_of_day / last_conditions`, default Day / Clear). The screen declares no defaults for them: an
  `SBDataDeclarator` applied its values *after* the stage select filled the screen and reset the choice. Instead the
  plugin detours the stage select's fill method (vtable `0x141265318` slot 16, `0x140355060`, called by the base
  enter `0x1402d2040` once per visit right after the screen opens) and creates both values there with the game's own
  sequence (path, scope `0x140c7e2d0`, lock, find-or-create `0x140c80850`, set int `0x1401ea790`, unlock), as the
  stage select does for its `location_conditions_index`. Logged as `Pikes stage select: selectors set to the last
  choice ... (ok; read back t / s)`. Confirmed in game: kept after Back from the car select and after a restart.
- **No co-driver voice (E14, 2026-12-04, confirmed in game 2026-12-12):** a hill climb is driven alone. The game's
  global audio-event call `0x140b0a4e0 (audio system, const char *name)` posts Wwise events with no game object;
  the replay screen's co-driver toggle (data `codriver_calls_enabled`, `0x14050a320`) posts `mute_co_driver` /
  `unmute_co_driver` through it, and leaving the replay (`0x140502910`) posts `unmute_co_driver`. The audio system
  is `*(*(*0x141695150 + 8) + 8 * *(int *)0x141693fa4)`. During a Pikes session the plugin posts `mute_co_driver` at
  every state enter (`0x1402768c0`, now installed whatever `[log] states` says) and swaps the game's own
  `unmute_co_driver` (always the exe string `0x14127efc8`) for `mute_co_driver`; at the main menu it posts
  `unmute_co_driver` once. Logged as `co-driver muted (<state>)` / `co-driver unmuted (main menu)`. Switch:
  `pikes_plugin.ini [pikes] codriver` (0 = silent, default; 1 = stock). The stage data still carries one New England
  call per route (`convert_shared_logic`); it is silenced, not removed.
- **Surface: Tarmac / Gravel (E15-E17, 2026-12-12/15, confirmed in game; design
  `docs\superpowers\specs\2026-12-12-pikes-gravel-surface-design.md`):** a third row on the Pikes stage select
  (data `pikes_road_index`, texts `lng_pikes_road*`, saved as `[pikes] last_road`; `[pikes] gravel=0` keeps every
  run tarmac). The stage archive serves both surfaces; gravel adds four things:
  - **Collision** (`build_gravel.py`, `gravel.py`): copies of every `route_N/track.jpk` with the road codes `TSD+`,
    `TRD+`, `CON+` turned into `GMD+` (medium gravel; it goes wet in the rain) and a fixed field of dips and bumps
    (`BUMP_BANDS`, about +-3-4 cm) on the road, under `tracks/locations/usa/pikes_peak/gravel/` in
    `pikes_frontend.nefs`. On gravel runs the plugin's file open hook (`0x14083c580`) opens them instead.
  - **Road look**: `pikes\usa__pikes_peak_gravel.nefs`, an overlay with a gravel `tracksplit.pssg` (DiRT Rally's
    `pikes_peak_historic_02` road textures by name, the asphalt bases as its fine gravel `bas_44`, the three
    asphalt decal sets fully transparent, the asphalt edge band of 12 verge textures filled with their own dirt).
    Big level files are read straight from the mounted archives, never through the file open, so the plugin mounts
    the overlay right above the location archive (mount B hook). The location loader `0x140505ae0` keeps the
    location mounted between runs and pops one archive per entry it unloads (`0x140822d90 (fs, expected)`, the
    top of `fs+0x38`'s vector): the plugin pops the overlay first whenever it is on top, and when the surface
    changes between two runs it sets bit 4 of the location's desired entry (`+0x14`; path at `+0x58`, list at
    loader `+0x80`) so the loader remounts it. Logged as `gravel overlay mounted / unmounted`,
    `Pikes surface changed to ...: the location archive is remounted`.
  - **Route records** (`build_catalogue.py`): routes 673-676 are gravel twins of 669-672 (surface field 47 = 2) in
    region 48, an unlisted clone of the Pikes region 47, so the list still shows four stages. At the confirm the
    plugin swaps `gs+0x320` for the twin (`gravel_route_of`: same location, route and title, index + 4); gravel
    tyres follow. Known issue: best times and ghosts are not saved on gravel yet.
  - **Rain** is no longer gravel-only: Pikes' road meshes came from DiRT Rally with a full water film in their vertex
    colours (bytes A/B = 76-191 / 0; the road shaders read A as a film over the whole surface, B as water in the
    texture's hollows). `build_rain.py` (objects stage) gives them stock DR2's 0 / 230, so wet tarmac is no mirror.

  | | Clear / dry | Cloudy / wet |
  |---|---|---|
  | Dawn | 47 sunrise_dry | 46 sunrise_wet |
  | Day | 1 midday_dry | 11 midday_wet |
  | Dusk | 4 dusk_dry | 8 dusk_wet |
  | Night | 3 night_dry | 15 night_wet |

  How conditions work (found 2026-11-22): the stock stage select offers only the two presets of the region's
  `0xf183ad33` record (Pikes: midday dry, midday wet); its code reads just those two fields. The route table
  `0x29199252` ("weather mix") holds *weather types* (`0xc09c7101`, e.g. 4 cloudy, 11 light rain showers) with
  weights, not presets: a preset id there crashes the stage select (`0x1400fef60` on a NULL record). A preset loads
  `lighting_<time>_<surface>_00.xml` from the stage archive by its time code (dawn uses the dusk file, sunrise the
  sunset file); a missing file gives a broken sky. Pikes lacked three, now made by `build_lighting.py` from stock game
  files: sunset dry is derived from New England's stock `lighting_sunset_wet_00.xml` (road dried, sky offsets as
  DirtFish's, sun turned to Pikes' sunset, -143; byte for byte the accepted file); dusk wet (-166) and night wet (6)
  are copied from Scotland rally_03 with only `skyRotationAngle` changed to Pikes' own. Confirmed in game: all 8
  cells.
- **Catalogue:** location `pikes_peak` (id 181), cloned from New England, with four routes:

  | Archive slot | Stage | DR1 route | Length |
  |---|---|---|---|
  | `route_0` | Full Course | `route_0` | 19.8 km |
  | `route_2` | Sector 1 | `route_2` | 6.7 km |
  | `route_3` | Sector 2 | `route_4` | 6.9 km |
  | `route_4` | Sector 3 (to the summit) | `route_6` | 7.5 km |

  Slots `route_1` and `route_5` exist because New England has six; they are copies of slots 0 and 2 and are not
  in the menu. Code constant: `SLOTS = {0: 0, 1: 0, 2: 2, 3: 4, 4: 6, 5: 2}` (slot -> DR1 route) in
  `build_roadside.py`.
- **DR1 source files:** `<DR1>\tracks\locations\usa\pikes_peak` (read only). `<DR1>` and `<DR2>` stand for the
  DiRT Rally and DiRT Rally 2.0 game folders (`source\paths.py`).

## 3. Build chain

**Everything from the game files, in one command (2026-11-28).** `source\build_all.py` builds the stage archive, the
frontend archive and the menus from stock game files only, the way a friend's PC will (spec 5.3):

```
python source\build_all.py --dr1 <DR1> --dr2 <DR2> --root <OUT> [--steps extract,base,stage,frontend,menus,check] [--keep-work]
python source\build_all.py --dr1 <DR1> --dr2 <DR2> --root <OUT> --check-menus      (MENUS ok / MENUS stale)
```

- Steps, always in this order: **extract** (every `inputs.json` entry into ROOT, each checked against its stock
  SHA-256), **base** (`build_base.STEPS` -> `pikes\base`), **stage** (`rebuild_pikes.stage_resets / stage_trees /
  stage_objects` -> `pikes\usa__pikes_peak.nefs`), **frontend** (-> `pikes_frontend.nefs`, reading this run's stage
  archive), **menus** (`work\live_system` from `game_1.dat`, then `build_menu.build` -> `menu\`; runs alone for
  Repair), **check** (menus read back; `build-result.json`: archive SHA-256s, the SHA-256 of every archive entry,
  menu files, `seconds`, `peak_bytes`, library versions).
- Stdout is only the protocol: `PROGRESS <i> <n> <step> <text>`, then `RESULT ok <seconds>` or
  `RESULT fail <code> <message>`. Exit codes: 0 ok, 1 other, 2 a game file missing / not stock / unreadable or
  `game_1.dat` menus the builder can't use, 3 disk full, 4 DR2 running, 5 usage. Step details go to
  `ROOT\logs\build.log`.
- Before writing anything it checks that DR2 is not running and that every game file the chosen steps read exists
  (`GAME_FILES` in `build_all.py`: 70 DR1 files, the DR2 exe, `game.dat`, `game_1.dat` and 10 location archives),
  naming each missing one with its location.
- Intermediate archives (`pikes\base`, `grasscrowd`, `resets`, `trees`), `work\base` and `cache\` are deleted once
  the next stage has read them, unless `--keep-work`. Children run with `PYTHONHASHSEED=0`, `PYTHONUTF8=1`.
- **numpy CPU path is pinned** (Task 8). numpy picks SIMD code (AVX2, AVX-512, ...) at run time, which could change
  float results in the last bits on a friend's CPU and break the hash check. `build_all.py` sets
  `NPY_DISABLE_CPU_FEATURES` for every child to every dispatched feature this PC enables
  (`numpy_cpu_pin()`: numpy's own `__cpu_dispatch__` filtered by `__cpu_features__`; numpy warns on names it does
  not dispatch, so the list is never hard-coded). Measured 2026-11-28 here (14 features, AVX-512 PC): a build with
  all disabled (root `<SCRATCH>\pikes_scratch_npy`, 504 s) gave the same `files`, stage, frontend and menus hashes as
  the default build, so the pin costs nothing and removes the CPU as a variable.
- **Measured on the owner's PC:** a full build takes **500-508 s** and peaks at **about 10.5-10.8 GB** beyond the
  start (before the gravel step; 2026-12-15 with it: 585 s, peak 13.8 GB, outputs identical to the installed ones). 2026-11-28 (root `<SCRATCH>\pikes_scratch_all`, warm file cache): 500 s (extract 14,
  base 91, stage 363, frontend 8, menus 1, check 23), peak 10.46 GB beyond the start (during base: `cache\` +
  `work\base` + pack's 4.1 GB archive + `pikes\base`), 6.1 GB left in ROOT afterwards. Outputs: stage
  `5416A103...E3C8` (objects21), frontend `BB59FF78...3CB8`, `menu\` identical to `<POC>\menu` (built from this
  PC's modded `game_1.dat`). `--steps menus` alone: 1 s; `--check-menus`: under 1 s. 2026-12-01: the same build
  run by the installer app with the embeddable Python runtime into a scratch target took 508 s, same hashes. The
  release manifest's `disk_bytes` comes from these numbers (`release\reference.json`, `release\make_release.py`);
  its `minutes` is a slower PC's time (30, `minutes` in `reference.json`), which the app quotes as "up to about".
- **Never pass `--root <POC>` on this PC**: it would replace the installed `pikes\usa__pikes_peak.nefs`,
  `pikes_frontend.nefs` and `menu\`.

**Release (friends' installer).** `python release\make_release.py VERSION [--owner NAME]`:
- needs `.lint-private.txt` (ignored; the owner's private strings, one per line) and refuses without it;
- puts the owner into `LICENSE` and `installer\src\AppInfo.cs`; if either changed, it stops: commit both and run
  the same command again;
- refuses while `source\`, `installer\` or a packaged file has uncommitted changes; the package is made from the
  committed files (HEAD), never from untracked or edited ones;
- lints the repository and every package input (`release\lint.py`, also the pre-commit hook; binaries are scanned
  in ASCII and UTF-16), rebuilds the app (`installer\build.cmd`);
- writes `dist\pikes-peak-VERSION.zip` (`source\` without `legacy\` and without the old `Patch-ResetLines.ps1`,
  `plugin\xinput9_1_0.dll`, `pikes_plugin.ini` from `release\pikes_plugin.default.ini`, `README.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`) and `dist\PikesPeakInstaller.exe`, and updates
  `manifest.json`. Any refusal writes nothing to `dist\` or the manifest.

Upload both files to the GitHub release `vVERSION` first, push `manifest.json` last. make_release prints the steps
with the exact `gh release create vVERSION ...` command: copy it rather than typing the tag (1.2.0 was first tagged
`v.1.2.0`, and every install and update failed with 404 until the tag was renamed). Then
`python release\check_release.py` downloads the app and the package from the manifest's URLs and compares their
SHA-256; it refuses URLs on another tag or on `/releases/latest/`. The manifest keeps per-tag URLs on purpose: a
`latest` URL would switch to the new files as soon as the release is published, so the old manifest's hashes would
fail until the new one is pushed. `.githooks\pre-push` runs the same check on any push to `main` that changes
`manifest.json`, with the Python from `PIKES_PY` or `.githooks\python.local` like the pre-commit hook.

**The installer's window (WPF).** `installer\src\Ui\`: `Theme.xaml` (palette and control styles), `MainWindow.xaml`
(layout B of `docs\superpowers\specs\2026-12-04-installer-window-design.md`), `Dialog.xaml`; all three are embedded
by `installer\build.cmd` (`/resource:`) and parsed at start-up by `XamlAssets` (csc has no XAML build task, so there
is no `x:Class`; window XAML refers to the theme only through `DynamicResource`). What each screen shows is decided by
`Core\ViewState.cs` and the build progress by `Core\ProgressEstimate.cs`, both tested; `Ui\MainWindow.cs` only
applies them and runs the Core flows.

**One stage at a time (development).** `rebuild_pikes.py` rebuilds the location archive from a saved stage
(verified 2026-11-21: reproduces objects20 byte for byte in about 4 minutes; since 2026-11-22 it also adds the three
borrowed lighting files, which gave objects21). Use a new folder name (objects22, ...) for the next build:

```
python source\rebuild_pikes.py objects21                      (from pikes\trees: roadside objects only)
python source\rebuild_pikes.py objects21 --from resets        (trees, forest map, roadside)
python source\rebuild_pikes.py objects21 --from base          (everything after the base conversion)
python source\rebuild_pikes.py objects21 --install            (also installs and updates hashes.json)
```

Python: the development runtime `%USERPROFILE%\.cache\codex-runtimes\...\python\python.exe` (3.12 with numpy 2.3.5,
Pillow 13.0.0, cryptography 50.0.2; no scipy), or any Python 3.12 with the versions in `release\runtime.json`. The game must be closed to install (the archive is locked while it runs).

| Stage | Folder | Scripts | Adds |
|---|---|---|---|
| base | `pikes\base` | `build_base.py`: `convert.py`, `pack.py`, `build_pikes_location.py` (top-level `source\`; `source\build\` is an older copy) | DR1 terrain, roads, collision, splits, DR1 tree placements, menus/catalogue wiring |
| grass + crowds | `pikes\grasscrowd` | `build_grass_grs.py`, `build_heightfield.py`, `build_crowds.py` | DR1 grass (Argentina grass), heightfield, DR1 crowds |
| walls | `pikes\resets` | `build_resets.py` (DRES removed), `widen_rest.py` (REST widened) | reset walls |
| trees | `pikes\trees` | `build_trees.py`, `build_forestmap.py` | tree models, real far trees, collision, forest map |
| objects | `pikes\objectsN` | `build_roadside.py`, `check_objects.py` | roadside, event, building, rock objects |

- **`pikes\base`:** `build_base.py` rebuilds it byte for byte from stock game files (SHA-256 `FE8D0BA1...FC93`,
  checked by `tests\test_build_base.py`); its `cache\` comes from `extract_inputs.py cache/`. Later stages are still
  the place for changes.
- Archive writing: `build_pikes_variant.py SRC OUT path=file ... +newpath=file` copies an archive with files
  replaced (`+` adds a file the source lacks) and reads every file back. **Never rename an archive file:** it
  names itself inside and a renamed archive fails to mount (game fatal 0x140816b10(6)). Always write
  `pikes\<folder>\usa__pikes_peak.nefs`.

## 4. What each stage does, and where to tune it

**Grass** (`build_grass_grs.py`). DR1 grass areas converted to DR2 `grass.grs` v15, drawn with Argentina's
grass models (type map `0,7,4,8,2,1,9,3`). Keep DR1's block order and count: DR1's `track.vis` switches grass
blocks on by index.

**Crowds** (`build_crowds.py`). DR1 spots and spectators in DR2 `crowd_standing2.bin` (DR1 names mapped to DR2
crowd types). Keep DR1's line order and count (track.vis indexes them); head count must equal the people count.

**Reset walls** (`build_resets.py`, `widen_rest.py`). DR1's DRES wall fired instantly in DR2 and is removed; REST
is moved outward (tree belt, at least `MIN_PAST_EDGE` = 10 m past the road edge, hairpin-safe). CRES (crowd
reset) is kept. Sector 1 was widened earlier by `widen.py` in the base stage.

**Trees** (`build_trees.py`). Every DR1 tree keeps its spot, rotation, height and visibility index.
- Models: DR1 firs and pines = New England's firs (base build pools `TREE_POOLS` in `convert.py`); DR1 aspens of
  6 m and up (`ASPEN_MIN_H`) = Scotland's `douglas_fir_03_a/b/c` (replacing New England's orange birches);
  DR1 dead snags (`pke_fir_large_01_e/h/i`) = Greece's `gre_lightning_tree_01..05`; bushes = New England's.
  Pools: `POOLS`. Scotland's firs and Scots pines were tried for the firs/pines and rejected ("did not feel right").
- DR1's far forest (411 baked 500 m tiles of camera-facing cards, a clump card showing 6-8 firs) becomes real
  New England firs as stock "far" trees (flag 1): a clump card = 4 firs within `CLUMP4_RANGE` (100 m) of the
  road, 3 within `CLUMP3_RANGE` (300 m), 2 beyond; single cards 1; none within `TREE_CLEAR` (8 m) of the road
  centre; only in the `MAX_FAR_CELLS` (200) 300 m cells nearest the road (see limits, section 6). Firs within
  `TWIN_RANGE` (45 m) get collision entities written into `objects.ens`.
- About 96-98k trees on the main stages (stock Spain: 104k).
- `USE_TILES` (off): the earlier attempt drawing DR1's cards as New England-style distance tiles (objects17/18).
  They never showed on the hills; replaced by the forest map.

**Forest map** (`build_forestmap.py`). The distant forest, painted the way DR2 paints its most forested stages
(Scotland 03/04, Wales 02): a `TREE` map in `landscape.heightfield` plus a sheet of distant-tree sprites.
- Sheet and sprite types (`TTYP`) are Scotland 03's, copied unchanged with its `distance_trees.pssg`; the map uses
  group 1 (`GROUP`), dense fir stands (8-12 firs, 25 m).
- Density per 20.5 m cell from DR1's cards (clump = 7 firs) and roadside trees, smoothed; DR1's median forest maps
  to `FULL` = 160 (Scotland's typical value), capped at `MAX_DENSITY` 220; below `MIN_TREES_PER_KM2` stays bare.
- An empty `CORRIDOR` (80 m) along every road, as on stock stages. 15% of the 21 x 21 km map is painted.
- Picture of the result: `work\forest\forestmap.png`.

**Objects** (`build_roadside.py`). Every DR1 object with a DR2 analogue is placed at DR1's spot, id and tag.
- `target()` holds the roadside mappings; `EVENT` (a table of regex -> source, DR2 template, options) holds event
  dressing, buildings, the chain-link fence and the helicopter. Options: `yaw` (degrees), `fit` (1 = scale to
  DR1's width, `"y"` = to its height), `model` (DR2 object with no template, ornament only).
- `SOURCES`: stock locations templates and models come from (ne New England, es Spain, ca Trois-Rivieres,
  ar Argentina, pl Poland, hl Hell, au Australia, fr France, d1 DR1 itself for the hay bale only).
- Event objects keep DR1's own kind: DR1 static (with an ornament) -> static entity + ornament in DR1's slot;
  DR1 dynamic -> dynamic entity; DR1 ornament-only -> ornament only.
- Guard rails keep DR1's chain links (`ARMCO_LINK`); orange netting is Argentina's cloth pool (`POLE_CLOTH`)
  strung between DR1's post pairs.
- DR1's 38 backdrop rock clusters (6,263 boulders) are each one model built from DR2 boulders (Argentina
  `rock_01..16`, Spain `spn_rock_*`) at DR1's boulder centres and sizes (`build_clusters`, boulders read by
  `dr1_rocks.py`), in DR1's ornament slot.
- Draw distances: every stand-in is drawn at least as far as DR1 drew what it replaces (`ornament_attributes.xml`
  `lod_distance_02`, `raise_lod`).
- DR1 ornaments with no analogue stay as hidden placeholders (`HIDDEN`, a tiny rock 90 m underground) so DR1's
  slot order holds. Current list: section 9.
- `check_objects.py` must print OK: references, ids, ornament models, texture presence, pool sizes.

## 5. DR1 -> DR2 analogues (current)

| DR1 | DR2 stand-in |
|---|---|
| Guard rail `pke_armco_*` | Spain W-beam `core_barr_armco_e_main(_half)` |
| Rocks `pke_*_rock_*` | Spain `spn_rock_a..e`, scaled to DR1 size |
| Signs, cones, high fence | New England's |
| Hay bale | DR1's own (the one exception) |
| Orange netting | Argentina `pole_mesh` + netting cloth |
| Start-area chain-link fence (41 panels, 3 posts) | France `fra_fence_wire_a` (widened), Trois-Rivieres `core_metal_fence_b_pole` |
| Parked cars, vans, pickups, campers, RVs | Spain/New England/Poland/Argentina same-name assets (sizes within cm) |
| Police car, ambulance, cherry picker, food trailer | New England / Hell / Poland |
| Gazebos, umbrellas, parasols, portaloos, benches, chairs | Argentina / Spain / Trois-Rivieres / Poland |
| Banner scaffolding, blades, flags, start gear | Trois-Rivieres / Argentina / New England (US flag) / Spain / Poland |
| Start-line arch `pke_startline_a` | Hell `hel_start_gantry` (20 m wide; DR1 13.5 m) |
| Start-line boards, fence drapes | Argentina banner cloth, scaled to DR1 width |
| Glen Cove inn / toll / shack, toilets, gate | New England `homestead_old_b` / `cabin_small_b` / `cabin_wood_a` / `cabin_small_b` / `gate_large_b` |
| Summit house / huts / ruin | Australia `aus_house_brick_b` / `aus_metalbarn_a,b`; Spain `spn_concrete_shed` |
| TV helicopters | DR2 `cal_helicopter_01_a` (same asset, model only) |
| Backdrop rock clusters | composites of DR2 boulders |
| Trees and far forest | section 4 |

Texture contact sheets used for these choices: `work\objects\preview\*.png`.

## 6. Engine facts and limits

Each of these cost a crash or an invisible object. Addresses are `dirtrally2.exe` (SHA-256 c119f509...3442).

**Archives**
- NeFS headers of many stock locations (Scotland, Wales, Greece, Finland, ...) are wrapped: RSA (e = 65537,
  modulus 128 bytes little-endian at exe file offset 18817416), then AES-256-ECB with the key the intro holds.
  `nefs_read.py` unwraps them.
- Patch archives can shadow location files: `game_2_1.dat` holds its own New England `resetlines.cqtc` and more.
  Check the inventories in `_graphics_hints_work\nefs-tools` before assuming which file loads.

**Models and objects**
- A model file must never contain a childless `ROOTNODE`: creating any dynamic entity walks all roots
  (exe+0x140be9a20) and crashes at exe+0xbe9b60. convert.py's emptied New England shells are removed.
- An ornament draws the model named `<ornament filename> Root` (not its template). Copied models must keep that
  root name, so empty shells are removed **before** merging (objects9 lost static cars this way).
- Static objects are drawn only through ornaments that DR1's `track.vis` knows (DR1's slot order). An object DR1
  did not draw as an ornament must be a dynamic entity in DR2, or it is never drawn.
- Every dynamic entity needs its own `instanceID`.
- Generated ids (`initial!41`, `default!N`) differ between stage files: templates always merge as "foreign"
  (renamed `~src`), model renames are kept per source location.
- Stale New England templates with the same name as a merged one are dropped first (`drop_templates`).
- `*_references.xml` (trees and ornaments) must be sorted by `reference_id`: the game binary-searches them
  (trees.bin reader FUN_140aa9df0). Appended entries were never drawn (objects12). `objmerge.sort_references`.
- `max_instances` in references = the sum over the location's routes (stock rule).

**Trees** (`trees.bin`, 96-byte records)
- Record: ref_id, field4 (visibility index), 3x3 matrix, position, colour, 1.0, flag @64, 0, unique id @72, 0,
  flag @80, f, f, int. Flag 0 = near tree (field4 indexes track.vis category 3); flag 1 = far tree (field4
  continues after the flag-0 range, header +56 = flag-1 count).
- Unique tree id must be < 2^19 (524,288): FUN_140a783d0 packs `id << 12` into a signed handle and the reader
  skips negative handles (objects14's far trees, ids from 1,000,000, never drew).
- Far trees are batched per zone: FUN_140a9d390 gives each 300 m cell of a 64 x 64 grid (origin = header bbox min
  x/z at +16/+24) a zone from a **byte** counter; the 256th cell gets -1 and FUN_140a804d0 ("Batched_TreeBuffer")
  writes outside its table: crash at exe+0xa8078b (objects13, 1,011 cells). Stock uses 70-146 cells.
- Tree collision = a `TEMPLATEBASICENTITYINSTANCE` twin in `objects.ens`, same transform, `instance_tag` = tree id.
- Draw distance per model: `tree_attributes.xml` (`lod_distance_00/01`).

**Distant forest** (`landscape.heightfield`, loader FUN_1406b1fd0): `LAND` u32 1, u32 12, then chunks (tag, u32 12,
u32 size, payload): `HMAP` (u32 2, W, H, extent X/Z as u32, f32 -centreX, 0, -centreZ, W*H float16, row 0 = north,
column 0 = west), `ZONE`, `TTYP` (64 types x 6 f32 width/height/uv in 8 groups of 8, a 0x360 block, names, sheet
texture id), `TREE` (u32 1, 1, 1024, 1024, then (group, density) byte pairs, x-major:
index = xcell * 1024 + (1023 - zcell)). The sheet comes from the location's `distance_trees.pssg` (loaded by name).
Verified on Scotland 03: all its real trees lie in the map's empty corridor. `tools\heightfield_info.py` decodes it.

**Other formats** (details in the scripts' docstrings): `grass.grs` (DR1 v7 -> DR2 v15),
`crowd_standing2.bin`, `resetlines.cqtc` v3 (tags REST/DRES/CRES/SCRS), `ornaments.bin` (DR2 212-byte records:
reference_id, ornament id, matrix, w17 flag, w20 instance tag), DR1 `ornaments.bin` (120-byte records), cloth
(`TEMPLATECLOTHINSTANCE` between two posts).

**Crash handling.** CrashRpt keeps `crashdump.dmp` under
`%LOCALAPPDATA%\CrashRpt\UnsentCrashReports\DiRT Rally 2.0_<version>\<guid>\` only while its window is open: copy
it, close without sending, then `python source\tools\minidump.py crashdump.dmp`. A write of 0xDEADDEAD at
0x140816b13 is the game's deliberate fatal FUN_140816b10(code): read the caller from the stack. Decompile with
REA/Ghidra on `dirtrally2.exe`.

## 7. Diagnostics

| Tool | Use |
|---|---|
| `source\check_objects.py` | after build_roadside: references, ids, ornament models, textures, pools (must print OK) |
| `source\check_trees.py`, `check_rest.py` | base-stage checks (they import `convert.py`, which needs the missing `cache\`) |
| `source\tools\minidump.py` | crash dump: exception, registers, exe return addresses |
| `source\tools\heightfield_info.py` | heightfield chunks, sprite types, forest map picture (Pikes or any stock location) |
| `source\tools\model_sheet.py` | contact sheet of a model's textures (DR1, Pikes, any stock location) |
| `source\tools\tree_density.py` | real-tree density by distance from the road: Pikes vs DR1 vs stock |
| `plugin.log`, `pikes_plugin.ini` | mounts, Pikes setup, RaceNet host/path; `[diag] vfs=1` logs file paths |
| `work\*\report.json` | per-stage build reports (counts, mappings, sizes, pools) |

Tree density baseline (Sector 1, real trees per km2; the forest map paints beyond):

| Band (m) | 0-15 | 15-30 | 30-60 | 60-100 | 100-200 | 200-400 | 400-800 | 0.8-1.5k | 1.5-3k |
|---|---|---|---|---|---|---|---|---|---|
| DR1 (clump card = 7) | 12k | 32k | 19k | 20k | 19k | 16k | 14k | 14k | 12k |
| objects20 | 12k | 32k | 16k | 12k | 8k | 6k | 4k | 2.6k | 0 |
| Scotland 03 | 45k | 26k | 15k | 11k | 3.4k | 0.2k | 0 | 0 | 0 |

## 8. Build history

| Build | Change | Result in game |
|---|---|---|
| base / resets | conversion; grass, crowds, walls | confirmed |
| objects7 | roadside objects without netting | |
| objects8 | + orange netting | confirmed |
| objects9 | + event dressing | static parked cars etc. invisible (root names) |
| objects10 | + buildings, helicopters; root-name fix | |
| objects11 | DR1 draw distances (rock pop-in) | confirmed |
| objects12 | Scotland firs/pines, far trees, rock clusters | new trees invisible (unsorted references) |
| objects13 | references sorted | crash: 1,011 far-tree cells |
| objects14 | far trees in 200 cells | far trees invisible (ids above 2^19) |
| objects15 | far-tree ids fixed | trees show |
| objects16 | New England firs back, aspens = Scotland firs | |
| objects17 | distance-tile sprites | sprites not seen on hills |
| objects18 | roadside cards as trees, sprite probe | better, still thin |
| objects19 | heightfield forest map, denser clumps, no tiles | confirmed |
| objects20 | DR1 chain-link start fence | confirmed |
| objects21 | + borrowed lighting (sunset dry, dusk wet, night wet) for the conditions selectors | confirmed, official |

Each `pikes\objectsN` is about 2.5-2.9 GB. On 2026-11-21 objects7-18 and on 2026-11-22 objects19 and objects20 were
sent to the Recycle Bin; `pikes\` now keeps the stage archives `base`, `resets`, `trees` and the current build
`objects21`. The table above
records what the removed builds contained; `rebuild_pikes.py` recreates the current build.

## 9. Backlog and leads

- **Hidden DR1 props** (Glen Cove, Full Course and Sector 3): orange marker poles `pke_orange_pole_01` (4),
  litter bins `pke_litter_a` (3; candidate Montalegre `mnt_concretebin_01_a`, 0.6 x 0.8 m), antenna pole
  `core_event_ant_pole_a` (1), furniture `core_event_furniture_c` (3, 2.4 x 2.5 x 2.1 m, unidentified), sign
  `pke_sign_road_e!0` (1). Add an `EVENT` row each.
- **Untested in game:** widened REST walls on the Full Course and Sectors 2-3; New England's high fence; whether
  Restart from the pause menu keeps the chosen conditions.
- **Conditions tuning:** a borrowed lighting file that looks off gets overrides in `build_lighting.py` (today only
  `skyRotationAngle`), then a rebuild into a new `objectsN`. Rain falling, snow and fog are not offered.
- **Size compromises:** Glen Cove inn (DR2 homestead 10 x 21 m vs DR1 25 x 25 m), summit ruin (Spain shed 11 m vs
  DR1 38 m), start arch (20 m vs 13.5 m).
- **Forest tuning:** forest map `FULL` / `MAX_DENSITY` / `CORRIDOR`; mid-distance real-tree density is still
  below DR1 (table above), raise `CLUMP*` within the 255-cell and 2^19-id limits.
- **Distance tiles question (open):** sprite tiles drawn through DR1's tile slots never showed on the hills. The
  probe (objects18: a tile drawn through a roadside tree's slot at the Sector 1 start) was not confirmed either
  way; if tiles do render there, DR1's track.vis hides its own tile slots. Not needed while the forest map works.
- **Camera and reset tuning**, **night** (light placement was emptied in the base build; DR1 lights not ported),
  **performance** (tree and object counts are at stock maxima), **the sidebar picture following the Time of day
  and Conditions selectors** (pikes_frontend.nefs already holds sunset / wet / heavy rain pictures).

## 10. The Hill Climb patch beyond this stage

Not finished. Known so far: Pikes Peak is reachable from Freeplay (the former RaceNet Clubs tile) and runs as an
offline Time Trial with uploads blocked. DR1's hill-climb cars (405, 20p, 208, aqp) do not exist in DR2. Where the
pieces live: plugin `plugin_src\pikes_plugin.c` (menu hand-over, mounts, Time Trial setup, upload block, all
classes, stage conditions); borrowed lighting `build_lighting.py`;
menu files and their decoded XML `menu\` (`build_menu.py`); catalogue `build_catalogue.py`; frontend pictures
and loading screens `build_frontend_assets.py` (packed into `pikes_frontend.nefs` by `build_data_archive.py`),
`art_dr1\`, `art_dr2\`.
