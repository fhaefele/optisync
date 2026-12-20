import re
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

    @unittest.skipUnless(
        Path("build/fw/stream.pio.h").exists(), "build the Pico firmware first"
    )
    def test_assembled_pio(self):
        # Check pioasm output before relocating the programs. If the sequence
        # changes, review the delay formula and DMA packing with it.
        header = Path("build/fw/stream.pio.h").read_text()

        def words(program):
            body = header.split(f"{program}_program_instructions[] = {{", 1)[1].split(
                "};", 1
            )[0]
            return [
                int(v, 16)
                for v in re.findall(r"^\s*(0x[0-9a-f]+),", body, re.MULTILINE)
            ]

        optical = words("optical")
        self.assertEqual(
            optical, [0x6027, 0x6050, 0x6069, 0x6301, 0x0743, 0x0085, 0x60F0, 0xAB42]
        )
        # Side-set takes 3 of 5 bits. The two remaining delay fields must
        # make both halves of a shift clock last four cycles.
        self.assertEqual([1 + ((v >> 8) & 3) for v in optical[3:5]], [4, 4])
        self.assertEqual(7 + 16 + 9 + 80 + 16, 4 * 32)
        m = words("markers")
        self.assertEqual(
            m,
            [
                0x6020,
                0x2020,
                0x20A0,
                0x6E02,
                0xE053,
                0x1F85,
                0x0048,
                0x6070,
                0xED43,
                0x1F89,
                0x0003,
            ],
        )
        cycles = [1 + ((v >> 8) & 31) for v in m]
        tick = cycles[3] + cycles[4] + (1 + (m[4] & 31)) * cycles[5] + cycles[6]
        extra = cycles[8] + (1 + (m[8] & 31)) * cycles[9] + cycles[10]
        self.assertEqual(tick + extra, 800)
        self.assertLess(tick + cycles[7] + sum(cycles[:3]), 800)
        self.assertEqual(32 + 1000 * 2 + 16, 64 * 32)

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
