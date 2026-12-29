#!/usr/bin/env python3
"""On the printer: the picture settings that belong to camera firmware 1268.

    /usr/data/python-hf/bin/python3 settings.py            sets them
    /usr/data/python-hf/bin/python3 settings.py stock      OpenCreator's usual ones

They are lost whenever the streamer starts: it sends those of 30-camera.sh.
"""
import fcntl
import os
import struct
import sys

# id, tuned, stock
SETTINGS = {
    "white balance automatic": (0x98090C, 0, 0),
    "white balance": (0x98091A, 4800, 4800),
    "brightness": (0x980900, 116, 128),
    "contrast": (0x980901, 28, 33),
    "saturation": (0x980902, 56, 100),
    "hue": (0x980903, -3, -20),
    "gamma": (0x980910, 145, 136),
    "sharpness": (0x98091B, 0, 2),
    "power line": (0x980918, 2, 1),  # 1: 50 Hz, 2: 60 Hz
    "exposure automatic": (0x9A0901, 3, 3),
}

# _IOWR('V', n, struct v4l2_control) as MIPS numbers it: read 2, write 4
G_CTRL, S_CTRL = ((6 << 29) | (8 << 16) | (ord("V") << 8) | n for n in (27, 28))


def main():
    stock = sys.argv[1:] == ["stock"]
    if sys.argv[1:] and not stock:
        sys.exit(__doc__)
    camera = os.open("/dev/video0", os.O_RDWR)
    wrong = 0
    for name, (control, tuned, usual) in SETTINGS.items():
        value = usual if stock else tuned
        data = bytearray(struct.pack("<Ii", control, value))
        fcntl.ioctl(camera, S_CTRL, data)
        fcntl.ioctl(camera, G_CTRL, data)
        now = struct.unpack("<Ii", data)[1]
        wrong += now != value
        print(name, now, "" if now == value else "instead of %d" % value)
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
