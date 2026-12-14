# Changelog

All changes to the Gladius are applied by script: `python -I tools/build.py` rebuilds `Gladius/Gladius.sub` from the
unmodified copy in `base/Gladius 1.0.2.sub`.

## Unreleased

### Fixed
- **Exosuit mod requirement (`tools/fixes/mod_requirement.py`):** The engine room's exosuit locker comes from the
  Workshop mod *Exosuit Platform - H&H Updated* (3854510115), but the sub didn't say so. Its required content packages
  are now `Vanilla, Exosuit Platform - H&H Updated`, so the game flags the sub when that mod isn't enabled.
  `filelist.xml` now gives game version `1.15.38.1` and mod version `1.1.0`.
- **Gun power (`tools/fixes/gun_power.py`):**
  - The three gun supercapacitors (`592,-12`, `672,-12`, `752,-12`) had their recharge speed set to `0`, so they
    stayed empty until someone turned them up. They now recharge at `1000` kW, their maximum.
  - The relay that feeds them and the two shuttle batteries (`-351,375`) let at most `1000` kW through, which
    throttled the guns. It now passes up to `3100` kW. A relay's limit only caps what it passes on; it doesn't break.
  - All ship power runs from the reactor through the three main batteries (`-301,45`, `-301,109`, `-301,-19`), so
    their output limit of 3 x `1300` kW capped the whole sub, with a `2400` kW engine on it. Each now outputs up to
    `2300` kW (`6900` kW in all), enough for the engine, the bridge and oxygen (about `900` kW) and the guns
    (`3100` kW) at once. That is a short-burst limit drawn from the batteries' stored charge: sustained supply is still
    capped by the reactor's `4000` kW and the batteries' recharge of 3 x `1300` kW, both unchanged.
- **Door sensors (`tools/fixes/door_sensors.py`):** The seven motion detectors that open the doors now ignore dead
  bodies, so a corpse no longer holds a door open.
- **Ballast pipe valve (`tools/fixes/pipe_valves.py`):** Added a pipe valve in the ballast tank under the ballast
  hatch (`-415,-160`), copied from the game's own valve. It is linked both ways with the ballast pump (`-567,-232`),
  as vanilla subs link a valve to a pump, so closing the valve closes off the ballast pump. The two unwired
  decorative pumps are untouched.

### Changed
- Added the build, checker, change-graph and test scripts under `tools/` and `tests/`. The checker also checks the
  docked Sentry Drone, which the build leaves byte for byte as it was.
