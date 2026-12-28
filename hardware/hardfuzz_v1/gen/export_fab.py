#!/usr/bin/env python3
"""HardFuzz board: write the files a board house needs, from the finished board.

    python3 export_fab.py

Runs DRC first and stops on any error or unrouted net. Writes to ../build/fab, which git ignores:

    hardfuzz_v1_gerbers.zip     gerbers + drill files, for the bare board
    hardfuzz_v1_positions.csv   part centres and rotations, for assembly
    hardfuzz_v1_bom.csv         copy of hardware/bom.csv
    hardfuzz_v1_assembly.pdf    part outlines with every reference, for hand assembly
"""
import glob, json, os, shutil, subprocess, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.normpath(os.path.join(HERE, ".."))
PCB = os.path.join(PROJ, "hardfuzz_v1.kicad_pcb")
CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
OUT = os.path.join(PROJ, "build", "fab")
LAYERS = "F.Cu,In1.Cu,In2.Cu,B.Cu,F.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts"


def run(*a):
    r = subprocess.run([CLI, "pcb", *a, PCB], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        sys.exit(r.stdout)


def main():
    name = lambda s: os.path.join(OUT, "hardfuzz_v1_" + s)
    shutil.rmtree(OUT, ignore_errors=True)
    ger = os.path.join(OUT, "gerbers")
    os.makedirs(ger)

    rep = os.path.join(OUT, "drc.json")
    run("drc", "--schematic-parity", "--format", "json", "-o", rep)
    d = json.load(open(rep))
    errors = [v["description"] for v in d["violations"] if v["severity"] == "error"]
    bad = errors + d["unconnected_items"] + d["schematic_parity"]
    if bad or '"GND top"' not in open(PCB).read():
        sys.exit(f"not exported: {len(errors)} DRC errors, {len(d['unconnected_items'])} unrouted, "
                 f"{len(d['schematic_parity'])} schematic differences, or board not finished")
    os.remove(rep)

    run("export", "gerbers", "--layers", LAYERS, "--subtract-soldermask", "-o", ger + "/")
    run("export", "drill", "--excellon-separate-th", "-o", ger + "/")
    with zipfile.ZipFile(name("gerbers.zip"), "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(glob.glob(ger + "/*")):
            z.write(f, os.path.basename(f))
    run("export", "pos", "--format", "csv", "--units", "mm", "--exclude-dnp", "-o", name("positions.csv"))
    run("export", "pdf", "--mode-single", "--black-and-white", "--exclude-value", "--scale", "0", "--layers", "F.Fab,Edge.Cuts",
        "-o", name("assembly.pdf"))
    shutil.copy(os.path.join(PROJ, "..", "bom.csv"), name("bom.csv"))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
