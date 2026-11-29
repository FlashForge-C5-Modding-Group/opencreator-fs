#!/bin/sh
# Fluidd 1.38's AFC lane cards show a spool's brand only from Spoolman, and
# only in a hover tooltip. Show AFC's own brand (SET_FILAMENT_INFO VENDOR=...,
# or an ACE NFC tag) in front of the material on the card instead. Only
# Fluidd 1.38's exact code is replaced: any other Fluidd, or one already
# patched, is left alone. A Fluidd update undoes it until the next boot.
ASSETS=${FLUIDD:-/usr/data/fluidd}/assets

# sed patterns and replacements, escaped for the s### below
esc_pattern() { printf '%s' "$1" | sed 's/[][\.*^$#]/\\&/g'; }
esc_replacement() { printf '%s' "$1" | sed 's/[\&#]/\\&/g'; }

replace() {
    for f in "$ASSETS"/*.js; do
        grep -qF -- "$1" "$f" 2>/dev/null || continue
        # busybox sed -i leaves a root-only file, which nginx can't serve (403)
        sed -i "s#$(esc_pattern "$1")#$(esc_replacement "$2")#" "$f" && chmod 644 "$f" &&
            echo "patched ${f##*/}"
    done
}

# The lane's brand: Spoolman's, else AFC's spool_vendor
replace 'filamentVendor:r?.filament?.vendor?.name??void 0' \
    'filamentVendor:r?.filament?.vendor?.name||t?.spool_vendor||void 0'
# The card's material label: "<brand> <material>"
replace 't(`span`,{staticClass:`font-weight-bold`},[e._v(` `+e._s(e.spoolMaterial||`--`)+` `)])' \
    't(`span`,{staticClass:`font-weight-bold`},[e._v(` `+e._s((e.spoolFilamentVendor?e.spoolFilamentVendor+` `:``)+(e.spoolMaterial||`--`))+` `)])'
