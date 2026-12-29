#!/usr/bin/env python3
"""HardFuzz board, step 1 of 2: outline, placement, planes and hand-routed critical copper.

Run with KiCad's own Python after build_board.py; route_board.py does the rest:

    K=/Applications/KiCad/KiCad.app/Contents
    $K/Frameworks/Python.framework/Versions/Current/bin/python3 board_layout.py

Writes ../hardfuzz_v1.kicad_pcb from scratch, so hand edits to that file are lost.
Coordinates are millimetres from the board's top-left corner, y down, angles CCW.

Floorplan (100 x 80 mm, all parts on top; F.Cu signal / In1 GND / In2 +3V3 / B.Cu signal):

    ESP32 (antenna off    |  LEDs, reset buttons  |  VREF input, DUT UART
    the top edge)         |                       |
    USB-C ESP32  | bucks  |        FPGA           |  buffers -> series R -> J4 / J3
    USB-C FT2232 | FT2232 |  flash + bus switch   |  I2C, CAN
"""
import math, os, subprocess, tempfile
import xml.etree.ElementTree as ET
import pcbnew
from pcbnew import F_Cu, B_Cu, In1_Cu, In2_Cu, VECTOR2I

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.normpath(os.path.join(HERE, ".."))
SCH = os.path.join(PROJ, "hardfuzz_v1.kicad_sch")
PCB = os.path.join(PROJ, "hardfuzz_v1.kicad_pcb")
APP = "/Applications/KiCad/KiCad.app/Contents"
FPDIR = APP + "/SharedSupport/footprints"
W, H = 100.0, 80.0
OX, OY = 50.0, 50.0                     # where the board sits on the drawing sheet

