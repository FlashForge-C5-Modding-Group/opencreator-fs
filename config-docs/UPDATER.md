# OpenCreator Updater

One updater keeps every OpenCreator install's configs current:
`fs/usr/data/opencreator/startup/opencreator_updater.py`. The printer SoC runs it
through `startup/scripts/99-opencreator-updater.sh`. Tunnel SBCs run an identical
copy in opencreator-tunnel's `pi/opencreator-updater/`, through `update.py`. Change
it here and copy it there; opencreator-tunnel's tests fail while the two differ.

## What it does

When a new template comes in (an OpenCreator update in Fluidd or Mainsail), it
merges the template's changes into your live config. It keeps:

- **your own edits**, unless the update changes the same lines;
- **the printer's calibration**: the `SAVE_CONFIG` block (input shaper, PID,
  meshes, skew) is never compared or merged, only carried along;
- **line endings**: a config that picked up Windows (CRLF) line endings still
  merges. It's written back with plain line endings.

| | Printer SoC | Tunnel SBC |
| --- | --- | --- |
| Templates | every `.cfg` under `fs/usr/data/config/`, subfolders included (`AFC/`, `KAMP_LiTE/`), in the opencreator-fs checkout (`/usr/data/opencreator/opencreator-fs`) | every `.cfg` under `pi/config/`, subfolders included, and `pi/config/.fluidd-theme/*` in the opencreator-tunnel checkout |
| Live config | `/usr/data/opencreator/klipper/config` | `~/printer_data/config` (`OC_UPDATER_CONFIG_DIR`) |
| When | Checked every 60 s; what it does with a new commit depends on `updates.conf` (see [Update mode](#update-mode-soc)) | Once, each time Moonraker's update manager pulls opencreator-tunnel |
| Also | Updates OpenCreator's own folders (startup scripts, firmwareExe launcher, Moonraker components, Fluidd layout, plugin manager, nginx snippets), Kalico and the MCU firmware | Pulls Klipper (`OC_UPDATER_KLIPPER_DIR`) |
| Log | `/tmp/opencreator-updater.log` | the service's journal (`journalctl -u opencreator-updater`) |

It doesn't restart Klipper (the automatic restart is commented out for now). After an
update, restart the Klipper service yourself to load the new configs and code.

## Update mode (SoC)

`updates.conf` in the config folder says what happens when Moonraker's update
manager downloads a new opencreator-fs commit (Update in Fluidd or Mainsail only
downloads it into the checkout):

```
mode: auto
```

| Mode | |
| --- | --- |
| `off` | Nothing is installed, and the updater makes no network connections. For printers kept off the internet. `OC_UPDATE` is refused. |
| `manual` | Nothing is installed until you run `OC_UPDATE`. A downloaded commit that isn't installed yet is reported once in the console. |
| `auto` | Each new commit is installed right away. The default, and the behavior before `updates.conf`. |

Installing covers everything below: configs, OpenCreator's own folders,
Kalico and the MCU firmware. No file, or no `mode:` line, counts as `auto`; the
updater writes the file with `mode: auto` when it's missing. A value other than
these three counts as `manual`, so a typo never installs anything. It's read every
minute, so a change takes effect without a reboot.

`OC_UPDATE` (a macro, so a button in Fluidd and Mainsail) runs
`startup/commands/oc-update`, which leaves `/tmp/opencreator-update.request` for
the updater; the updater picks it up within a few seconds and does one full pass.
The updater does the work rather than the macro's shell command, because an MCU
flash restarts Klipper, which would stop a command Klipper started.

- Refused while printing, or while Moonraker can't confirm the printer is idle,
  so an update is never half applied.
- A config conflict is merged again on each `OC_UPDATE` (on its own, a conflicted
  commit is only retried once the configs change), and a step that failed on the
  network is tried again at once, without waiting out its backoff.
- The result is reported in the console: done, or finished with problems (see
  the log).
- `OC_UPDATE FORCE=<commit>[,<commit>...]` (also `COMMITS=...`) forces the config
  files changed by those unapplied checkout commits to take the template instead of
  merging, as with an urgent update: the live file is replaced (its `SAVE_CONFIG`
  block kept) and your copy is saved as `<file>.mine`. Only commits in the unapplied
  history work, already-applied commits are ignored, and a commit needs its parent
  in the checkout.
- `OC_UPDATE FORCE=all` (also `FORCE=defaults`) replaces every live config file with
  its template, even when the template hasn't changed since the last update. Each
  file's `SAVE_CONFIG` block is kept, and the old file is saved as `<file>.mine`.
  The same runs from a shell as
  `opencreator_updater.py soc --once --force-commit <commit|all>` (repeatable), or
  `sh /usr/data/opencreator/startup/commands/oc-update <commit|all>...` to leave a
  request without running Moonraker's updater directly.
- `soc --once` (below) ignores the mode: running it by hand is asking for it.

## How a config is merged

For each template it keeps a copy of the last version it applied, the **base**
(`<config>/.opencreator-updater/base/`). Then:

1. **No live file:** the template is installed as is.
2. **Template unchanged since the base:** nothing to do. Your edits stay.
3. **Live file already matches the new template:** only the base is updated.
4. **Otherwise:** a three-way merge (`git merge-file`) of base, new template and your
   live file. Changes from both sides are kept, and the same change made on both sides
   is no conflict. The live file and its base are replaced together; if the base can't
   be written, the live file goes back to what it was.
5. **Both changed the same lines:** a conflict. The live file is left exactly as it was,
   and the attempted merge, with `<<<<<<<` markers, goes beside it as `<file>.conflict`.
   Resolve it by hand, copy it over, and restart Klipper.
6. **Urgent updates:** when a commit not yet applied has `--urgent` at the end of a line
   of its message (`fix ... --urgent`; with a release, `fix ... -newver --urgent`), a file that would conflict
   (5., or no baseline below) takes the new template instead. A message that only
   mentions the flag mid-line doesn't count. Your copy is saved beside it as
   `<file>.mine`, and your `SAVE_CONFIG` block replaces the template's own. For fixes a
   half-merged config would break, like a macro one file calls and a conflicted file
   defines (`_OC_TOOL_SWAP`). Without the last applied commit in the checkout, only the
   newest commit's message counts.

Every check also looks for a hotend or bed with no `control` anywhere, which stops Klipper
with `pid_profile: 'control' has to be specified`. An update that turned MPC off again left
some printers like that. It puts `control = pid` back in the `SAVE_CONFIG` block and saves the
old file as `printer.cfg.before-control-fix`; run `C5_PID_CALIBRATE` afterwards. A heater
that has a `control`, like `mpc`, is left alone.

Every check also repairs a live config with more than one `SAVE_CONFIG` block: it keeps
the last one (the printer's calibration) and saves the old file as
`<file>.before-save-fix`. An earlier urgent update left two in `printer.cfg`, the
template's defaults ahead of the printer's own, after a commit that only mentioned
`--urgent` was taken as urgent.

On the SoC, `99-opencreator-updater.sh` is a shell loop that watches cheaply (the
checkout's commit, `mcu-firmware/SHA256SUMS` and `VERSION`, `updates.conf`, the
`.cfg` files in the config folder and their bases, the `OC_UPDATE` request) and runs
`opencreator_updater.py soc --tick` only when one of them changed, or when a step put
off for printing, a missing Moonraker or a network backoff is due. Python isn't
resident between checks: it costs ~17 MB, and 256 MB printers often have less free.
What one check leaves for the next (backoffs, the last conflict, what was announced)
is kept in `/tmp/opencreator-updater.state`. Each check runs the current
`opencreator_updater.py`, so a new updater (and an urgent fix in it) takes effect at
once; the loop restarts itself when an update replaces it. Older, resident updaters
hand over to the loop the first time they restart into the new file.

For 256 MB printers it also:

- leaves out what Klippy and AFC rewrite during prints: the save_variables file
  (`c5_misc_variables.cfg`) and the config folder's other files neither wake the
  watcher nor re-run a conflicted merge;
- waits out a print with a `curl` to Moonraker every minute, not a Python start, when
  a step is put off for it (`"busy"` in the state file);
- keeps temporary files (a history clone of opencreator-fs, MCU flash copies) in
  `/usr/data/opencreator/tmp` on the eMMC, not in `/tmp`, which is RAM;
- runs network git with small caches and one thread, a 64 MB data limit, `nice 10`
  and `oom_score_adj` 1000, so a fetch that grows fails in seconds, as the kernel's
  first victim, instead of freezing Klippy;
- treats a heater that's on as busy: Kalico and MCU updates wait until every heater
  target is 0, as well as for an idle print state.

**No base yet** (an old install, or a file the updater hasn't seen): it looks
through the template's git history for a version your live file is an unedited
copy of, and merges from that. A shallow checkout is looked through first, then a
temporary full clone. The plugin manager's `[include plugins/*.cfg]` line and blank
lines at the end of the file don't count against a match (adding that line rewrites
them); the merge keeps the line like any edit of yours. Without an exact match, it
doesn't guess: the file is a conflict, and nothing is touched.

When that clone fails (no network), the merge is tried again 2 minutes later, then
after twice as long each time, up to 6 hours; a new commit or a change to the configs
tries it at once. Every clone and fetch is stopped after 5 minutes, so a network that
drops packets can't hold the updater up.

A run counts as applied (`.opencreator-updater/applied-commit`) only when every
config merged. A conflict leaves it unapplied. It's tried again when a config
changes (resolved by hand) or a new commit comes in, not every check; a failed
history lookup (no network yet at boot) is retried at the next check.

To keep a live file exactly as it is when it has no baseline, copy the template
from the checkout over its base, `.opencreator-updater/base/<file>`. Later updates
merge onto it from there.

**Migration** (`.opencreator-updater/merge-version`, now 2): some earlier installs
saved bases that weren't really what the live file came from. Once per version
bump, every changed config is checked against git history again before merging.

**`printer.model.cfg`:** `printer.base.cfg` only includes the Creator 5 Pro's
chamber heater and fans through this file. If it's missing, the updater writes it:
for the model in the stock boot script on the SoC (Pro if unknown), and Pro on an
SBC, since installs from before the file existed had that hardware.

## OpenCreator's own folders (SoC)

The first run after install only notes the checkout's commit
(`/usr/data/opencreator/.loopscript-commit`). Each later commit:

- `startup`, `firmware`, `tunneled`, `moonraker`, `fluidd`, `plugin-manager` and `mcu-flash` are
  each copied next to the live folder and the new files laid over the copy. Files you
  added stay. A file an earlier version installed and the new one dropped is removed,
  unless you changed it. `/usr/data/opencreator/.installed/<folder>.md5` lists what was
  installed; the installer writes the same list. The copy is then swapped in.
  Running scripts keep their old copy, so new startup scripts run from the next boot.
  After new startup files go in, `startup/moonraker-repo.sh live` puts right a
  Moonraker checkout Moonraker calls invalid straight away (see
  [MOONRAKER_REPO.md](MOONRAKER_REPO.md)).
- `startup/installer-version` is the newest USB installer. `scripts/00-installer-version.sh`
  puts it into `/usr/data/opencreator/install.json` after an update and at boot, unless a newer
  one is there, so the installer says that the printer is up to date. Raise it with every new
  installer version.
- The nginx snippets in `/usr/data/nginx/conf.d` are updated.
- GrumpyScreen's translations (`fs/usr/data/grumpyscreen/languages`) are copied beside its
  binary, only where it is installed. Languages you added yourself are kept. The screen
  picks up changes the next time it starts. HappyScreen has its own inside the program, so
  they come with a HappyScreen update.
- `/usr/prog/PROGRAM/software/firmwareExe` is updated only while it's the OpenCreator
  launcher, never over FlashForge's own binary, so a rollback to stock stays.

### What has to restart

The updater only notes a restart of the printer, in `plugins/.restart.json` with the boot it was
in: when `startup/startup.sh`, a script in `startup/scripts`, a kernel module or the nginx config
changed, or `tunneled.sh` of a tunneled printer. Everything else is read when it's used, or is only
for the next start anyway. For new configs or Kalico it says in the console to restart Klipper.
`plugin-manager/oc_plugin_menu.py` in Klipper looks at the note every 10 seconds:

- For as long as it's true there is a warning among Klipper's own (`configfile.warnings`), which
  Fluidd, Mainsail and HappyScreen show.
- Once, when nothing prints and no macro runs, it opens a dialog with a restart button.
  Firmware queued in `mcu-flash-pending` needs the power switch, so that one has no button.
- A linked SBC shows it for the printer too (`restart` in the answer of `/link/hello`).
- Updaters from before this run `moonraker-repo.sh live` from the new files. That calls
  `startup/restart-needed.sh`, which opens the dialog itself once they are done.

If the opencreator-fs checkout is missing (installs from before it was kept), the
updater clones it, and Moonraker's update manager uses it from then on.

## Kalico (SoC)

Once per opencreator-fs commit, after the configs, the updater brings the Kalico checkout
(`/usr/data/opencreator/klipper/klipper`) to the newest commit of the branch it's on: a shallow
`git fetch` of that branch and a reset to it, as the installer does. That way a config that needs
newer Kalico doesn't arrive without it.

- Not while printing or with a heater on; it's tried again at the next check.
- Not while Moonraker's update manager is working on the checkout (`index.lock` or
  `shallow.lock` present); tried again a minute later. A fetch that fails or is
  stopped leaves no half-received pack (`objects/pack/tmp_*` is removed).
- A checkout with local changes (`git status`, untracked files don't count) or not on a branch is
  left as it is, and noted in the log.
- A failed fetch (no network) is tried again 2 minutes later, then after twice as long each time, up to
  6 hours. The next OpenCreator update tries it at once.
- Klipper isn't restarted for it: an MCU flash restarts it, or restart it yourself.
- `soc --once --no-kalico` skips it.

## MCU firmware (SoC)

Every minute the updater also compares `mcu-firmware/` in the checkout with what it last
flashed, and updates the boards live with `oc-mcu-flash` (see `CREATOR5_LIVE_MCU_FLASH.md`)
when they differ.

- `mcu-firmware/` holds any of `eBoard.hex`, `heaterBoard.hex`, `levelBoard.hex` and
  `mainBoardGD.hex`, plus `SHA256SUMS` (`sha256sum *.hex > SHA256SUMS`). If any listed file
  doesn't match its sum, nothing is flashed. An optional `VERSION` holds the Kalico version
  the boards report (`mcu_version`, e.g. `ab62660c7`).
- A board is out of date when its file's sha256 differs from the one recorded after its last
  successful flash (`.opencreator-updater/mcu-flashed.json` in the config folder). With
  `VERSION`, a board already reporting it is only recorded, so a printer that is already
  current isn't flashed again.
- Only the out-of-date boards are flashed, and only after Moonraker confirms an idle print state. If its status is
  unavailable, malformed or unknown, Kalico and MCU updates are deferred and tried again later; they never assume
  that an unreachable Moonraker means the printer is idle.
- It doesn't wait for the configs: a config conflict doesn't hold the firmware (or Kalico)
  back, since Klipper breaks when they fall out of step, not over a config.
- A live flash is tried once. A failed set of files is noted in
  `.opencreator-updater/mcu-failed`, reported in the console and not retried live until the
  files change. The boards that failed are staged in `/usr/data/opencreator/mcu-flash-pending/`
  with the stock `IAPCommand`/`ISPCommand`, and `startup.sh` flashes them at the next
  power-on, before the boards are woken, for up to 3 boots
  (`/usr/data/logs/oc-mcu-flash-pending.log`). A board that took it isn't flashed again at the
  next of those boots. `startup/flash-pending.sh` runs the flash: a flasher that takes longer
  than 60 s is stopped (a board takes 5 to 15 s), since everything else waits for it, and the
  boot screen says that the firmware is being updated. A pending flash the installer left is kept.
- `soc --once` flashes too, unless given `--no-mcu`.

## Tunneled printers (`oc-tunneled`)

A tunneled printer runs no Moonraker or updater on its SoC, so nothing pulls opencreator-fs there.
The SBC has it run `oc-tunneled` after each of its own updates, once the two are linked
(`plugin-manager/oc_pair.py`, `update_printer`). Over SSH it does the same. `oc-tunneled`:

1. pulls the opencreator-fs checkout (`/usr/data/opencreator/opencreator-fs`) to the newest
   commit of its branch, the way Moonraker's update manager does on a SoC install;
2. brings the socat bridge (`/usr/prog/c5-tunnel-socat`) up to date from opencreator-tunnel's
   `printer-socat` (a shallow checkout in `/usr/data/opencreator/opencreator-tunnel`): `c5_socat.py`
   after a Python 3.8 syntax check, `identify_monitor` rebuilt when its source changed. The
   running bridge isn't restarted (nothing on the SoC can tell whether a print is running); the
   new one starts at the next boot;
3. runs `opencreator_updater.py soc --tunneled`, which updates OpenCreator's own folders as
   described [above](#opencreators-own-folders-soc), including `tunneled` and the bridge's
   startup scripts. A new `oc-tunneled` itself arrives this way, so the first run after an
   `oc-tunneled` change only takes effect from the run after it;
4. queues the boards whose file in `mcu-firmware/` is newer for the next power-on. Switch the
   printer off and on when nothing is printing (a reboot leaves the boards running, so they
   can't be flashed). `tunneled.sh` flashes them before it starts the tunnel, for up to 3 boots
   (`/usr/data/logs/oc-mcu-flash-pending.log`), and notes each flashed board in
   `/usr/data/opencreator/mcu-flashed/`. Those notes decide what is new, since the SoC can't ask
   the boards while the tunnel uses them. Before the first one, the commit the installer flashed
   (`mcu-firmware.commit`) decides, and boards of unknown version are all flashed.
   `oc-tunneled --no-mcu` skips this. Update Klipper on the SBC as well, so it matches;
5. brings HappyScreen, if it's installed, to its latest release (`oc-switchscreen update`), since the
   SBC's Moonraker can't. The screen restarts itself.

Klipper and its config are on the SBC, which has its own updater, so configs and Kalico are
left alone. New startup scripts run from the next boot. `tunneled.sh` links the
command into `/opt/bin` at boot. Until a printer has booted once with it, run it as
`sh /usr/data/opencreator/tunneled/oc-tunneled`. It needs Entware's git and runs with
`python-hf` (the installer puts it on tunneled printers too), Entware's Python or the printer's own Python 3.8.
Git's HTTPS needs the right date, so when the clock still says 1970 it starts `02-fixtime.sh` if it isn't
running and waits up to a minute for the network time.

## Running it by hand

```sh
# SoC: apply the checkout once and log to the terminal
/usr/data/python-hf/bin/python3 /usr/data/opencreator/startup/opencreator_updater.py soc --once --stdout
# Tunneled printer SoC: pull opencreator-fs, update OpenCreator's own folders, queue MCU firmware
oc-tunneled
# SBC
python3 ~/opencreator-tunnel/pi/opencreator-updater/update.py
```

To try a template update without touching the live config, give it a copy of the
config folder (and of the checkout): `--config-dir COPY --repo CHECKOUT_COPY
--no-restart`. A copied config keeps its `.opencreator-updater` state, so it merges
exactly as the live one would.
