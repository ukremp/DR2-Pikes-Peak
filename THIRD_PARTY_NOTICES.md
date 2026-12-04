# Third-party notices

Our own code (build scripts, plugin, app) is under the MIT licence in `LICENSE`.

## The games

DiRT Rally and DiRT Rally 2.0 are games by Codemasters. This is an unofficial fan project; it is not made,
approved or supported by Codemasters or Electronic Arts.

No game content is included in this repository, in the package or in any release: no game files, nothing made
from them, and no keys. The build reads both games from the player's own Steam installs and writes its output on
the player's PC only. **Both games are needed**: DiRT Rally (Steam app 310560) for Pikes Peak itself, and
DiRT Rally 2.0 (Steam app 690790) to play it in. The built folder must never be shared.

## Included code

| Component | Licence | Where |
|---|---|---|
| Ego Engine Modding (Petar Tasev): readers based on its NeFS and EGO format code | MIT | `source/vendor/` (`ego_formats.py`, `extract_nefs.py`), notice in `source/vendor/LICENSE-EgoEngineModding.txt` |

## Downloaded by the app, not included

The app downloads these from their official sites (python.org, files.pythonhosted.org) and checks each against
the SHA-256 in `manifest.json`. They run the build on the player's PC and are removed by Uninstall. Each keeps its
own licence, shipped inside its download.

| Component | Version | Licence |
|---|---|---|
| Python (embeddable package, Windows x64) | 3.12.10 | Python Software Foundation License (PSF); the components bundled with it keep their own licences |
| numpy | 2.3.5 | BSD-3-Clause; the libraries bundled in its wheel keep their own licences |
| Pillow | 13.0.0 | MIT-CMU (HPND) |
| cryptography | 50.0.2 | Apache-2.0 or BSD-3-Clause, at your choice |
| cffi | 2.1.1 | MIT |
| pycparser | 3.12 | BSD-3-Clause |

The build also calls Windows' own `D3DCompiler_47.dll` from System32; it is part of Windows and is neither
included nor downloaded.

## Tools used to make the release, not included

The plugin is compiled with llvm-mingw (clang); the app with the C# compiler of the .NET Framework that ships
with Windows.