# ref: (x, y, rotation)
PLACE = {
    # ---- ESP32: antenna hangs off the top edge, nothing metal beside it ----
    "U12": (16, 6.75, 0), "C61": (4.7, 2.76, 180), "C60": (2.0, 3.2, 270),
    "C62": (4.7, 4.3, 180), "R60": (2.0, 6.2, 270), "R37": (4.4, 12.92, 0),
    "R61": (27.5, 18.0, 180), "SW3": (33.5, 17.0, 0), "SW2": (33.5, 11.0, 0),
    "R62": (27.6, 4.4, 0), "D50": (30.4, 4.4, 180),
    "C33": (27.6, 2.5, 0), "R34": (27.6, 1.3, 0), "R33": (30.3, 2.0, 180),
    # ---- ESP32 USB-C ----
    "J6": (6.1, 26.0, 270), "D35": (11.2, 29.0, 180), "R63": (9.3, 26.6, 0),
    "R64": (3.2, 35.4, 270), "D32": (12.2, 33.4, 0), "C63": (7.2, 36.0, 270),
    "R59": (5.2, 36.0, 270), "D34": (12.2, 37.4, 180), "C101": (11.7, 26.6, 0),
    # ---- FT2232 USB-C ----
    "J1": (6.1, 52.5, 270), "D30": (11.2, 55.5, 180), "R41": (9.3, 53.1, 0),
    "R42": (3.2, 61.9, 270), "D31": (12.2, 61.7, 0), "C47": (7.2, 62.6, 270),
    "R49": (5.2, 62.6, 270), "D33": (11.5, 47.4, 180), "C100": (11.7, 53.1, 0),
    "R7": (18.2, 41.0, 0),
    # ---- FT2232 ----
    "U2": (27, 56, 0),
    "Y2": (17.9, 50.8, 180), "C45": (20.9, 48.7, 90), "C46": (14.3, 51.6, 180),
    "C95": (20.5, 53.6, 180), "R46": (20.5, 54.62, 180),
    "C97": (20.9, 56.42, 180), "C43": (20.9, 57.8, 180),
    "C94": (17.85, 54.0, 0), "FB1": (14.85, 53.4, 0),
    "C96": (17.9, 57.0, 180), "FB2": (14.85, 57.95, 0),
    "C49": (20.4, 59.0, 180), "R45": (18.0, 59.0, 180), "R40": (18.0, 60.1, 0),
    "C41": (24.55, 62.05, 270), "C90": (30.25, 62.05, 270),
    "C91": (33.05, 55.15, 0), "C88": (33.05, 58.0, 0),
    "C92": (27.25, 49.95, 90), "C89": (23.05, 49.95, 90), "C93": (30.05, 49.95, 90),
    "C42": (31.4, 49.4, 90), "C40": (34.4, 49.4, 90),
    "U15": (25.0, 45.6, 0), "R80": (21.6, 45.6, 270), "R81": (21.6, 43.4, 270),
    "C98": (28.3, 44.65, 0),
    # ---- bucks: input cap across VIN/GND, inductor and output caps downstream ----
    "U7": (28, 25, 180), "C10": (25.2, 24.53, 270), "C2": (23.2, 24.5, 270),
    "L2": (33.2, 23.6, 0), "C5": (37.0, 23.6, 270), "C6": (39.3, 23.6, 270),
    "R3": (27.6, 27.6, 180), "R4": (25.4, 27.6, 180), "R5": (23.3, 29.6, 0),
    "U6": (28, 35, 180), "C9": (25.2, 34.53, 270), "C1": (23.2, 34.5, 270),
    "L1": (33.2, 33.6, 0), "C3": (37.0, 33.6, 270), "C4": (39.3, 33.6, 270),
    "R1": (27.6, 37.6, 180), "R2": (25.4, 37.6, 180),
    "TP1": (20.6, 27.6, 0), "TP2": (36.0, 28.6, 0), "TP3": (39.6, 28.6, 0),
    "TP4": (32.4, 28.6, 0), "TP5": (36.0, 41.0, 0), "TP6": (80.0, 14.0, 0),
    # ---- FPGA + one capacitor per supply pin ----
    "U1": (54, 44, 0),
    "C53": (41.35, 37.75, 180), "C51": (41.35, 48.25, 180), "C54": (41.35, 49.75, 180),
    "C52": (46.75, 56.65, 270), "C74": (49.75, 56.65, 270), "C75": (55.25, 56.65, 270),
    "C76": (62.95, 56.65, 270),
    "C77": (66.65, 44.75, 0), "C70": (66.65, 43.25, 0), "C78": (66.65, 39.25, 0),
    "C79": (66.65, 35.05, 0),
    "C71": (61.75, 31.35, 90), "C80": (55.75, 31.35, 90), "C81": (51.75, 31.35, 90),
    "C82": (42.6, 24.4, 270), "C83": (66.7, 32.9, 0), "C84": (41.4, 55.4, 180),
    "C72": (53.5, 56.35, 180), "C85": (53.3, 57.65, 180), "R54": (53.5, 59.05, 0),
    "C73": (54.0, 31.65, 180), "C86": (54.3, 29.65, 180), "R55": (54.5, 28.3, 0),
    "Y1": (50.6, 26.6, 270), "C50": (53.9, 25.55, 0),
    # LED row
    "D1": (50, 3, 0), "R6": (50, 4.8, 0), "D42": (55, 3, 0), "R56": (55, 4.8, 0),
    "D43": (60, 3, 0), "R57": (60, 4.8, 0), "D40": (65, 3, 0), "R53": (65, 4.8, 0),
    # ---- config: flash, bus switch, reset, done ----
    "U3": (61.5, 65, 270), "C48": (66.0, 68.6, 0), "R43": (66.2, 61.4, 180),
    "R44": (60.86, 71.3, 90), "U14": (50.5, 65.5, 0), "C99": (53.6, 61.65, 90),
    "J8": (46, 76.8, 90), "SW1": (36.5, 75.5, 0), "R50": (43.0, 70.4, 0),
    "C87": (43.0, 71.8, 0), "R47": (38.0, 62.0, 0), "R48": (38.0, 63.4, 0),
    "R52": (38.0, 65.0, 0), "Q40": (69.0, 28.5, 0), "R30": (73.0, 28.5, 0),
    # ---- target side ----
    "U10": (74, 37, 0), "C30": (71.2, 31.9, 0), "C31": (76.9, 31.9, 180),
    "R68": (69.0, 41.6, 0), "R83": (68.9, 42.6, 180),
    "R69": (68.6, 51.5, 0), "R82": (68.6, 50.4, 180),
    "RN1": (84, 35, 0), "RN2": (84, 39, 0), "RN6": (84, 30.9, 0), "RN5": (84, 43.1, 0),
    "U13": (74, 49, 0), "C34": (71.2, 43.8, 0), "C35": (76.9, 43.8, 180),
    "RN3": (84, 47.2, 0), "RN4": (84, 51.2, 0),
    "RN7": (84, 55.1, 0), "RN8": (80.3, 55.0, 0), "R79": (70.0, 58.45, 0),
    "U16": (74, 57.5, 0), "C36": (72.2, 54.8, 0), "C37": (75.8, 54.8, 180),
    "R78": (78.3, 57.5, 0),
    "Q1": (74, 62.5, 0), "Q2": (74, 66.6, 0), "R35": (70.6, 63.45, 0),
    "R36": (70.6, 67.55, 0), "R31": (77.7, 62.1, 0), "JP2": (77.7, 64.1, 180),
    "R32": (77.7, 66.4, 0), "JP3": (77.7, 68.4, 180),
    "J4": (93, 13.15, 0), "J3": (94, 45.3, 0),   # 0.5 mm between J4's shroud and a plug on J3
    "F1": (86, 24.2, 180), "D20": (78.8, 22, 180), "C32": (81.2, 25.2, 0),
    "R39": (81.2, 27.0, 0),
    "J7": (82, 3, 90), "D22": (83.3, 8.2, 270),
    "J2": (71, 76.7, 0), "D21": (71, 70.6, 90),
    # ---- CAN ----
    "U9": (84.5, 62, 0), "C20": (80.0, 62.2, 90), "R20": (89.8, 60.1, 0),
    "JP1": (87.5, 67, 0), "R21": (83.0, 67.2, 180), "R22": (83.0, 69.6, 0),
    "C21": (80.3, 68.4, 90), "J5": (78.3, 75.9, 0),
}
INDUCTORS = [(32.55, 21.5, 33.6, 25.7), (32.55, 31.5, 33.6, 35.7)]   # gap between their pads
HOLES = [(4, 42), (4, 76), (42, 4), (96, 4), (96, 76)]       # M3


def V(x, y):
    return VECTOR2I(pcbnew.FromMM(OX + x), pcbnew.FromMM(OY + y))


def netlist():
    path = os.path.join(tempfile.mkdtemp(), "n.xml")
    subprocess.run([APP + "/MacOS/kicad-cli", "sch", "export", "netlist", "--format",
                    "kicadxml", "-o", path, SCH], check=True, stdout=subprocess.DEVNULL)
    return ET.parse(path).getroot()


