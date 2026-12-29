#!/usr/bin/env python3
"""Builds the tuned camera firmware 1268 from FlashForge's 1226.

    python3 build.py x1226.bin V4L2_FWUpdate_mips OUTPUT_FOLDER

Both files are in the installer (camera-firmware) and, on an installed printer,
in /usr/data/camera-firmware-1226. Writes x1268.bin and fwupdate-any, the same
flash tool without its "only newer versions" check, to go back as well.
"""
import hashlib
import pathlib
import sys

STOCK = "18224291a322dab0b1b03ad28bcd2389ffd8f5f9952aa0ed21b8a6c67d77a3cd"
TOOL = "1d809b5ee71c5b5daab3011a89f9648b6f6c513b2bf1c3459f1ec2e538b271b5"
TUNED = "cd254e0aab9a7f5edb086b07c21322e243c20e25a368ad141a1e2344e1478443"

LENS = 0x4F28  # red, green, blue: 24 rows of 32 bytes each, 20 of them used
EDITS = {
    0x48F0: 0x24,  # what automatic exposure aims for, was 0x34
    0x5E69: 0x01,  # red shadow offset, register 0x2132, was 0
    0x5E75: 0xFF,  # green shadow offset, register 0x2136, was 0
    0x5E81: 0x03,  # blue shadow offset, register 0x213a, was 0
    0x1072: 0x38,  # sharpening of medium edges, was 0x30
    0x1073: 0x7E,  # sharpening of strong edges, was 0x40
    0x363D: 0x68,  # version, twice: 12.68
    0x3651: 0x68,
}


def read(path, sha256):
    data = pathlib.Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        sys.exit("%s is not the expected file" % path)
    return data


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    image = bytearray(read(sys.argv[1], STOCK))
    tool = bytearray(read(sys.argv[2], TOOL))
    out = pathlib.Path(sys.argv[3])

    tables = pathlib.Path(__file__).with_name("lens-tables.bin").read_bytes()
    image[LENS:LENS + len(tables)] = tables
    for at, value in EDITS.items():
        image[at] = value
    if hashlib.sha256(image).hexdigest() != TUNED:
        sys.exit("the result is not 1268: something in here was changed")

    # bnez to b: goes on when the version is not newer, too
    assert tool[0x1520:0x1524] == b"\x11\x00\x40\x14"
    tool[0x1520:0x1524] = b"\x11\x00\x00\x10"

    out.mkdir(parents=True, exist_ok=True)
    (out / "x1268.bin").write_bytes(image)
    (out / "fwupdate-any").write_bytes(tool)
    print("x1268.bin and fwupdate-any are in", out)


if __name__ == "__main__":
    main()
