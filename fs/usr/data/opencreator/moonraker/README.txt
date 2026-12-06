oc-cancel-now: makes Cancel stop a print during print start (heating, homing, mesh).

Install (SSH as root, SoC mode):
  unzip -o oc-cancel-now.zip -d /usr/data/opencreator/moonraker && sh /usr/data/opencreator/moonraker/oc_cancel_now_install.sh
Then restart Klipper and Moonraker (or reboot).

Files (all stay in /usr/data/opencreator/moonraker):
  oc_cancel_now.py      Klipper extra  -> link in klippy/extras
  opencreator_cancel.py Moonraker component -> link in moonraker/components
Sections added only if missing: [oc_cancel_now] (printer.base.cfg, else
printer.my.macro.cfg) and [opencreator_cancel] (moonraker.conf).
Needs the stock _OC_START_CHECK macro (OpenCreator), which stops print start.