def load_parts(board, root):
    """One footprint per symbol, with nets, fields and the symbol link KiCad needs to
    treat board and schematic as the same design."""
    nets, padnet = {}, {}
    for n in root.findall(".//net"):
        item = pcbnew.NETINFO_ITEM(board, n.get("name"))
        board.Add(item)
        nets[n.get("name")] = item
        for node in n.findall("node"):
            padnet[node.get("ref"), node.get("pin")] = item
    fps = {}
    for c in root.findall(".//comp"):
        ref = c.get("ref")
        lib, name = c.find("footprint").text.split(":")
        fp = pcbnew.FootprintLoad(f"{FPDIR}/{lib}.pretty", name)
        fp.SetFPID(pcbnew.LIB_ID(lib, name))
        fp.SetReference(ref)
        fp.SetValue(c.find("value").text)
        for f in c.findall("./fields/field"):
            if f.get("name") != "Footprint":
                fp.SetField(f.get("name"), f.text or "")
        for f in fp.GetFields():
            if f.GetName() not in ("Reference", "Value"):
                f.SetVisible(False)
        sp = c.find("sheetpath").get("tstamps")
        fp.SetPath(pcbnew.KIID_PATH(sp + c.find("tstamps").text.split()[0]))
        props = {p.get("name"): p.get("value") for p in c.findall("property")}
        fp.SetSheetname("/" + props.get("Sheetname", "") + "/")
        fp.SetSheetfile(props.get("Sheetfile", ""))
        fp.SetExcludedFromBOM("exclude_from_bom" in props)
        if "dnp" in props:
            fp.SetDNP(True)
        board.Add(fp)
        for pad in fp.Pads():
            item = padnet.get((ref, pad.GetNumber()))
            if item:
                pad.SetNet(item)
            # KiCad's ESP32 footprint has 0.2 mm holes under the module. Some board houses charge
            # extra below 0.3 mm, so no hole is smaller than our own vias. The pad size stays.
            if 0 < pad.GetDrillSizeX() < pcbnew.FromMM(DRILL):
                pad.SetDrillSize(VECTOR2I(pcbnew.FromMM(DRILL), pcbnew.FromMM(DRILL)))
        fps[ref] = fp
    return fps, nets


def outline(board):
    r, pts = 2.0, [(0, 0), (W, 0), (W, H), (0, H)]
    def seg(a, b):
        s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(V(*a)); s.SetEnd(V(*b)); s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(pcbnew.FromMM(0.1)); board.Add(s)
    def arc(a, m, b):
        s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_ARC)
        s.SetArcGeometry(V(*a), V(*m), V(*b)); s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(pcbnew.FromMM(0.1)); board.Add(s)
    k = r * (1 - 0.5 ** 0.5)
    seg((r, 0), (W - r, 0)); seg((W, r), (W, H - r))
    seg((W - r, H), (r, H)); seg((0, H - r), (0, r))
    arc((0, r), (k, k), (r, 0)); arc((W - r, 0), (W - k, k), (W, r))
    arc((W, H - r), (W - k, H - k), (W - r, H)); arc((r, H), (k, H - k), (0, H - r))
    for i, (x, y) in enumerate(HOLES):
        fp = pcbnew.FootprintLoad(FPDIR + "/MountingHole.pretty", "MountingHole_3.2mm_M3")
        fp.SetFPID(pcbnew.LIB_ID("MountingHole", "MountingHole_3.2mm_M3"))
        fp.SetReference(f"H{i+1}"); fp.SetBoardOnly(True)
        fp.SetExcludedFromBOM(True); fp.SetExcludedFromPosFiles(True)
        fp.SetPosition(V(x, y)); board.Add(fp)


def place(fps):
    missing = sorted(set(fps) - set(PLACE)); extra = sorted(set(PLACE) - set(fps))
    assert not missing and not extra, f"unplaced {missing}, unknown {extra}"
    for ref, (x, y, rot) in PLACE.items():
        fps[ref].SetPosition(V(x, y))
        fps[ref].SetOrientationDegrees(rot)


def check_overlaps(board):
    items = []
    for fp in board.GetFootprints():
        fp.BuildCourtyardCaches()
        items.append((fp.GetReference(), fp.GetCourtyard(F_Cu)))
    bad = []
    for i, (ra, a) in enumerate(items):
        for rb, b in items[i + 1:]:
            if a.BBox().Intersects(b.BBox()):
                s = pcbnew.SHAPE_POLY_SET(a)
                s.BooleanIntersection(b)
                if s.Area() > 1e6:
                    bad.append((ra, rb, round(s.Area() / 1e12, 3)))
    return bad


# ------------------------------------------------------------------ copper
CLR, VIA, DRILL = 0.15, 0.6, 0.3        # clearance, via diameter, via drill
FINE = {"U1", "U2"}                     # 0.5 mm pitch: supply vias go under the body


def rect_dist(r, x, y):
    return math.hypot(max(r[0] - x, 0, x - r[2]), max(r[1] - y, 0, y - r[3]))


def seg_point(a, b, x, y):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / L))
    return math.hypot(a[0] + t * dx - x, a[1] + t * dy - y)


