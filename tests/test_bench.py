import struct
import unittest
from pathlib import Path

from firmware.uf2 import pack
from tools.bench import summarize


class Bench(unittest.TestCase):
    def test_scope_alignment(self):
        rows = [
            {
                "leader_us": t,
                "b_us": t + 0.1,
                "c_us": t + 0.6,
                "bnc_us": t,
                "din_us": t + 2.6,
            }
            for t in range(0, 200000, 10000)
        ]
        self.assertEqual(summarize(rows, 10000)["verdict"], "pass")
        self.assertEqual(summarize([], 10000)["verdict"], "inconclusive")
        rows[7]["c_us"] += 1
        self.assertEqual(summarize(rows, 10000)["verdict"], "fail")
        rows.pop(7)
        self.assertEqual(summarize(rows, 10000)["verdict"], "fail")

    def test_boot_image(self):
        data = Path("build/fw/optisync.bin")
        source = data.read_bytes() if data.exists() else bytes(range(256)) * 3 + b"test"
        blocks = list(pack(source))
        self.assertEqual(b"".join(b[32:288] for b in blocks)[: len(source)], source)
        if data.exists():
            self.assertEqual(data.with_suffix(".uf2").read_bytes(), b"".join(blocks))
        for i, b in enumerate(blocks):
            self.assertEqual(len(b), 512)
            self.assertEqual(
                struct.unpack_from("<8I", b),
                (
                    0x0A324655,
                    0x9E5D5157,
                    0x2000,
                    0x10000000 + i * 256,
                    256,
                    i,
                    len(blocks),
                    0xE48BFF56,
                ),
            )
            self.assertEqual(b[-4:], bytes.fromhex("306fb10a"))
