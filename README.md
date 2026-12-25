# opencreator-fs
Utilities and Scripts for OpenCreator CFW, also including filesystem changes

## What's this repo for?
File system injection such as putting stuff in printer-data (like config files and such)<br>
Helper scripts for installation of OCR CFW (such as moving around gcodes and stuff)<br>
Detecting mods and dealing with them<br>
Anything else important to the installation of CFW onto the Creator5/5Pro

You probably shouldn't git clone it directly on the printer, as it will be downloaded from releases / mirrors.

## Config updates

`opencreator_updater.py` (run by `99-opencreator-updater.sh`) merges config
template updates into the live config after an OpenCreator update in Fluidd,
keeping your edits and the printer's `SAVE_CONFIG` calibration, and keeps
OpenCreator's own startup files current. Tunnel SBCs run the same file. A
conflict never touches the live config: the merge attempt goes beside it as
`<file>.conflict`. USB reinstalls keep existing configs; the updater reconciles
them. Updated startup scripts take effect after a printer reboot. Details:
[config-docs/UPDATER.md](config-docs/UPDATER.md).

## Releases

Every push to `main` gets one GitHub release and tag, numbered `0.2.x` in order
(`0.2.0`, `0.2.1`, ...), however many commits it has. Its notes list every
change since the last `0.1.x`, newest release first, each under its version (commits
oldest first; a merge counts as one), without the `-nover` and `--urgent` markers.
Other branches get no releases, and neither does a push whose newest commit has
`-nover` (or `--nover`) in its message (as its own word, e.g. `fix typo -nover`); its commits
are listed in the next release instead. `.github/workflows/release.yml` runs
`.github/scripts/release-per-push.sh` for this.