class Copper:
    """Adds locked tracks and vias, and remembers all copper so that automatic plane
    vias can be tested for clearance before they are placed."""

    def __init__(self, board, fps, nets):
        self.board, self.fps, self.nets = board, fps, nets
        self.pads, self.tracks, self.vias, self.lanes = [], [], [], []
        self.near = set()                     # capacitor pads fed through their pin's via
        self.done = {("U2", "1"), ("U2", "65"), ("U12", "41"), ("D30", "2"), ("D35", "2"), ("C93", "1")}
        for fp in board.GetFootprints():
            for p in fp.Pads():
                b = p.GetBoundingBox()
                r = [pcbnew.ToMM(v) for v in (b.GetLeft(), b.GetTop(), b.GetRight(), b.GetBottom())]
                r = (r[0] - OX, r[1] - OY, r[2] - OX, r[3] - OY)
                smd = p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD
                self.pads.append((r, p.GetNetname(), smd, fp.GetReference(), p))

    def absorb(self):
        """Pick up copper already on the board (after autorouting)."""
        for t in self.board.GetTracks():
            s, e = t.GetStart(), t.GetEnd()
            a = (pcbnew.ToMM(s.x) - OX, pcbnew.ToMM(s.y) - OY)
            if t.Type() == pcbnew.PCB_VIA_T:
                self.vias.append((*a, t.GetNetname()))
            else:
                self.tracks.append((a, (pcbnew.ToMM(e.x) - OX, pcbnew.ToMM(e.y) - OY),
                                    pcbnew.ToMM(t.GetWidth()), t.GetNetname(), t.GetLayer()))

    def pad(self, ref, num, near=None):
        c = [p for p in self.fps[ref].Pads() if p.GetNumber() == str(num)]
        pts = [(pcbnew.ToMM(p.GetPosition().x) - OX, pcbnew.ToMM(p.GetPosition().y) - OY) for p in c]
        return pts[0] if near is None else min(pts, key=lambda q: math.dist(q, near))

    def net_of(self, ref, num):
        return next(p for p in self.fps[ref].Pads() if p.GetNumber() == str(num)).GetNetname()

    def pt(self, p):
        return self.pad(*p) if isinstance(p[0], str) else p

    def track(self, net, w, pts, layer=F_Cu):
        assert net in self.nets, net
        pts = [self.pt(p) for p in pts]
        for a, b in zip(pts, pts[1:]):
            if math.dist(a, b) < 1e-4:
                continue
            t = pcbnew.PCB_TRACK(self.board)
            t.SetStart(V(*a)); t.SetEnd(V(*b)); t.SetWidth(pcbnew.FromMM(w))
            t.SetLayer(layer); t.SetNet(self.nets[net]); t.SetLocked(True)
            self.board.Add(t)
            self.tracks.append((a, b, w, net, layer))

    def via(self, net, x, y):
        v = pcbnew.PCB_VIA(self.board)
        v.SetPosition(V(x, y)); v.SetWidth(pcbnew.FromMM(VIA)); v.SetDrill(pcbnew.FromMM(DRILL))
        v.SetNet(self.nets[net]); v.SetLocked(True)
        self.board.Add(v)
        self.vias.append((x, y, net))

    def link(self, a, b, w=0.25):
        """Straight capacitor-to-pin connection; both ends must be on the same net."""
        net = self.net_of(*a)
        assert net == self.net_of(*b), (a, b)
        q, p = self.pad(*a), self.pad(*b)          # straight out of the pin, then 45 degrees
        dx, dy = abs(p[0] - q[0]), abs(p[1] - q[1])
        if dx > dy:
            mid = (q[0] + math.copysign(dy, p[0] - q[0]), p[1])
        else:
            mid = (p[0], q[1] + math.copysign(dx, p[1] - q[1]))
        self.track(net, w, [p, mid, q])
        self.near.add((a[0], str(a[1])))

    def escape(self, ref, num, x, y, w=0.25):
        """Hand-placed plane via for a pin."""
        net, (px, py) = self.net_of(ref, num), self.pad(ref, num)
        mid = []
        if ref in FINE and (px, py) != (30.25, 51.55):                       # clear the neighbouring pads before turning
            mid = [(px + 0.6 + 0.3 * (ref == "U1"), py)] if abs(x - px) > abs(y - py) else [(px, py + 0.9)]
        self.track(net, w, [(ref, num)] + mid + [(x, y)]); self.via(net, x, y)
        self.done.add((ref, str(num)))

    # ---- clearance tests ----
    def via_ok(self, x, y, net):
        r = VIA / 2
        if not (0.8 < x < W - 0.8 and 0.8 < y < H - 0.8):
            return False
        if min(x, W - x) < 2 and min(y, H - y) < 2:       # rounded corners
            return False
        for hx, hy in HOLES:
            if math.hypot(x - hx, y - hy) < 3.6:
                return False
        for rect, pn, smd, _, _ in self.pads:
            if rect_dist(rect, x, y) < r + (0.05 if pn == net and smd else CLR + 0.01):
                return False
        for a, b, w, tn, _ in self.tracks:
            if tn != net and seg_point(a, b, x, y) < r + w / 2 + CLR + 0.01:
                return False
        for vx, vy, vn in self.vias:
            if math.hypot(x - vx, y - vy) < (0.56 if vn == net else 2 * r + CLR + 0.01):
                return False
        return all(ln == net or rect_dist(rc, x, y) >= r + CLR for rc, ln in self.lanes)

    def seg_ok(self, a, b, w, net):
        n = max(2, int(math.dist(a, b) / 0.05))
        for i in range(n + 1):
            x, y = a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
            for rect, pn, _, _, _ in self.pads:
                if pn != net and rect_dist(rect, x, y) < w / 2 + CLR + 0.01:
                    return False
            for p, q, tw, tn, tl in self.tracks:
                if tn != net and tl == F_Cu and seg_point(p, q, x, y) < (w + tw) / 2 + CLR + 0.01:
                    return False
            for vx, vy, vn in self.vias:
                if vn != net and math.hypot(x - vx, y - vy) < VIA / 2 + w / 2 + CLR + 0.01:
                    return False
        return True

    def validate(self):
        """Clearance between hand-drawn copper of different nets. KiCad's own check can
        miss it: on load it gives a floating via the net of whatever track touches it."""
        bad = []
        for i, (a, b, w, net, layer) in enumerate(self.tracks):
            n = max(2, int(math.dist(a, b) / 0.05))
            pts = [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]
            for x, y, vn in self.vias:
                if vn != net and seg_point(a, b, x, y) < (w + VIA) / 2 + CLR - 0.005:
                    bad.append((net, vn, "via", round(x, 2), round(y, 2)))
            for p, q, tw, tn, tl in self.tracks[i + 1:]:
                if tn != net and tl == layer and \
                        min(seg_point(p, q, *k) for k in pts) < (w + tw) / 2 + CLR - 0.01:
                    bad.append((net, tn, "track", p, q))
            for rect, pn, smd, ref, p in self.pads:
                if pn == net or not p.GetNumber() or (smd and layer != F_Cu):
                    continue
                if p.GetShape() == pcbnew.PAD_SHAPE_CIRCLE:
                    cx, cy, r = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2, (rect[2] - rect[0]) / 2
                    d = seg_point(a, b, cx, cy) - r
                else:
                    d = min(rect_dist(rect, *k) for k in pts)
                if d < w / 2 + CLR - 0.03:
                    bad.append((net, pn, "pad", ref, p.GetNumber()))
        return bad

    def reserve_lanes(self):
        """Keep plane vias out of the way of signal pins escaping from the ICs."""
        for rect, net, smd, ref, p in self.pads:
            if not smd or not ref.startswith("U") or not net or net in ("GND", "+3V3"):
                continue
            c = self.fps[ref].GetPosition()
            cx, cy = pcbnew.ToMM(c.x) - OX, pcbnew.ToMM(c.y) - OY
            x, y = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
            if rect[2] - rect[0] > rect[3] - rect[1]:            # horizontal pad
                s = 1 if x > cx else -1
                self.lanes.append(((min(x, x + s * 2.2), y - .1, max(x, x + s * 2.2), y + .1), net))
            else:
                s = 1 if y > cy else -1
                self.lanes.append(((x - .1, min(y, y + s * 2.2), x + .1, max(y, y + s * 2.2)), net))

    def stitch(self):
        """A via to its plane for every GND and +3V3 surface pad, as close as clearance
        allows: neither the autorouter nor a pour does this reliably."""
        todo = [q for q in self.pads if q[2] and q[1] in ("GND", "+3V3")
                and q[4].GetNumber() and (q[3], q[4].GetNumber()) not in self.done]
        todo.sort(key=lambda q: (q[3] not in FINE, (q[0][2] - q[0][0]) * (q[0][3] - q[0][1])))
        failed = []
        for rect, net, _, ref, p in todo:
            w, h = rect[2] - rect[0], rect[3] - rect[1]
            x, y = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
            c = self.fps[ref].GetPosition()
            cx, cy = pcbnew.ToMM(c.x) - OX, pcbnew.ToMM(c.y) - OY
            tw = 0.25 if ref in FINE else min(0.4, w, h)
            for _ in range(2 if w * h > 1.2 else 1):
                best = None
                for i in range(4, 10 if (ref, p.GetNumber()) in self.near else 34):
                    r = i * 0.1
                    for k in range(48):
                        t = math.pi * k / 24
                        vx, vy = round(x + r * math.cos(t), 3), round(y + r * math.sin(t), 3)
                        if ref in FINE and math.hypot(vx - cx, vy - cy) > math.hypot(x - cx, y - cy) - 0.5:
                            continue
                        cost = r + 0.02 * (k % 12 != 0)
                        if (best is None or cost < best[0]) and self.via_ok(vx, vy, net) \
                                and self.seg_ok((x, y), (vx, vy), tw, net):
                            best = (cost, vx, vy)
                    if best and best[0] <= r:
                        break
                if best is None and (ref, p.GetNumber()) in self.near:
                    break
                if best is None:
                    failed.append((ref, p.GetNumber(), net))
                    break
                self.via(net, best[1], best[2])
                self.track(net, tw, [(x, y), (best[1], best[2])])
        return failed


