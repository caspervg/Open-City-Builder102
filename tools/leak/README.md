# Leak tools

Everything here runs the game in the test sandbox (`scratch/s19/run-linux.sh`). The LeakSanitizer tools need the
AddressSanitizer build: `native/scripts/build_linux_game.sh debug` makes `native/build/sc4_game_linux_debug`.

## Is anything left behind when a city closes?

- `trips.sh` opens a city and goes back to the region several times and counts the live objects after every trip
  (`judge.py` gives the verdict). It answers "does a city's object outlive the city".
- `lsan_pair.sh TAG` runs LeakSanitizer after one city cycle and after three, and `lsan_diff.py` lists the allocation sites
  whose leaks grow with the number of cities: the per-city leaks.

## What leaks at exit?

The AddressSanitizer build checks for leaks at the end of `main`, after the framework has shut every service down but
before the C++ static destructors run (`LeakCheckAtExit` in `native/src/app/linux/game_main_linux.cpp`). The game's
process-lifetime registries are still reachable then, so a report lists only memory nothing points to.

- `lsan_sites.py REPORT [N]` lists a report's direct leaks, largest first, with the first N frames in the project.
- `lsan_check.py SUPP REPORT...` judges reports against `native/scripts/lsan_game.supp`; with `--plant` it checks the
  seeing control instead (`SC4_LSAN_PLANT=1` makes the game leak one block from `LeakCheckPlant` just before the check).
  The leak kit (`scratch/s95/s95kits.sh`, verdict `s95_lsan`) runs both.

## Who holds the reference that was never given back?

Most leaks in this code base are reference counts: someone took a reference and never released it. LeakSanitizer only says
where the object was allocated. To name the holder:

1. Give the class's `AddRef` / `Release` a trace with `OCB_REFTRACE` (or `OCB_REFTRACE_AFTER` when the count comes from a
   base class), see `native/src/platform/RefTrace.h`. `cSCResExemplar`, `cGZFont` and `cSC4RegionalCity` already have one.
   It costs one cached flag when `SC4_REFTRACE` is not set.
2. `owners.sh TAG CLASS` rebuilds nothing. It runs the debug build once with ASLR off, takes the exact addresses LeakSanitizer
   reports, and charges every +1 / -1 on those objects to the function that made it. A function with a positive total
   took more references than it returned. That is the bug, or the caller of the bug.
3. `ref_history.py LOG OBJECT` prints one object's whole AddRef / Release history, symbolized, when the totals are not
   enough.

## Patterns found in phase 9.5

- A host that hands out a reference (`GetResource`) to a reader that only copies values: the reader must release it.
- A map from holder to object assigned with `[]`: holding the same object twice overwrites the entry and loses one
  reference. Use a multimap, one entry per acquire.
- A raw pointer assigned to `cRZAutoRefCount` adds a second reference: release the creation reference after the assignment.
- A service the native boot never starts (`Init`) does nothing at `Shutdown`.
- A view object made with `new` (count 1) and added to the renderer (which takes its own) must be released by its maker.
