#!/usr/bin/env python3
# Brings macros OpenCreator ships in a Fluidd category (macros.json) to printers
# whose Fluidd macro settings already exist: macros.json only seeds a new
# printer, so a macro added by an update would otherwise land uncategorised.
# Macros the user already has an entry for stay where they put them. Macros
# OpenCreator removed are hidden: a config the update couldn't merge may still
# define them.
# Usage: fluidd_macros.py <Moonraker database item URL> <macros.json>
import json
import sys
import urllib.request
import uuid

RETIRED = ("VFA_COMPENSATION", "VFA_COMPENSATION_GRAPH", "VFA_MOTORS_MENU")


def merge(seed, current):
    """current (Fluidd's "macros" value) with every macro seed puts in a
    category and current has no entry for, added under the category of the
    same name (created if missing). Returns (value, changed)."""
    cats = current.setdefault("categories", [])
    stored = current.setdefault("stored", [])
    expanded = current.setdefault("expanded", [])
    seed_cats = {c.get("id"): c.get("name") for c in seed.get("categories", [])}
    have = {m.get("name", "").upper() for m in stored}
    changed = False
    for macro in seed.get("stored", []):
        name = macro.get("name", "")
        cat_name = seed_cats.get(macro.get("categoryId"))
        if not name or not cat_name or name.upper() in have:
            continue
        cat = next((c for c in cats if c.get("name") == cat_name), None)
        if cat is None:
            cat = {"id": str(uuid.uuid4()), "name": cat_name}
            cats.append(cat)
            expanded.append(len(cats))
        stored.append(dict(macro, categoryId=cat["id"]))
        have.add(name.upper())
        changed = True
    # Hidden where they used to be, under Calibrations
    home = next((c["id"] for c in cats if c.get("name") == "Calibrations"), None)
    for name in RETIRED:
        entry = next((m for m in stored if m.get("name", "").upper() == name), None)
        if entry is None and home is not None:
            stored.append({"alias": "", "visible": False, "disabledWhilePrinting": True,
                           "color": "", "categoryId": home, "name": name})
            changed = True
        elif entry is not None and entry.get("visible", True):
            entry["visible"] = False
            changed = True
    return current, changed


def main(api, seed_path):
    with open(seed_path) as f:
        seed = json.load(f)
    try:
        with urllib.request.urlopen(api + "?namespace=fluidd&key=macros", timeout=10) as r:
            current = json.load(r)["result"]["value"]
    except Exception:
        return  # not seeded, or Moonraker not answering: leave it alone
    value, changed = merge(seed, current)
    if changed:
        body = json.dumps({"namespace": "fluidd", "key": "macros", "value": value}).encode()
        req = urllib.request.Request(api, body, {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).read()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
