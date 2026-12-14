# Pikes Peak for DiRT Rally 2.0

Drive **DiRT Rally's Pikes Peak hill climb in DiRT Rally 2.0**, as its own location: the full 19.8 km climb to the
summit plus three sectors, at dawn, day, dusk or night, on a dry or a wet road.

**PikesPeakInstaller.exe** builds Pikes Peak on your PC from **your own copies** of DiRT Rally and DiRT Rally 2.0.
No game files are included in this download or in this repository, and neither game is changed.

<p align="center">
  <img src="docs/images/installer-first-start.png" width="31%" alt="The installer on first start: one orange Install Pikes Peak button">
  <img src="docs/images/installer-building.png" width="31%" alt="Building: the current step, a progress bar and the time left">
  <img src="docs/images/installer-installed.png" width="31%" alt="Installed: the main button is now Play">
</p>

## Quick start

1. **[Download PikesPeakInstaller.exe](../../releases/latest/download/PikesPeakInstaller.exe)** from the
   [latest release](../../releases/latest).
2. Run it. If Windows says **"Windows protected your PC"**, click **More info**, then **Run anyway** (the app is new
   and not code-signed).
3. Click **Install Pikes Peak** and wait 10–30 minutes. Keep DiRT Rally 2.0 closed while it builds.
4. Click **▶ Play**. In the game: **Freeplay → PIKES PEAK** (the tile that used to be RaceNet Clubs) → choose a stage,
   time of day and conditions → **Confirm** → choose a car.

That's it. The big orange button is always the next thing to do.

## What you need

| | |
|---|---|
| **DiRT Rally 2.0** | The current Steam version. |
| **DiRT Rally** | Installed through Steam. The build reads Pikes Peak from it; you don't need to play it. You can uninstall it afterwards. |
| **DiRT Rally 2.0 locations** | New England (USA), Argentina, Monaro (Australia), Leczna County (Poland), Ribadelles (Spain), Monte Carlo (Monaco), Argolis (Greece), Perth and Kinross (Scotland), and the rallycross venues Trois-Rivieres (Canada) and Hell (Norway). Pikes Peak borrows stock trees, objects and lighting from them. Some come with DLC; if one is missing, the app tells you which before it builds anything. |
| **Disk space** | About 17 GB free on the DiRT Rally 2.0 drive while it builds; about 3.1 GB stays afterwards. |
| **Time** | About 10 minutes on a fast PC, up to 30 on a slower one. |
| **Windows** | Windows 10 or 11, 64-bit. Nothing else to install: the app fetches the official Python files it needs. |

## What you get

- **Pikes Peak** as its own location: Full Course (19.8 km), Sector 1 (6.7 km), Sector 2 (6.9 km) and Sector 3
  (7.5 km, to the summit).
- **Time of day:** Dawn, Day, Dusk or Night. **Conditions:** clear and dry, or cloudy and wet. **Surface:** tarmac
  or gravel. The screen remembers your last choice.
- **Every car class** in the car select, rally and rallycross.
- **No co-driver:** a hill climb is driven alone, so the co-driver stays quiet on Pikes Peak (and only there).
- DiRT Rally's road, terrain and layout, dressed with stock DiRT Rally 2.0 trees, crowds, buildings and roadside
  objects placed where DiRT Rally had them.

Runs are **offline Time Trials**: Pikes Peak times are never posted to RaceNet. New England and the rest of the game
stay exactly as they were.

**Known limits:** no falling rain, snow or fog; night runs are lit by your headlights only (DiRT Rally's trackside
lights aren't ported); a few small props near Glen Cove have no stand-in yet, and some buildings are smaller than in
DiRT Rally; the stage-select picture doesn't change with the time of day yet.

## Using the app

| Button | What it does |
|---|---|
| **Install Pikes Peak** | Checks your games and free space, downloads the build package and the official Python files (each checked against its SHA-256), builds Pikes Peak and installs it. |
| **Cancel** | Stops the build. Your game stays as it was before. |
| **▶ Play** | Starts DiRT Rally 2.0 through Steam. |
| **Update** | Appears when a new version is out. The new version is built next to the old one and only replaces it after every check passes. |
| **Repair** | Rebuilds the game menus in a few seconds. Use it after a game update or after installing another mod that changes the menus; the app offers it by itself when it notices. |
| **Details** | Your game folders (with **Change** if the app picked the wrong one), the installed version, and the log. |
| **Uninstall** | Removes everything the app installed. DiRT Rally 2.0 is stock again afterwards. Close the game first. |
| **Support zip** | Puts the app's logs into a zip on your Desktop to send if something goes wrong. It holds no game files and no settings; the logs show folder paths, which may include your Windows user name. |

If Windows asks for permission to change files in the game folder, that is the app copying Pikes Peak into place
(Steam games often live under *Program Files*).

## Troubleshooting

- **"Missing game content"** — install the DiRT Rally 2.0 locations the message names (Steam → DiRT Rally 2.0 →
  DLC), then press **Check again**.
- **"Couldn't reach GitHub"** — Install, Update and Repair need the internet; Play and Uninstall still work.
- **"DiRT Rally was not found"** — install DiRT Rally through Steam, or use **Details → Change** to point at its
  folder.
- **"Close DiRT Rally 2.0 to finish"** — the game is running; close it and the install finishes by itself.
- **"…xinput9_1_0.dll belongs to another mod"** — Pikes Peak needs that file name for its plugin. Remove the other
  mod first.
- **Antivirus warning** — the plugin is a file named `xinput9_1_0.dll`, which the game loads from its own folder.
  Some antivirus programs are wary of a downloaded app that puts a file with that name into a game folder. The
  plugin's full source is in this repository ([`plugin_src/pikes_plugin.c`](plugin_src/pikes_plugin.c)).
- **Anything else** — click **Support zip** and send the zip to whoever shared the link with you, or open an issue.

## Please don't share the built folder

The app builds into `<DiRT Rally 2.0 folder>\_pikes_peak_poc\`. That folder contains material from both games, so
**never share or upload it**. Share the link to this page or to the
[latest release](../../releases/latest) instead: everyone builds their own copy from their own games.

## Privacy

The app sends nothing anywhere. It only downloads its own files from GitHub and the official Python files from
python.org and files.pythonhosted.org. The plugin logs only to `_pikes_peak_poc\plugin.log`, and for web requests it
records just the host and path.

## For developers

The build scripts, the plugin source and the installer source are all here. See
[DEVELOPMENT.md](DEVELOPMENT.md) for the build chain, the formats and the release process.

## Credits and licence

DiRT Rally and DiRT Rally 2.0 are games by Codemasters. This is an unofficial fan project, not made, approved or
supported by Codemasters or Electronic Arts.

The code in this repository is under the [MIT licence](LICENSE). Third-party notices:
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
