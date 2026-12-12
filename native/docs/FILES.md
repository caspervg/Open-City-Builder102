# Where Open City Builder keeps its files

The game's own files stay where they were installed and are only read. Everything Open City Builder writes is listed
here, per operating system. When you report a problem, the crash report and the configuration log are the two files to
attach.

## Linux (including the AppImage and the Steam Deck)

| What | Where |
| --- | --- |
| Saved regions and cities, preferences | `~/.local/share/open-city-builder/SimCity 4/` (`$XDG_DATA_HOME` if set) |
| Configuration log (hardware, the rules applied, options) | `~/.local/share/open-city-builder/SimCity 4/<computer name>-config-log.txt` |
| Crash reports (the last 10) | `~/.local/state/open-city-builder/crash-<time>-<pid>.log` (`$XDG_STATE_HOME` if set) |
| The launcher's choice of game folder | `~/.config/open-city-builder/launcher.json` (`$XDG_CONFIG_HOME` if set) |

A crash report lists the fault, a backtrace and the last actions before the crash. The full core dump, if your system
keeps them, is available through `coredumpctl`.

## Windows (build in progress)

| What | Where |
| --- | --- |
| Saved regions and cities, preferences | `Documents\SimCity 4\` (the same folder the original uses) |
| Configuration log | `Documents\SimCity 4\<computer name>-config-log.txt` |
| Crash reports (the last 10) and minidumps | `%LOCALAPPDATA%\Open City Builder\crashes\` |
| The launcher's choice of game folder | `%APPDATA%\Open City Builder\launcher.json` |

## macOS (build in progress)

| What | Where |
| --- | --- |
| Saved regions and cities, preferences | `~/Library/Application Support/Open City Builder/SimCity 4/` |
| Configuration log | in the same folder, `<computer name>-config-log.txt` |
| Crash reports | `~/Library/Logs/Open City Builder/` |
| The launcher's choice of game folder | `~/Library/Application Support/Open City Builder/launcher.json` |

## Changing the game folder

Start the launcher with `open-city-builder --choose-game`, or use **Choose Game Folder** in the desktop menu entry's
actions. The launcher then lists the copies it finds and lets you pick another folder.
