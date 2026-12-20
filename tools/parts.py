"""Look up only public LCSC catalog numbers. Keep the dated engineering snapshot."""

import argparse
import concurrent.futures
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path


def lookup(code, cache=None):
    if not re.fullmatch("C[0-9]+", code):
        raise ValueError(code)
    if cache:
        result = json.loads((cache / f"{code}.json").read_text())
    else:
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "jlc_stock_check",
                "arguments": {"query": code, "min_stock": 0},
            },
        }
        raw = subprocess.check_output(
            [
                "curl",
                "--max-time",
                "20",
                "--retry",
                "2",
                "-fsS",
                "-H",
                "Content-Type: application/json",
                "-H",
                "Accept: application/json, text/event-stream",
                "--data-binary",
                json.dumps(body),
                "https://pcbparts.dev/mcp",
            ],
            text=True,
        )
        rpc = json.loads(raw.split("data: ")[-1])["result"]
        result = rpc.get("structuredContent") or json.loads(rpc["content"][0]["text"])
    (part,) = result["results"]
    source = part["data_source"]
    if (
        part["lcsc"] != code
        or source["kind"] != "live_lookup"
        or source["provider"] != "JLCPCB"
    ):
        raise ValueError(f"No live match for {code}")
    return {
        key: part[key]
        for key in (
            "model",
            "manufacturer",
            "package",
            "library_type",
            "preferred",
            "pcba_type",
            "stock",
            "price",
            "data_source",
            "mounting_type",
        )
    } | {
        "tiers": {str(t["qty"]).rstrip("+"): t["price"] for t in part.get("prices", [])}
    }


def catalog(netlist):
    return {
        field.text
        for field in ET.parse(netlist).findall(".//comp/fields/field[@name='LCSC']")
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("netlist")
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--cache", type=Path)
    args = parser.parse_args()
    codes = sorted(catalog(args.netlist))
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        parts = dict(
            zip(codes, pool.map(lambda n: lookup(n, args.cache), codes), strict=True)
        )
    if args.snapshot.exists():
        old = json.loads(args.snapshot.read_text())
        for code in parts.keys() & old.keys():
            if any(
                parts[code][k] != old[code][k]
                for k in ("model", "manufacturer", "package")
            ):
                raise ValueError(f"Check changed part identity for {code}")
    args.snapshot.write_text(json.dumps(parts, indent=2) + "\n")
