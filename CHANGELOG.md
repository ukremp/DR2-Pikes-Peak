# Changes

## 1.2.0 (2026-12-15)

- **Gravel or tarmac.** The Pikes stage select has a new **Surface** row next to Time of day and Conditions.
  Gravel runs get a gravel road (no painted lines or asphalt kerbs), gravel grip, sound and dust, gentle dips and
  bumps, and gravel tyres. Tarmac is the stage you know. The screen remembers your choice.
- **Less water on wet roads.** In the wet, water now gathers in dips and ruts instead of turning the whole road
  into a mirror, on tarmac and gravel alike.
- **Installer 1.1.0** installs the new gravel files. It updates itself when you open it.
- Known issue: best times and ghosts are not saved on gravel yet.
- To keep every run on tarmac, set `gravel=0` under `[pikes]` in `pikes_plugin.ini`.

## 1.1.0 (2026-12-12)

- **No co-driver on Pikes Peak.** A hill climb is driven alone, so the co-driver no longer reads pace notes or
  talks during Pikes Peak runs, replays included. Every other stage and mode keeps the co-driver as before.
- To bring the co-driver back on Pikes Peak, set `codriver=1` under `[pikes]` in `pikes_plugin.ini`.

## 1.0.0 (2026-12-04)

- First release: Pikes Peak as its own location in DiRT Rally 2.0, built on your own PC from your own copies of
  both games.