def usb_pair(c, conn, esd, dn, dp, cap):
    """Connector to ESD array. The connector presents D+ above D-, both chips want the
    opposite, so D+ dives under D- on B.Cu using the connector pin itself as one via."""
    (x6, y6), (x7, y7) = c.pad(conn, "A6"), c.pad(conn, "A7")
    c.track(dp, 0.25, [(conn, "A6"), (conn, "B6")])
    c.track(dn, 0.25, [(conn, "A7"), (conn, "B7")], B_Cu)
    ex, eyn = c.pad(esd, 4); _, eyp = c.pad(esd, 6)
    c.track(dn, 0.3, [(x7, y7), (x7 + 0.5, y7), (x7 + 0.5 + y7 - eyn, eyn), (ex, eyn)])
    vx = x6 + 0.65 + eyp - y6
    c.track(dp, 0.3, [(x6, y6), (x6 + 0.65, y6), (vx, eyp)], B_Cu)
    c.via(dp, vx, eyp)
    c.track(dp, 0.3, [(vx, eyp), (ex, eyp)])
    c.via("GND", vx, eyp + 0.9)                             # return path beside the hop
    # +5V to the array's clamp pin: via under the body, B.Cu to its capacitor
    mx, my = c.pad(esd, 5)[0] + 1.1375, c.pad(esd, 5)[1]
    c.track("+5V", 0.3, [(esd, 5), (mx, my)]); c.via("+5V", mx, my)
    qx, qy = c.pad(cap, 1)
    c.track("+5V", 0.4, [(mx, my), (mx, qy - 0.85)], B_Cu); c.via("+5V", mx, qy - 0.85)
    c.track("+5V", 0.4, [(mx, qy - 0.85), (qx, qy)])
    gx, gy = c.pad(esd, 2)
    c.via("GND", gx + 1.02, gy); c.track("GND", 0.4, [(gx, gy), (gx + 1.02, gy)])


