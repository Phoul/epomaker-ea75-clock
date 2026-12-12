#!/usr/bin/env python3
"""
Usage:
  python3 aula_time_sync.py --list        # show candidate devices
  python3 aula_time_sync.py --dry-run     # print packets, send nothing
  sudo python3 aula_time_sync.py          # set the clock to local time
  sudo python3 aula_time_sync.py --device /dev/hidraw5   # pick one manually

Plug the keyboard in with the USB cable (not the 2.4 GHz dongle or Bluetooth).
"""
import argparse
import datetime
import fcntl
import glob
import os
import sys
import time

VENDOR_ID = 0x0C45          # Sonix chip used by Aula boards
KNOWN_PRODUCT_IDS = {0x800A}
CONFIG_INTERFACE = 3        # feature reports live on USB interface 3
REPORT_LEN = 64
DELAY = 0.035               # 35 ms between commands, as the Windows driver does


def _ioc(direction, type_, nr, size):
    return (direction << 30) | (size << 16) | (ord(type_) << 8) | nr


_IOC_RW = 3
def HIDIOCSFEATURE(n): return _ioc(_IOC_RW, "H", 0x06, n)
def HIDIOCGFEATURE(n): return _ioc(_IOC_RW, "H", 0x07, n)


def find_devices():
    """Return a list of (path, vid, pid, interface, name) for VID 0x0C45 hidraw nodes."""
    found = []
    for node in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            uevent = open(os.path.join(node, "device", "uevent")).read()
        except OSError:
            continue
        fields = dict(line.split("=", 1) for line in uevent.splitlines() if "=" in line)
        hid_id = fields.get("HID_ID", "")
        try:
            _bus, vid, pid = (int(x, 16) for x in hid_id.split(":"))
        except ValueError:
            continue
        if vid != VENDOR_ID:
            continue
        real = os.path.realpath(os.path.join(node, "device"))
        iface = None
        for part in real.split("/"):
            # USB interface directories look like 1-2:1.3
            if ":" in part and "." in part.split(":")[-1]:
                try:
                    iface = int(part.split(".")[-1])
                except ValueError:
                    pass
        found.append(("/dev/" + os.path.basename(node), vid, pid, iface,
                      fields.get("HID_NAME", "?")))
    return found


def pick_device(devices):
    cands = [d for d in devices if d[3] == CONFIG_INTERFACE]
    known = [d for d in cands if d[2] in KNOWN_PRODUCT_IDS]
    if known:
        return known[0]
    if cands:
        return cands[0]
    return None


class Keyboard:
    def __init__(self, path, dry_run=False):
        self.path = path
        self.dry_run = dry_run
        self.fd = None if dry_run else os.open(path, os.O_RDWR)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)

    def set_feature(self, payload):
        report = bytearray(REPORT_LEN)
        report[: len(payload)] = payload
        buf = bytearray([0x00]) + report   # report ID 0 + 64 data bytes
        if self.dry_run:
            print("SET", buf[1:].hex(" "))
            return
        fcntl.ioctl(self.fd, HIDIOCSFEATURE(len(buf)), buf)

    def get_feature(self):
        if self.dry_run:
            return b""
        buf = bytearray(REPORT_LEN + 1)
        fcntl.ioctl(self.fd, HIDIOCGFEATURE(len(buf)), buf)
        return bytes(buf)

    def command(self, payload, readback=True):
        self.set_feature(payload)
        time.sleep(DELAY)
        if readback:
            self.get_feature()
            time.sleep(DELAY)


def sync_clock(kb, t):
    # 1. begin transaction
    kb.command(bytes([0x04, 0x18]))
    # 2. clock init: 04 28 ... byte[8]=01
    init = bytearray(REPORT_LEN)
    init[0], init[1], init[8] = 0x04, 0x28, 0x01
    kb.command(init)
    # 3. clock data
    data = bytearray(REPORT_LEN)
    data[1] = 0x01                     # profile 1
    data[2] = 0x5A                     # marker
    data[3] = t.year % 100
    data[4] = t.month
    data[5] = t.day
    data[6] = t.hour
    data[7] = t.minute
    data[8] = t.second
    data[10] = t.isoweekday() % 7      # 0 = Sunday
    data[62], data[63] = 0x55, 0xAA    # trailer
    kb.command(data)
    # 4. apply / end transaction
    kb.command(bytes([0x04, 0x02]))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list candidate devices and exit")
    ap.add_argument("--device", help="hidraw node to use, e.g. /dev/hidraw5")
    ap.add_argument("--dry-run", action="store_true", help="print packets without sending")
    args = ap.parse_args()

    devices = find_devices()
    if args.list or (not devices and not args.device):
        if not devices:
            print("No devices with USB vendor ID 0c45 found. Is the keyboard plugged in "
                  "with the cable? Check `lsusb` and pass --device if its ID differs.")
        for path, vid, pid, iface, name in devices:
            mark = "  <- likely" if iface == CONFIG_INTERFACE else ""
            print(f"{path}  {vid:04x}:{pid:04x}  interface {iface}  {name}{mark}")
        return 0 if devices else 1

    if args.device:
        path = args.device
    else:
        dev = pick_device(devices)
        if dev is None:
            print("Found the keyboard but not its interface 3. Run with --list and pick "
                  "one with --device.")
            return 1
        path = dev[0]
        if dev[2] not in KNOWN_PRODUCT_IDS:
            print(f"Note: product ID {dev[2]:04x} is not one the source projects tested.")

    now = datetime.datetime.now()
    print(f"Using {path}; setting clock to {now:%Y-%m-%d %H:%M:%S}")
    try:
        kb = Keyboard(path, dry_run=args.dry_run)
    except PermissionError:
        print(f"Permission denied on {path}. Run with sudo, or add a udev rule.")
        return 1
    try:
        sync_clock(kb, now)
    except OSError as e:
        print(f"Failed while talking to the keyboard: {e}\n"
              "Try another node from --list with --device.")
        return 1
    finally:
        kb.close()
    if not args.dry_run:
        print("Done. Check the keyboard screen.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
