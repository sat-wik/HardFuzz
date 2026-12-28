"""Orderable part numbers, and the parts list (hardware/bom.csv) built from them.

A sheet may name its part directly (mpn=...); everything else is looked up here by value
and size, or by reference. build_board.py stops if a part that must be bought has none.
Checked against manufacturer or distributor pages on 2026-12-27; recheck stock when ordering.
"""
import csv
from collections import defaultdict

YAGEO = {"100R": "100R", "330": "330R", "470": "470R", "1k": "1K", "2.2k": "2K2", "4.7k": "4K7",
         "5.1k": "5K1", "7.5k": "7K5", "10k": "10K", "12k 1%": "12K", "100k": "100K",
         "100k 1%": "100K", "300k 1%": "300K"}
BY_VALUE = {("0402", v): f"RC0402FR-07{code}L" for v, code in YAGEO.items()}
BY_VALUE.update({
    ("0402", "22.6k 1%"): "CRCW040222K6FKED",
    ("0805", "60.4R 1%"): "ERJ-P06F60R4V",
    ("0402", "27pF"): "GRM1555C1H270JA01D",
    ("0402", "4.7nF"): "GRM155R71H472KA01D",
    ("0402", "100nF"): "GRM155R71H104KE14D",
    ("0402", "1uF"): "GRM155R61E105KA12D",
    ("0603", "1uF"): "CL10B105KA8NNNC",
    ("0603", "4.7uF"): "GRM188R61E475KE11D",
    ("0805", "4.7uF"): "CL21A475KAQNNNE",
    ("0805", "10uF"): "GRM21BR61C106KE15L",
    ("0805", "22uF"): "GRM21BR61A226ME51L",
})
BY_REF = {
    "D1": "LTST-C190KGKT", "D42": "LTST-C190KSKT", "D43": "LTST-C190KRKT",
    "D40": "LTW-C193TS5", "D50": "LTST-C193TBKT-5A",
    "SW1": "RS-282G05A3-SM RT", "SW2": "RS-282G05A3-SM RT", "SW3": "RS-282G05A3-SM RT",
    "J2": "SM04B-SRSS-TB(LF)(SN)", "J3": "M20-9981046", "J4": "SBH11-PBPC-D10-ST-BK",
    "J5": "1725669", "J7": "M20-9990446", "J8": "M20-9990846", "JP1": "M20-9980246",
}
MAKERS = [                                              # first matching prefix wins
    ("RC0402", "Yageo"), ("CRCW", "Vishay Dale"), ("ERJ", "Panasonic"), ("CAY16", "Bourns"),
    ("MF-NSMF", "Bourns"), ("GRM", "Murata"), ("BLM", "Murata"), ("CL10", "Samsung"),
    ("CL21", "Samsung"), ("LT", "Lite-On"), ("RS-282", "C&K"), ("SM04B", "JST"), ("M20-", "Harwin"),
    ("SBH11", "Sullins"), ("QPC02", "Sullins"), ("1725669", "Phoenix Contact"), ("ICE40", "Lattice"),
    ("FT2232", "FTDI"), ("MX25", "Macronix"), ("TLV6", "Texas Instruments"), ("SN", "Texas Instruments"),
    ("TPD2", "Texas Instruments"), ("93LC", "Microchip"), ("ESP32", "Espressif"), ("ASE-", "Abracon"),
    ("ABM8", "Abracon"), ("XAL4020", "Coilcraft"), ("SMAJ", "Littelfuse"), ("USBLC6", "STMicroelectronics"),
    ("B240A", "Diodes Incorporated"), ("BSS138", "onsemi"), ("USB4085", "GCT"),
]
NOTES = {
    "U1": "Tight supply and long lead times: buy before ordering boards",
    "U2": "QFN (Q suffix), not the LQFP FT2232HL. Tight supply: buy before ordering boards",
    "U3": "M2 suffix = 200 mil body; the 150 mil M1 part does not fit",
    "U6": "Same package as U7 but a different pinout: do not swap",
    "U7": "Same package as U6 but a different pinout: do not swap",
    "F1": "Reflow or hot air only, no iron. MF-NSMF012-2 also fits (older version)",
    "Y2": "About 70 ppm worst case; FTDI asks for 30, USB itself allows 500",
    "D20": "Unidirectional: SMAJ5.0A, not SMAJ5.0CA",
    "D21": "Do not accept the TPD2E2U06DCKR-TP from another maker unchecked",
    "R21": "Survives a 5 V fault on the CAN bus, not a 12 V one",
    "J4": "Catalogue drawing shows only the 20-way length: check the body fits before soldering",
    "R2": "RC0402FR-0722K6L is an alternate",
}
SIZES = ("0402", "0603", "0805", "1206")


def fill(comps):
    """Give every component its part number and maker; returns the ones that lack either."""
    bad = []
    for c in comps:
        if not c.footprint or not c.in_bom:
            continue
        size = next((z for z in SIZES if f"_{z}_" in c.footprint), "")
        c.mpn = c.mpn or BY_REF.get(c.ref) or BY_VALUE.get((size, c.value), "")
        c.maker = next((m for p, m in MAKERS if c.mpn.startswith(p)), "")
        if not c.mpn or not c.maker:
            bad.append((c.ref, c.value, c.mpn))
    return bad


def write_bom(comps, path):
    key = lambda r: (r.rstrip("0123456789"), int(r[len(r.rstrip("0123456789")):]))
    lines = defaultdict(set)
    for c in comps:
        if c.footprint and c.in_bom:
            lines[c.mpn, c.maker, c.footprint.split(":")[1], c.dnp].add((c.ref, c.value))
    rows = []
    for (mpn, maker, fp, dnp), refs in lines.items():
        names = sorted({r for r, _ in refs}, key=key)
        value = dict(refs)[names[0]]
        rows.append([" ".join(names), len(names), value, fp, maker, mpn, "do not fit" if dnp else "",
                     next((NOTES[r] for r in names if r in NOTES), "")])
    rows.sort(key=lambda r: key(r[0].split()[0]))
    rows.append(["(for JP1)", 2, "jumper shunt", "2.54 mm 2-way", "Sullins", "QPC02SXGN-RC", "supply loose",
                 "Fit only when the board ends the CAN bus. Width not confirmed: two must sit side by side"])
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["refs", "qty", "value", "footprint", "manufacturer", "mpn", "fit", "notes"])
        w.writerows(rows)
    return len(rows)