def buck(c, u, vout, cin, cins, ind, co1, co2, rt, rb, sw, fb):
    """Both converters share one layout: input loop closed under the IC, SW short and
    wide, feedback sensed at the output capacitors and routed away from SW."""
    x, y = c.pad(u, 2)
    cx = x - 1.1375
    c.track("+5V", 0.6, [(u, 4), (cins, 1)])
    c.track("+5V", 0.7, [(cins, 1), (cin, 1)])
    c.track("+5V", 1.5, [(cin, 1), (20.6, c.pad(cin, 1)[1])])
    c.track("GND", 0.5, [(u, 2), (cx, y), (cx - 1.0, y), (cins, 2)])
    c.track("GND", 0.7, [(cins, 2), (cin, 2)])
    c.via("GND", cx, y)
    lx, ly = c.pad(ind, 1)
    c.track(sw, 0.6, [(u, 3), (x + 0.8, y - 0.95)])
    c.track(sw, 1.0, [(x + 0.8, y - 0.95), (lx, y - 0.95)])
    ox, oy = c.pad(co1, 1)
    c.track(vout, 1.5, [(c.pad(ind, 2)[0], oy), (ox, oy), (co2, 1)])
    c.track(fb, 0.2, [(u, 5), (c.pad(u, 5)[0], y + 2.2), (rt, 2)])
    c.track(fb, 0.2, [(rt, 2), (rb, 1)])
    c.track(vout, 0.25, [(35.7, oy), (35.7, y + 1.9), (x - 0.3, y + 1.9), (rt, 1)])


