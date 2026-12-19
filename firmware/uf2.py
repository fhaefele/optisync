"""Pack the SDK flash binary for RP2040 BOOTSEL when building without picotool."""

import struct
import sys
from pathlib import Path


def pack(data):
    if not 256 <= len(data) <= (2 << 20) - 4096:
        raise ValueError("invalid image size or overlaps settings sector")
    count = (len(data) + 255) // 256
    for i in range(count):
        block = data[i * 256 : (i + 1) * 256].ljust(256, b"\xff")
        yield struct.pack(
            "<8I256s220xI",
            0x0A324655,
            0x9E5D5157,
            0x2000,
            0x10000000 + i * 256,
            256,
            i,
            count,
            0xE48BFF56,
            block,
            0x0AB16F30,
        )


if __name__ == "__main__":
    path = Path(sys.argv[1])
    path.with_suffix(".uf2").write_bytes(b"".join(pack(path.read_bytes())))
