#!/usr/bin/env python3
"""HardFuzz board, step 2 of 2: autoroute what board_layout.py left open, then finish.

    <KiCad python> route_board.py /path/to/freerouting-1.9.0.jar

export -> mark In1/In2 as planes (else signals get routed through them) -> Freerouting ->
import -> ground pours, stitching, silkscreen. Each pcbnew stage runs in its own process:
loading a second board in one process is unreliable.
"""
import json, os, re, subprocess, sys, tempfile
from board_layout import PCB, APP, OX, OY, W, H

EDGE = 400          # um; with the 0.15 mm net clearance this keeps copper 0.55 mm in

CLI = APP + "/MacOS/kicad-cli"


def export(dsn):
    import pcbnew
    b = pcbnew.LoadBoard(PCB)
    assert pcbnew.ExportSpecctraDSN(b, dsn)


def patch(dsn):
    t = open(dsn).read()
    for name in ("GND", "PWR_3V3"):
        t, n = re.subn(rf'(\(layer {name}\s*\(type )signal', r'\1power', t)
        assert n == 1 or f"(layer {name}\n      (type power)" in t, name
    # Freerouting knows clearances but not the 0.5 mm copper-to-edge rule: pull the edge in
    i = t.index("(boundary"); j = t.index("(plane", i)
    lo_x, hi_x = OX * 1000 + EDGE, (OX + W) * 1000 - EDGE
    lo_y, hi_y = OY * 1000 + EDGE, (OY + H) * 1000 - EDGE
    def clamp(m):
        x, y = float(m.group(1)), -float(m.group(2))
        return f"{min(max(x, lo_x), hi_x):g} {-min(max(y, lo_y), hi_y):g}"
    t = t[:i] + re.sub(r"(\d[\d.]*) (-\d[\d.]*)", clamp, t[i:j]) + t[j:]
    open(dsn, "w").write(t)


def imp(ses):
    import pcbnew
    b = pcbnew.LoadBoard(PCB)
    assert pcbnew.ImportSpecctraSES(b, ses)
    pcbnew.SaveBoard(PCB, b, True)


def open_nets(d):
    """KiCad's own list of unrouted connections, with the planes filled."""
    rep = os.path.join(d, "drc.json")
    subprocess.run([CLI, "pcb", "drc", "--refill-zones", "--format", "json", "-o", rep, PCB],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    items = [v["items"][0]["description"] for v in json.load(open(rep))["unconnected_items"]]
    return [re.search(r"\[(.*?)\]", s).group(1) for s in items]


def stage(name, *args):
    subprocess.run([sys.executable, os.path.abspath(__file__), "--" + name, *args], check=True)


def main(jar):
    if '"GND top"' in open(PCB).read():
        sys.exit("this board is already routed and finished; run board_layout.py first to start over")
    d = tempfile.mkdtemp()
    best = None
    # Starting Freerouting afresh with other settings settles on the same answer. Starting it
    # again from its own best result, with those tracks free to move, usually closes the rest.
    for k in range(6):
        dsn, ses = os.path.join(d, f"b{k}.dsn"), os.path.join(d, f"b{k}.ses")
        stage("export", dsn)
        patch(dsn)
        subprocess.run(["java", "-jar", os.path.abspath(jar), "-de", dsn, "-do", ses, "-mp", str(30 + 10 * k)],
                       check=True, cwd=d, stdout=subprocess.DEVNULL)
        stage("import", ses)
        left = open_nets(d)
        print("pass", k, "open nets:", left or "none", flush=True)
        if best is None or len(left) <= len(best[0]):
            best = (left, open(PCB).read())
        if not left:
            break
        open(PCB, "w").write(best[1])
    open(PCB, "w").write(best[1])
    if best[0]:
        sys.exit(f"still open: {best[0]}. The board is routed but not finished")
    stage("finish")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "--export": export(a[1])
    elif a[0] == "--import": imp(a[1])
    elif a[0] == "--finish":
        from finish_board import finish
        finish()
    else: main(*a)
