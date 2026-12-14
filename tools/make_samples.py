"""Generate samples/demo.btsnoop with a representative mix of packets."""
from __future__ import annotations

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us  # noqa: E402

ADDRESS = "AA:BB:CC:DD:EE:FF"
HANDLE = 0x0040


def build() -> BtsnoopBuilder:
    b = BtsnoopBuilder()
    t = 1_767_000_000.0
    step = 0.001

    def at(n: float) -> int:
        return year0_us(t + n * step)

    b.command(at(0), 0x0C03)                                  # Reset
    b.command_complete(at(1), 0x0C03)
    b.command(at(2), 0x1009)                                  # Read BD_ADDR
    b.command_complete(at(3), 0x1009, returns=bytes.fromhex("665544332211"))
    b.command(at(4), 0x2006, b"\x20\x00\x20\x00\x00\x00\x00" + b"\x00" * 6 + b"\x07\x00")
    b.command(at(5), 0x2008, b"\x05\x02\x01\x06\x03\x02\x0f\x18")
    b.command(at(6), 0x200A, b"\x01")
    b.command_complete(at(7), 0x200A)

    b.le_connection_complete(at(8), HANDLE, ADDRESS, role=1)
    b.le_advertising_report(at(9), "11:22:33:44:55:66",
                            data=b"\x02\x01\x06\x05\x09Demo")

    # GATT discovery: HID service 0x1812 + Report characteristic 0x2A4D.
    # The characteristic declaration (handle 0x0011) points at value handle
    # 0x0014, which receives the HID report notifications below.
    b.att(at(9.5), HANDLE, 0x0004, 0x11,
          bytes([6]) + struct.pack("<HHH", 0x0001, 0x0FFF, 0x1812),
          direction_tx=False)
    b.att(at(9.6), HANDLE, 0x0004, 0x09,
          bytes([7]) + struct.pack("<H", 0x0011) + b"\x12"
          + struct.pack("<H", 0x0014) + struct.pack("<H", 0x2A4D),
          direction_tx=False)

    # GATT: MTU exchange, read request/response, write command, notification
    b.att(at(10), HANDLE, 0x0004, 0x02, struct.pack("<H", 247))
    b.att(at(11), HANDLE, 0x0004, 0x03, struct.pack("<H", 247), direction_tx=False)
    b.att(at(12), HANDLE, 0x0004, 0x0A, struct.pack("<H", 0x0012))
    b.att(at(13), HANDLE, 0x0004, 0x0B, b"\x01\x02\x03\x04", direction_tx=False)
    b.att(at(14), HANDLE, 0x0004, 0x52, struct.pack("<H", 0x0012) + b"\xAA\xBB")
    b.att(at(15), HANDLE, 0x0004, 0x1B, struct.pack("<H", 0x0012) + b"\x10\x20\x30",
          direction_tx=False)
    # Four HID report notifications, 10 ms apart, on value handle 0x0014.
    for k in range(4):
        b.att(at(50 + k * 10), HANDLE, 0x0004, 0x1B,
              struct.pack("<H", 0x0014) + bytes([0x01, k, 0x00, 0x00]),
              direction_tx=False)
    # Long write split across fragments (L2CAP payload > 27 bytes).
    long_value = bytes(range(40))
    b.att(at(16), HANDLE, 0x0004, 0x12,
          struct.pack("<H", 0x0012) + long_value)
    b.att(at(17), HANDLE, 0x0004, 0x13, direction_tx=False)
    # ATT error response (invalid handle)
    b.att(at(18), HANDLE, 0x0004, 0x01,
          bytes([0x0A]) + struct.pack("<H", 0x00FF) + bytes([0x01]),
          direction_tx=False)

    # SMP pairing request/failed
    b.smp(at(19), HANDLE, 0x01, bytes([0x03, 0x00, 0x05, 0x10, 0x0F, 0x0F]))
    b.smp(at(20), HANDLE, 0x05, bytes([0x03]), direction_tx=False)

    # L2CAP signaling: RFCOMM connection request/response, then RFCOMM data.
    b.l2cap_signal(at(21), HANDLE, 0x02, 0x01,
                   struct.pack("<HH", 0x0003, 0x0041))
    b.l2cap_signal(at(22), HANDLE, 0x03, 0x01,
                   struct.pack("<HHHH", 0x0042, 0x0041, 0x0000, 0x0000),
                   direction_tx=False)
    b.acl_l2cap(at(23), HANDLE, 0x0042, b"\x03\x3F\x01\x1C", max_fragment=27)
    # SDP channel (PSM 0x0001)
    b.l2cap_signal(at(24), HANDLE, 0x02, 0x02,
                   struct.pack("<HH", 0x0001, 0x0043))
    b.l2cap_signal(at(25), HANDLE, 0x03, 0x02,
                   struct.pack("<HHHH", 0x0044, 0x0043, 0x0000, 0x0000),
                   direction_tx=False)
    b.acl_l2cap(at(26), HANDLE, 0x0044, b"\x02\x00\x01\x00", max_fragment=27)

    # SCO and ISO samples
    b.sco(at(27), 0x0001, b"\x01\x02\x03\x04")
    b.iso(at(28), 0x0002, b"\x11\x22\x33\x44", seq=7)

    # Vendor event and a small vendor command
    b.event(at(29), 0xFF, b"\x01\x02\x03")
    b.command(at(30), 0xFC01, b"\x00")

    b.disconnection_complete(at(100), HANDLE)
    return b


def main() -> None:
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "samples", "demo.btsnoop")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    builder = build()
    builder.write(path)
    print("wrote %s (%d bytes)" % (path, os.path.getsize(path)))
    print("HCI packets:", len(builder.to_bytes()))


if __name__ == "__main__":
    main()