def critical(c):
    # USB
    usb_pair(c, "J1", "D30", "/USB/USB_DN", "/USB/USB_DP", "C100")
    usb_pair(c, "J6", "D35", "/ESP32/ESP_USB_DN", "/ESP32/ESP_USB_DP", "C101")
    c.track("/USB/USB_DN", 0.3, [("D30", 3), (13.4, 54.55), (14.1, 55.25), ("U2", 7)])
    c.track("/USB/USB_DP", 0.3, [("D30", 1), (13.4, 56.45), (14.1, 55.75), ("U2", 8)])
    c.track("/ESP32/ESP_USB_DN", 0.3, [("D35", 3), (13.4, 28.05), (14.0, 27.45), (14.0, 22.6),
                                       (13.4, 22.0), (6.1, 22.0), (5.5, 21.4), (5.5, 17.3),
                                       (6.07, 16.73), ("U12", 13)])
    c.track("/ESP32/ESP_USB_DP", 0.3, [("D35", 1), (13.3, 29.95), (14.5, 28.75), (14.5, 22.1),
                                       (13.9, 21.5), (6.6, 21.5), (6.0, 20.9), (6.0, 18.5),
                                       (6.5, 18.0), ("U12", 14)])
    # FT2232 crystal, reference, supply pins
    c.track("/USB/FT_OSCI", 0.2, [("U2", 2), (22.0, 52.75), (20.9, 51.65), (20.9, 49.95), ("Y2", 1)])
    c.track("/USB/FT_OSCI", 0.2, [(20.9, 49.95), ("C45", 1)])
    c.track("/USB/FT_OSCO", 0.2, [("U2", 3), (21.65, 53.25), (20.92, 52.52), (17.3, 52.52),
                                  (16.8, 52.02), ("Y2", 3), ("C46", 1)])
    # filtered PHY / PLL supplies: ferrite -> bulk -> 100nF -> pin, no vias
    c.track("/USB/FT_VPHY", 0.3, [("FB1", 2), (16.09, 52.95), (20.6, 52.95), (20.85, 53.3), ("C95", 1)])
    c.track("/USB/FT_VPHY", 0.3, [("C94", 1), (17.075, 52.95)])
    c.track("/USB/FT_VPLL", 0.3, [("FB2", 2), (18.0, 57.95), (18.675, 57.28), ("C96", 1),
                                  (18.785, 57.11), (20.9, 57.11), (21.38, 56.63), ("C97", 1)])
    # 1.8 V core pin 12 sits between ground pins
    c.escape("U2", 12, 23.7, 57.75)
    c.track("GND", 0.25, [("U2", 10), (24.9, 56.75)])
    c.track("GND", 0.25, [("U2", 11), (23.15, 57.25), (23.5, 56.9), (24.9, 56.9)])
    c.escape("U2", 13, 23.65, 58.8)
    c.track("GND", 0.25, [("U2", 15), (23.2, 59.25), (23.65, 58.8)])
    c.done |= {("U2", "10"), ("U2", "11"), ("U2", "15")}
    c.link(("R46", 1), ("U2", 6), 0.2)
    c.track("/USB/FT_RESET", 0.2, [("U2", 14), (21.9, 58.75), (21.65, 59.0), ("C49", 1)])
    for cap, pin in [("C95", 4), ("C97", 9), ("C43", 12), ("C41", 20), ("C90", 31), ("C88", 37),
                     ("C91", 42), ("C42", 49), ("C93", 50), ("C92", 56), ("C89", 64)]:
        c.link((cap, 1), ("U2", pin))
    ux, uy = PLACE["U2"][:2]
    for dx in (-0.725, 0.725):                  # between the paste openings, so the holes
        for dy in (-0.725, 0.725):              # do not drain the solder
            c.via("GND", ux + dx, uy + dy)
    c.track("GND", 0.25, [("U2", 1), (23.2, 52.25), (25.0, 54.05)])       # corner pin, no room for a via
    c.track("GND", 0.25, [("U2", 47), (31.0, 52.75), (29.0, 54.75)])
    c.escape("U2", 50, 30.2, 52.65)
    c.escape("C95", 2, 19.38, 53.9); c.track("GND", 0.25, [("R46", 2), (19.38, 53.9), ("C94", 2)])
    c.done |= {("U2", "47"), ("R46", "2"), ("C94", "2")}
    # neighbouring supply pins on different planes: splay the vias
    c.escape("U1", 5, 44.6, 37.05); c.escape("U1", 6, 44.6, 37.95)
    c.escape("U1", 131, 51.95, 34.6); c.escape("U1", 132, 51.05, 34.6)
    # USB supply entry: both VBUS pin pairs joined under the connector, then wide copper
    for conn, net in (("J6", "/ESP32/VBUS_ESP"), ("J1", "/USB/VBUS_FT")):
        (_, ya), (_, yb) = c.pad(conn, "A4"), c.pad(conn, "A9")
        c.track(net, 0.5, [(conn, "A4"), (conn, "B9"), (3.85, ya + 0.4), (3.85, yb - 0.4),
                           (conn, "B4"), (conn, "A9")], B_Cu)
    c.track("/ESP32/VBUS_ESP", 0.5, [("J6", "A9"), (6.9, 31.1), (7.6, 31.8), (7.6, 32.2)])
    c.track("/ESP32/VBUS_ESP", 1.0, [(7.6, 32.2), (8.8, 33.4), ("D32", 1), ("D34", 2)])
    c.track("/USB/VBUS_FT", 0.5, [("J1", "A4"), (7.3, 53.35)])
    c.track("/USB/VBUS_FT", 1.0, [(7.3, 53.35), (7.3, 49.6), ("D33", 2)])
    c.track("/USB/VBUS_FT", 0.5, [("J1", "A9"), (7.2, 57.6), (7.2, 59.8)])
    c.track("/USB/VBUS_FT", 1.0, [(7.2, 59.8), ("C47", 1), ("D31", 1)])
    c.track("/USB/CC1", 0.2, [("J1", "A5"), (7.5, 54.2), ("R41", 1)])
    # USB supplies -> R7 -> +5V trunk
    c.track("VBUS_OR", 1.5, [("D34", 1), (16.0, 39.2), (16.0, 41.0), ("R7", 1)])
    c.track("VBUS_OR", 1.5, [("D33", 1), (16.0, 44.9), (16.0, 41.0)])
    c.track("+5V", 1.5, [("R7", 2), (20.6, 40.06), (20.6, 23.55)])
    c.track("+5V", 0.4, [("R5", 1), (20.6, 29.6)])
    # bucks
    buck(c, "U7", "+1V2", "C2", "C10", "L2", "C5", "C6", "R3", "R4", "/Power/SW_1V2", "/Power/FB_1V2")
    buck(c, "U6", "+3V3", "C1", "C9", "L1", "C3", "C4", "R1", "R2", "/Power/SW_3V3", "/Power/FB_3V3")
    y = c.pad("C3", 1)[1]
    c.track("+3V3", 0.8, [(36.2, y - 1.35), (40.6, y - 1.35)])
    for x in (36.2, 37.3, 38.4, 39.5, 40.6):
        c.via("+3V3", x, y - 1.35)
        c.track("+3V3", 0.8, [(x, y - 1.35), (min(max(x, 36.6), 39.6), y)])
    # 1V2 power-good enables the 3V3 buck: under the converters on B.Cu, away from SW
    pg = "PG_1V2" if "PG_1V2" in c.nets else "/Power/PG_1V2"
    c.track(pg, 0.2, [("R5", 2), (24.34, 29.07), (24.34, 28.97), (32.03, 28.97), ("TP4", 1)])
    c.via(pg, 24.34, 28.97)
    c.track(pg, 0.2, [(24.34, 28.97), (24.34, 28.01), (26.4, 25.95), (28.0, 25.95)], B_Cu)
    c.via(pg, 28.0, 25.95); c.track(pg, 0.2, [(28.0, 25.95), ("U7", 1)])
    c.track(pg, 0.2, [(24.34, 28.97), (25.7, 30.33), (25.7, 33.65), (28.0, 35.95)], B_Cu)
    c.via(pg, 28.0, 35.95); c.track(pg, 0.2, [(28.0, 35.95), ("U6", 1)])
    # ESP32 supply: bypass capacitor straight to the pin
    c.track("+3V3", 0.8, [("C61", 1), ("U12", 2)])
    # core supply: output caps -> B.Cu -> ring under the FPGA -> four pins
    c.track("+1V2", 1.2, [("C6", 1), (41.3, 22.65), ("C82", 1), (44.4, 23.6), (45.2, 24.4), (45.2, 26.4)])
    for y in (24.4, 25.4, 26.4):
        c.via("+1V2", 45.2, y)
    c.track("+1V2", 1.0, [(45.2, 24.4), (45.2, 34.8), (46.9, 36.5)], B_Cu)
    for x, y in ((46.2, 37.2), (46.9, 36.5), (47.8, 36.2)):
        c.via("+1V2", x, y)
    c.track("+1V2", 0.8, [(46.9, 36.5), (46.2, 37.2)], B_Cu)
    c.track("+1V2", 0.8, [(46.9, 36.5), (47.8, 36.2)], B_Cu)
    c.track("+1V2", 0.8, [(46.2, 37.2), (46.9, 36.5), (47.8, 36.2), (61.8, 36.2), (61.8, 51.8),
                          (46.2, 51.8), (46.2, 37.2)])
    c.track("+1V2", 0.25, [("U1", 27), (46.2, 48.25)])
    c.track("+1V2", 0.25, [("U1", 40), (46.75, 51.8)])
    c.track("+1V2", 0.25, [("U1", 92), (61.8, 43.25)])
    c.track("+1V2", 0.25, [("U1", 111), (61.75, 36.2)])
    for cap, pin in [("C53", 6), ("C51", 27), ("C54", 30), ("C52", 40), ("C74", 46), ("C75", 57),
                     ("C76", 72), ("C77", 89), ("C70", 92), ("C78", 100), ("C79", 108),
                     ("C71", 111), ("C80", 123), ("C81", 131)]:
        c.link((cap, 1), ("U1", pin))
    # PLL filters: their ground pins join nothing else
    for cap, bulk, res, vcc, gnd in [("C72", "C85", "R54", 54, 53), ("C73", "C86", "R55", 126, 127)]:
        c.link((cap, 1), ("U1", vcc), 0.2); c.link((cap, 2), ("U1", gnd), 0.2)
        c.link((cap, 1), (bulk, 1)); c.link((cap, 2), (bulk, 2)); c.link((bulk, 1), (res, 2))
    # 12 MHz clock
    c.track("/FPGA/CLK12", 0.2, [("Y1", 3), (51.42, 28.0), (52.6, 29.18), (52.6, 32.0),
                                 (52.75, 32.15), ("U1", 129)])
    c.link(("C50", 1), ("Y1", 4))


