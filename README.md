# Gladius

**This is not my original work.** The Gladius is my modified copy of Bronze Age Pro, a Barotrauma submarine by
[Doge the biologist](https://steamcommunity.com/profiles/76561198216900915), published in
[Bronze Age](https://steamcommunity.com/sharedfiles/filedetails/?id=2690899170) on the Steam Workshop. All original
art and design are theirs; removed on request.

This repo holds my copy, brought up to date for the current game. It isn't published on the Workshop.

A tier 3 attack submarine for 3 to 6 crew, priced at 25,000 marks, brought up to date for Barotrauma 1.15.38.1 with its gun power, ballast and wiring fixed. It carries the original's docked Sentry Drone.

<!-- screenshot: docs/images/gladius.png (in-game, added later) -->

## Get it

Not on the Workshop yet. To install from this repo, copy `Gladius/` into `Barotrauma/LocalMods/` and enable it together with
[Exosuit Platform - H&H Updated](https://steamcommunity.com/sharedfiles/filedetails/?id=3854510115), which supplies
the exosuit locker in the engine room.

- Barotrauma 1.15.38.1.
- Exosuit Platform - H&H Updated (required; the sub lists it as a required mod).

## What it does

- **Guns run properly:** the gun supercapacitors recharge, and the power relay and batteries are raised so the engine and the guns can run at once in short bursts from stored charge. Sustained supply is still limited by the reactor.
- **Door sensors** ignore dead bodies.
- **Ballast pipe valve:** a valve in the ballast tank, linked with the ballast pump, closes off the pump.
- **Two labelled circuit boxes** in the reactor room hold the battery charge-rate logic and the ballast control logic, within reach from the floor, wired exactly as before.
- **Cleaner wiring:** 19 wires that cut diagonally across rooms now follow the sub's wire channels, with no connection changes.

The full list is in [docs/development.md](docs/development.md) and [CHANGELOG.md](CHANGELOG.md).

## Testing status

- Played in game in singleplayer.
- The build and tools have offline tests (`tests/`, run with pytest).
- Multiplayer has not been tested.

## Credits

See [CREDITS.md](CREDITS.md).

## For developers

The submarine is rebuilt by script from the unmodified upstream sub in `base/`. The change list, tool notes and test requirements (Python 3.12, a local Barotrauma install) are in [docs/development.md](docs/development.md).

```
python -I tools/build.py
python -I tools/check.py Gladius/Gladius.sub
python -I -m pytest tests -q
```

## Licence

The MIT licence covers the scripts in `tools/` and their tests in `tests/` only. It doesn't cover the submarine,
which stays the work of its original author and uses the game's art. See `CREDITS.md`.
