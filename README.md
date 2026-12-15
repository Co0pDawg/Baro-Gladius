# Baro-Gladius

This build has passed the file checks below but has not yet been play-tested in game.

**This is not my original work.** The Gladius is my modified copy of Bronze Age Pro, a Barotrauma submarine by
[Doge the biologist](https://steamcommunity.com/profiles/76561198216900915), published in
[Bronze Age](https://steamcommunity.com/sharedfiles/filedetails/?id=2690899170) on the Steam Workshop. All original
art and design are theirs; removed on request.

This repo holds my copy, brought up to date for the current game. It isn't published on the Workshop.

## Install

Copy `Gladius/` into `Barotrauma/LocalMods/` and enable it together with
[Exosuit Platform - H&H Updated](https://steamcommunity.com/sharedfiles/filedetails/?id=3854510115), which supplies
the exosuit locker in the engine room.

## Changes

See [CHANGELOG.md](CHANGELOG.md) for the details:

- **Exosuit mod requirement:** The sub now lists *Exosuit Platform - H&H Updated* as a required mod, since the
  exosuit locker comes from it.
- **Gun power:** The gun supercapacitors recharge, the relay feeding them passes up to 3100 kW, and the three main
  batteries each output up to 2300 kW, so the engine and the guns can run at once in short bursts from stored
  charge. Sustained supply is still capped by the reactor's 4000 kW and the batteries' 3 x 1300 kW recharge.
- **Door sensors:** The seven door motion detectors ignore dead bodies.
- **Ballast pipe valve:** A pipe valve in the ballast tank, linked both ways with the ballast pump, that closes off
  the pump.
- **Circuit boxes:** The battery charge-rate logic and the ballast control logic now sit in two unlocked, labelled
  circuit boxes in the reactor room, beside the batteries and within reach from the floor, wired exactly as before.
- **Wire channels:** 19 wires that cut diagonally across rooms now follow the sub's wire channels in right angles,
  with no connection changes.

## Tools

`tools/` holds the Python scripts that build, check and diff the submarine (a `.sub` is gzip-compressed XML), and
`tests/` holds their tests. `python -I tools/build.py` rebuilds `Gladius/Gladius.sub` from `base/Gladius 1.0.2.sub`;
`python -I tools/check.py Gladius/Gladius.sub` checks it; `python -I tools/changegraph.py` lists what changed.

The tools need Python 3.12 and a local Barotrauma install. Set `BAROTRAUMA_DIR` to your game folder (for example
`<Steam library>/steamapps/common/Barotrauma`): the build and the tests need it, because the fixes read the game's
structure prefabs from that folder. Only `tools/check.py` can run without it, from an item prefab cache that
`PREFABS_CACHE` points at (`python -I tools/subnet.py` writes one from the game folder); `tools/changegraph.py` needs
neither. The tests run with pytest (`python -I -m pytest tests -q`); without `BAROTRAUMA_DIR`, the tests that build or
read prefabs are skipped. Neither the build nor the tests need the *Exosuit Platform - H&H Updated* Workshop item: the
checker knows the exosuit locker's package and pins, and the one test that compares the package name with the
installed item is skipped when it isn't installed.

## Licence

The MIT licence covers the scripts in `tools/` and their tests in `tests/` only. It doesn't cover the submarine,
which stays the work of its original author and uses the game's art. See `CREDITS.md`.