def keepouts(board):
    """No tracks or vias under the M3 screw heads, along the edge beside the antenna, or
    between the inductor pads."""
    circles = [("screw head", [(hx + 3.3 * math.cos(math.pi * k / 12), hy + 3.3 * math.sin(math.pi * k / 12))
                               for k in range(24)]) for hx, hy in HOLES]
    boxes = [("antenna edge", (3, 0.1, 38, 0.95))] + [("inductor", r) for r in INDUCTORS]
    for name, pts in circles + [(n, [(a, b), (c, b), (c, d), (a, d)]) for n, (a, b, c, d) in boxes]:
        z = pcbnew.ZONE(board)
        z.SetIsRuleArea(True); z.SetZoneName(name)
        z.SetLayerSet(_lset(F_Cu) if name == "inductor" else _lset(F_Cu, B_Cu))
        z.SetDoNotAllowTracks(True); z.SetDoNotAllowVias(True)
        z.SetDoNotAllowZoneFills(name == "screw head")
        z.SetDoNotAllowPads(False); z.SetDoNotAllowFootprints(False)
        o = z.Outline(); o.NewOutline()
        for x, y in pts:
            p = V(x, y); o.Append(p.x, p.y)
        board.Add(z)


def _lset(*layers):
    s = pcbnew.LSET()
    for la in layers:
        s.AddLayer(la)
    return s


def planes(board, nets):
    for layer, net in ((In1_Cu, "GND"), (In2_Cu, "+3V3")):
        z = pcbnew.ZONE(board)
        z.SetLayer(layer); z.SetNet(nets[net]); z.SetZoneName(net.strip("+"))
        o = z.Outline(); o.NewOutline()
        for x, y in ((0.5, 0.5), (W - 0.5, 0.5), (W - 0.5, H - 0.5), (0.5, H - 0.5)):
            p = V(x, y); o.Append(p.x, p.y)
        z.SetLocalClearance(pcbnew.FromMM(0.2)); z.SetMinThickness(pcbnew.FromMM(0.2))
        z.SetThermalReliefGap(pcbnew.FromMM(0.25))
        z.SetThermalReliefSpokeWidth(pcbnew.FromMM(0.4))
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        board.Add(z)


def main():
    root = netlist()
    board = pcbnew.BOARD()
    board.SetCopperLayerCount(4)
    board.SetLayerName(In1_Cu, "GND"); board.SetLayerName(In2_Cu, "PWR_3V3")
    board.SetLayerType(In1_Cu, pcbnew.LT_POWER); board.SetLayerType(In2_Cu, pcbnew.LT_POWER)
    fps, nets = load_parts(board, root)
    outline(board)
    place(fps)
    bad = check_overlaps(board)
    print("parts", len(fps), "| courtyard overlaps:", bad or "none")
    planes(board, nets)
    keepouts(board)
    c = Copper(board, fps, nets)
    critical(c)
    c.reserve_lanes()
    c.lanes += [(r, None) for r in INDUCTORS]
    failed = c.stitch()
    print("plane vias", len(c.vias), "| pads without one:", failed or "none")
    clashes = c.validate()
    print("hand-drawn copper clashes:", clashes or "none")
    pcbnew.SaveBoard(PCB, board, True)       # True: leave the project file alone
    print("wrote", PCB)


if __name__ == "__main__":
    main()
